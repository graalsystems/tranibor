# SPDX-License-Identifier: Apache-2.0
"""The source control's activities (ADR 0181, round D): a work item's pull request opened and merged at the
commit its gates judged, its branch, and a run's diff, driven by the interpreter's `system` transitions
(`does: open_pr`, `does: merge_pr`) and after every agent step.

They were the orchestrator's (`activities/scm.py`) until round D, and keep their activity names, which
every recorded history carries: the interpreter calls them by name, the extension registers them on the
workers through the worker seam, on the `tracker` queue where the core's table placed them. `scm_for`
picks the adapter that reaches a work item's target repository.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Literal

import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity
from temporalio.exceptions import ApplicationError
from tranibor_adapters import build, fakes_enabled, resolved_configuration
from tranibor_adapters.errors import HeadMovedError, MergeConflictError, UpstreamError
from tranibor_api.db.models import ChangeRequest, Run
from tranibor_api.db.session import limit_to_organisations
from tranibor_api.services.change_requests import (
    change_set,
    pushed_branches,
    record_ended,
    record_merged,
    record_opened,
)
from tranibor_api.services.github_app import pin_for_runtime
from tranibor_contracts import StageResult
from tranibor_core import matches_any
from tranibor_core.domain import DiffFile, DiffSummary, PrRef
from tranibor_core.dsl.flow import MERGE_CONFLICT_DOCUMENT, PULL_REQUEST_SECTIONS
from tranibor_core.repositories import Target, in_every_member
from tranibor_core.restricted import WITHHELD, pull_request_body_kind
from tranibor_core.step_effects import MERGE_CONFLICT, PARTIALLY_MERGED
from tranibor_orchestrator.activities.base import (
    ProjectBundle,
    adapters_override,
    console_base,
    db,
    load_work_item,
    project_bundle,
)
from tranibor_orchestrator.activities.judged import judged_commit
from tranibor_orchestrator.activities.outcome import record_the_diff
from tranibor_orchestrator.activities.repositories import (
    fix,
    repo_slug,
    scope_of,
    scope_or_none,
    target_of,
)

from .connectors import scm_of
from .connectors.base import merge_at_commit_refusal

log = structlog.get_logger(__name__)


async def scm_for(session: AsyncSession, bundle: ProjectBundle, repository_url: str) -> Any:
    """The SCM adapter that talks to a work item's target repository (ADR 0124 §5).

    The project's own adapter is pinned to the installation its organisation claimed on the owner of
    the connector's repository (ADR 0073); a target under another GitHub owner gets the adapter rebuilt
    with that owner's claimed installation, refused on a multi-organisation instance without a claim, as
    the connector itself is. Fakes, another SCM type and the same owner keep the project's adapter."""
    spec = bundle.stored_connectors.get("scm")
    if spec is None or spec.get("type") != "github" or fakes_enabled() or adapters_override() is not None:
        return scm_of(bundle.adapters)
    trimmed = repository_url.removesuffix(".git").rstrip("/").split("/")
    target = "/".join(trimmed[-2:])
    configured = str(spec["config"].get("repo") or "")
    if configured.split("/", 1)[0].lower() == target.split("/", 1)[0].lower():
        return scm_of(bundle.adapters)
    pinned = await pin_for_runtime(
        session, bundle.project.org_id, "scm", "github", {**spec["config"], "repo": target}
    )
    return build(
        "scm",
        "github",
        resolved_configuration(
            "scm", "github", pinned, spec["secret_refs"], spec["secret_ref"], preresolved=spec["resolved"]
        ),
    )


#: The error type `open_pull_request` raises when the work item has no branch to open a pull request
#: from (S22-46): the implementation changed nothing, so nothing was pushed. Non-retryable — a retry
#: finds the same absent branch — and the interpreter escalates the work item on it.
NO_BRANCH = "NoBranch"
#: The error type `enqueue_merge` raises when the pull request's head is not the commit the merge
#: names (ADR 0171): nothing was merged. Non-retryable — the same merge would be refused the same
#: way — so the work item's workflow stops on it with this reason, and its gates judge the new head
#: when it is started again.
HEAD_MOVED = "HeadMoved"
#: The error type `enqueue_merge` raises when the merge cannot name a commit (ADR 0171): the SCM
#: connector declares no `merge_at_commit`, or the forge gives the pull request no head. The platform
#: does not merge a head it cannot name. Non-retryable.
MERGE_UNPINNED = "MergeUnpinned"


def _target(bundle: Any, item: Any) -> Any:
    """The work item's target repository (ADR 0124), or an error that names the cause.

    These activities assume a repository: opening a PR, pushing a branch, reading checks.
    A project without a repository (ADR 0012) simply has no transition that triggers them, but if
    one did, better to fail here, saying why, than three layers further down on an empty URL. A target
    the project does not serve is a non-retryable `RepositoryRefused` (`target_of`).
    """
    found = target_of(bundle, item)
    if found is None:
        raise ValueError(
            f"the project {bundle.slug} has no repository: this step needs an SCM "
            "(pull request, branch, checks). Remove the transition, or declare a repository."
        )
    return found


def _scope(bundle: Any, item: Any) -> list[Target]:
    """The work item's scope, its lead first (ADR 0275 §1), or the error `_target` names for a project
    without a repository."""
    members = scope_of(bundle, item)
    return members or [_target(bundle, item)]


def _branch(bundle: Any, item: Any, member: Target, pushed: dict[str, dict[str, Any]]) -> str:
    """The branch of `member`: the one a stage recorded pushing there (a scope of several, S58-11), else
    the project's deterministic name with the member's prefix (ADR 0124)."""
    recorded = pushed.get(member.name, {}).get("branch")
    if isinstance(recorded, str) and recorded:
        return recorded
    return str(bundle.config.delivery_section.branch_for(item.tracker_key, repo=member.repo))


@dataclass(frozen=True, slots=True)
class _Opened:
    """A member's pull request this activity opened (or found open) and the adapter that reaches it."""

    member: Target
    ref: PrRef
    scm: Any


@activity.defn(name="open_pull_request")
async def open_pull_request(payload: dict[str, Any]) -> dict[str, Any]:
    """Open (or find) the work item's pull requests and update their bodies; idempotent.

    One pull request per member of its scope with a pushed branch (ADR 0275 §5): a read-only member gets
    none, and a scope of one is the one pull request it always was. Each is recorded in the change set
    (`change_requests`) and committed as soon as it opens, so a retry opens none twice; every body is then
    rewritten whole with the links to the others. `item.pr_url` names the lead's: the primary's when it
    has one, else the first opened."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        members = _scope(bundle, item)
        several = len(members) > 1
        fix(bundle, item, members[0])
        documents = item.documents or {}
        console = await console_base(bundle)
        # What the project chose for a public repository (ADR 0402); each member's body is chosen below,
        # once its repository's visibility is read.
        setting = str(bundle.config.delivery_section.pull_request_body)
        # `pull_request: {draft: true}` on the transition (S51-11): the pull request is born a draft,
        # and one already open on the branch keeps its state (a person may have marked it ready).
        # Without it, as before: ready for review, and marked so.
        draft = bool(payload.get("draft", False))
        pushed = pushed_branches(documents) if several else {}
        known = {row.repository: row for row in await change_set(session, item.id)} if several else {}
        opened: list[_Opened] = []
        absent: list[tuple[str, str]] = []
        merged_before = 0
        # Read once per member and run, and reused for the open and the update: a forge that answers
        # differently a moment later cannot make the two bodies disagree (ADR 0402). A member's body is
        # final before its pull request opens: no body fuller than the member's is ever sent then overwritten.
        eligible = [
            member
            for member in members
            if member.access == "write" and not (pushed and member.name not in pushed)
        ]  # the others are read-only, or a member the stages did not push to: they propose no change
        scms = {member.name: await scm_for(session, bundle, member.repo.url) for member in eligible}
        seen = {
            member.name: await _visibility(scms[member.name], repo_slug(member.repo.url))
            for member in eligible
        }
        bodies = {
            member.name: _body_for(
                item,
                documents,
                visibility=seen[member.name],
                setting=setting,
                project_slug=bundle.slug,
                console=console,
            )
            for member in eligible
        }
        exposed = frozenset(name for name, visibility in seen.items() if _exposed(visibility))
        for member in eligible:
            if (row := known.get(member.name)) is not None and row.state == "merged":
                merged_before += 1
                continue  # a merged member is never reopened (ADR 0275 §7)
            if row is not None and await _merged_on_the_forge(
                session, bundle, member, row, scms[member.name]
            ):
                merged_before += 1
                continue
            repo, branch = repo_slug(member.repo.url), _branch(bundle, item, member, pushed)
            scm = scms[member.name]
            # Without a pushed branch GitHub answers 422 `head invalid`, retried then fatal (#539, on
            # sandbox-dev#21). Refused here instead, with a reason a person can read. Any error reading
            # the branch (403, 5xx) is raised as it is, and retried as before.
            if not await scm.branch_exists(repo, branch):
                absent.append((repo, branch))
                continue
            ref = await scm.open_pr(
                repo, branch, member.repo.default_branch, item.title, bodies[member.name], draft=draft
            )
            await record_opened(
                session,
                org_id=bundle.project.org_id,
                project_id=bundle.project.id,
                work_item_id=item.id,
                repository=member.name,
                url=member.repo.url,
                branch=branch,
                head=pushed.get(member.name, {}).get("head"),
                pr_url=ref.url,
                pr_number=ref.number,
            )
            # Committed as soon as it opens (ADR 0008): a retry finds it, whatever fails after.
            await session.commit()
            await limit_to_organisations(session, "*")  # the commit ended the transaction's scope
            opened.append(_Opened(member, ref, scm))
        if not opened and not merged_before:
            raise ApplicationError(_no_branch(absent), type=NO_BRANCH, non_retryable=True)
        rows = await change_set(session, item.id)
        for each in opened:
            await each.scm.update_pr(
                each.ref,
                body=bodies[each.member.name] + _cross_links(members, rows, each.member.name, exposed),
                draft=None if draft else False,
            )
        lead = _lead(bundle, rows, opened)
        item.pr_url = lead or item.pr_url
        reviewers = payload.get("reviewers") or []
        if reviewers:
            for each in opened:
                await each.scm.request_review(each.ref, list(reviewers))
        number = next(
            (r.pr_number for r in rows if r.pr_url == item.pr_url),
            opened[0].ref.number if opened else None,
        )
        answer: dict[str, Any] = {"pr_url": item.pr_url, "number": number}
        if several:
            answer["change_set"] = [
                {"repository": r.repository, "pr_url": r.pr_url, "number": r.pr_number} for r in rows
            ]
        return answer


async def _merged_on_the_forge(
    session: Any, bundle: Any, member: Target, row: ChangeRequest, scm: Any | None = None
) -> bool:
    """Whether a member's recorded pull request was merged on the forge while its webhook never came
    (ADR 0275 §7, review of #2923). The row still says `open`: a re-run would otherwise open a second
    pull request on the merged branch. The forge is asked once, and a merge it reports is recorded, so
    the member is never reopened and the change set's state follows."""
    if row.state != "open" or row.pr_number is None:
        return False
    scm = scm or await scm_for(session, bundle, member.repo.url)
    state = await scm.get_pr(PrRef(repo=repo_slug(member.repo.url), number=row.pr_number))
    if not state.merged:
        return False
    # The commit merged, as `_merge_change_set` records the platform's own merges: a later merge walk
    # finds the member merged at the commit judged there and skips it.
    await record_ended(session, row, merged=True, merged_sha=state.head_sha)
    await session.commit()
    await limit_to_organisations(session, "*")  # the commit ended the transaction's scope
    return True


def _no_branch(absent: list[tuple[str, str]]) -> str:
    """Why there is no pull request to open: no member of the scope has a pushed branch."""
    if len(absent) == 1:
        repo, branch = absent[0]
        return (
            f"no branch: the implementation changed nothing — `{branch}` was never pushed to "
            f"{repo}, so there is no pull request to open"
        )
    if not absent:
        return (
            "no branch: the implementation changed nothing — its scope holds no repository a stage pushed "
            "to, so there is no pull request to open"
        )
    where = ", ".join(f"`{branch}` to {repo}" for repo, branch in absent)
    return (
        f"no branch: the implementation changed nothing — no branch was pushed to any repository of its "
        f"scope ({where}), so there is no pull request to open"
    )


def _lead(bundle: Any, rows: list[ChangeRequest], opened: list[_Opened]) -> str | None:
    """The change set's lead pull request (ADR 0275 §5): the primary's when it has one, else the first
    opened."""
    primary = bundle.config.delivery_section.primary_name
    for row in rows:
        if row.repository == primary and row.pr_url:
            return row.pr_url
    first = next((row.pr_url for row in rows if row.pr_url), None)
    return first or opened[0].ref.url


def _cross_links(
    members: list[Target], rows: list[ChangeRequest], this: str, exposed: frozenset[str] | None = None
) -> str:
    """The section every pull request of a change set of several ends with: each member's, in the scope's
    order, this one named. Empty for a change set of one: its body is the one it always was. Rewritten
    whole each time, so a replay writes the same body (ADR 0008).

    `exposed` names the members whose repository is public or unreadable (ADR 0402): the body of one of
    them lists only those, so a private member's repository name and URL never appear in a public page. A
    member not named there is not listed in it. The body of a private member lists all, as before."""
    if exposed is not None and this in exposed:
        rows = [row for row in rows if row.repository in exposed]
    if len(rows) < 2:
        return ""
    order = {m.name: i for i, m in enumerate(members)}
    listed = sorted(rows, key=lambda r: (order.get(r.repository, len(order)), r.repository))
    lines = ["", "", "## Change set", "This work item changes several repositories, one pull request each:"]
    for row in listed:
        mark = " (this pull request)" if row.repository == this else ""
        merged = " (merged)" if row.state == "merged" else ""
        lines.append(f"- `{row.repository}`{mark}{merged}: {row.pr_url or row.branch}")
    return "\n".join(lines)


#: The document a step may write to be published as the pull request's summary (ADR 0402). No step writes
#: it yet: the work item's title stands in.
PUBLIC_SUMMARY = "public_summary"
FOOTER = ["", "---", "_Opened by Tranibor; the cost and the evidence are on the work item._"]

#: What a repository's visibility reads as: only a positive `private` is private; anything else, a
#: failure included, is handled as public (fail closed, ADR 0402).
Visibility = Literal["public", "private"] | None
#: How long the activity waits for a forge to say whether a repository is public.
VISIBILITY_TIMEOUT_S = 10.0


async def _visibility(scm: Any, repo: str) -> Visibility:
    """What the forge says of `repo`: `private` only on a positive answer. An adapter without the call, an
    error, a timeout or any other answer is `None`, handled as public (ADR 0402)."""
    read = getattr(scm, "repo_visibility", None)
    if read is None:
        return None
    try:
        found = await asyncio.wait_for(read(repo), VISIBILITY_TIMEOUT_S)
    except Exception as error:  # an unreadable repository is handled as public, never as private
        log.warning("repository visibility unreadable", repo=repo, error=str(error))
        return None
    return found if found in ("public", "private") else None


def _exposed(visibility: Visibility) -> bool:
    """Whether the pull request's readers may be anyone: public, or not known to be private."""
    return visibility != "private"


def _item_link(item: Any, project_slug: str, console: str) -> str:
    return f"{console}/p/{project_slug}/items/{item.id}"


def _withheld_pr_body(item: Any, project_slug: str, console: str) -> str:
    """The body of a marked work item's pull request: its key and the link, nothing it read."""
    return "\n".join(
        [f"Work item: {item.tracker_key}", "", WITHHELD, "", _item_link(item, project_slug, console)]
    )


def _short_pr_body(item: Any, documents: dict[str, Any], project_slug: str, console: str) -> str:
    """The body of a pull request anyone may read (ADR 0402): the key, the summary written to be
    published (the `public_summary` document, else the work item's title), the release notes, and the link
    for those who may read the work item. Never the specification, the work item's own text, the plan, the
    review or the documentation report."""
    parts = [f"Work item: {item.tracker_key}", "", str(documents.get(PUBLIC_SUMMARY) or item.title)]
    for name, title in PULL_REQUEST_SECTIONS:
        if name == "release_notes_markdown" and title is not None and documents.get(name):
            parts += ["", f"## {title}", documents[name]]
    link = _item_link(item, project_slug, console)
    parts += ["", f"The work item is readable only by the people of the project: {link}"]
    return "\n".join(parts + FOOTER)


def _pr_body(item: Any, documents: dict[str, Any]) -> str:
    """The PR body, in English (ADR 0039): GitHub shows it. The release notes that a `release_notes`
    agent wrote appear in it; they were read nowhere (S21-22)."""
    parts = [f"Work item: {item.tracker_key}"]
    for name, title in PULL_REQUEST_SECTIONS:
        if title is None:
            # The bare text that heads the body; the work item's own body stands in for a missing spec.
            parts += ["", documents.get(name, item.body_snapshot or "")]
        elif documents.get(name):
            parts += ["", f"## {title}", documents[name]]
    return "\n".join(parts + FOOTER)


def _body_for(
    item: Any,
    documents: dict[str, Any],
    *,
    visibility: Visibility,
    setting: str,
    project_slug: str,
    console: str,
) -> str:
    """The body of one member's pull request (ADR 0402): a private repository gets the withheld body for a
    restricted work item and the full one otherwise, as before; a public or unreadable one gets the
    withheld body for either mark whatever the project chose, else the short one, or the full one when the
    project chose `full`."""
    kind = pull_request_body_kind(exposed=_exposed(visibility), setting=setting, item=item)
    if kind == "withheld":
        return _withheld_pr_body(item, project_slug, console)
    if kind == "full":
        return _pr_body(item, documents)
    return _short_pr_body(item, documents, project_slug, console)


@activity.defn(name="enqueue_merge")
async def enqueue_merge(payload: dict[str, Any]) -> dict[str, Any]:
    """Merge the work item's pull request at the commit its gates judged (ADR 0171).

    The merge names that commit, and the forge refuses it when the pull request's head is elsewhere:
    a typed, non-retryable `HeadMoved`, nothing merged, never a second try without the commit. A
    connector that cannot name a commit is not asked to merge (`MergeUnpinned`). Replayable (ADR
    0008): a pull request already merged at that commit is left as it is.

    A change of several repositories (ADR 0275 §7) merges its pull requests one by one, in
    `delivery.merge_order` (`_merge_change_set`); a work item of one repository merges exactly as it
    always did.
    """
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        if not item.pr_url:
            return {"enqueued": False, "reason": "no pull request"}
        members = await _members_to_merge(session, bundle, item)
        if members:
            return await _merge_change_set(session, bundle, item, members)
        found = _target(bundle, item)
        number = int(item.pr_url.rsplit("/", 1)[-1])
        scm = await scm_for(session, bundle, found.repo.url)
        refusal = merge_at_commit_refusal(scm)
        if refusal is not None:
            raise ApplicationError(refusal, type=MERGE_UNPINNED, non_retryable=True)
        repo = repo_slug(found.repo.url)
        ref = PrRef(repo=repo, number=number)
        sha = judged_commit(item, repo)
        named = "its gates judged"
        if sha is None:
            # No gate ruled in the state the work item merges from: its merge transition carries
            # none, so no verdict is betrayed. The head is read once, here, and the merge names it.
            sha = (await scm.get_pr(ref)).head_sha
            named = "the merge read"
        if not sha:
            raise ApplicationError(
                f"the pull request {item.pr_url} has no head commit the merge could name: nothing was merged",
                type=MERGE_UNPINNED,
                non_retryable=True,
            )
        try:
            await scm.enqueue_merge(ref, sha)
        except MergeConflictError as conflict:
            raise await _conflicted(session, bundle, item, conflict, sha) from conflict
        except HeadMovedError as moved:
            log.warning(
                "merge_refused_head_moved",
                project=bundle.slug,
                work_item=item.tracker_key,
                expected=sha,
                head=moved.actual,
            )
            now = f"is now at {moved.actual[:12]}" if moved.actual else "has moved"
            raise ApplicationError(
                f"the pull request {item.pr_url} moved: {named} {sha[:12]} and its head {now}. Nothing "
                "was merged. Start the work item again (`mark_agent_ready`): its gates will judge the "
                "new head",
                type=HEAD_MOVED,
                non_retryable=True,
            ) from moved
        await _conflict_settled(session, item)
        await _record_landed(session, bundle, item, found, scm, ref, sha)
        return {"enqueued": True, "pr_url": item.pr_url, "sha": sha}


async def _record_landed(
    session: AsyncSession, bundle: Any, item: Any, found: Target, scm: Any, ref: PrRef, sha: str
) -> None:
    """Keep that the one pull request of the work item merged, when the forge says it landed (ADR 0390 §3):
    the work items beside it read it. One a merge queue still holds is recorded by its webhook. The merge is
    made: failing to read it back never fails the step."""
    row = next((row for row in await change_set(session, item.id) if row.repository == found.name), None)
    if row is None or (row.state == "merged" and row.merged_sha == sha):
        return
    try:
        landed = (await scm.get_pr(ref)).merged
    except Exception as error:
        log.warning(
            "merge_not_read_back", project=bundle.slug, work_item=item.tracker_key, error=str(error)[:300]
        )
        return
    if landed:
        await record_merged(session, row, merged_sha=sha)
        await session.commit()


def _conflict_text(item: Any, conflict: MergeConflictError, sha: str) -> str:
    """What the step that resolves a refused merge reads (`inputs: [merge_conflict]`, ADR 0315): written
    by the platform from the forge's answer, never from the work item's text."""
    base = f"`{conflict.base}`" if conflict.base else "its base branch"
    return "\n".join(
        [
            f"The pull request {item.pr_url} could not be merged: its branch conflicts with {base}.",
            f"Nothing was merged. The commit the gates judged was {sha[:12]}.",
            "",
            "This step starts with the base branch already merged into the work branch. The files that "
            "conflicted carry git's conflict markers (`<<<<<<<`, `=======`, `>>>>>>>`): resolve each one so "
            "that the change of this work item and what the base branch brought both hold, then run the "
            "project's checks. Do not rebase, do not reset the branch, do not drop either side wholesale.",
        ]
    )


async def _conflicted(
    session: AsyncSession, bundle: Any, item: Any, conflict: MergeConflictError, sha: str
) -> ApplicationError:
    """The refusal of a merge on a conflict with the base branch (ADR 0315): the conflict is written where
    the next step reads it (`merge_conflict`), and a typed, non-retryable `MergeConflict` is returned for the
    interpreter, which judges it as a failing `mergeable` guarantee: the work item follows `on_fail`."""
    documents = dict(item.documents or {})
    documents[MERGE_CONFLICT_DOCUMENT] = _conflict_text(item, conflict, sha)
    item.documents = documents
    await session.commit()
    log.warning("merge_refused_conflict", project=bundle.slug, work_item=item.tracker_key, base=conflict.base)
    return ApplicationError(
        f"the pull request {item.pr_url} conflicts with "
        f"{f'`{conflict.base}`' if conflict.base else 'its base branch'}: nothing was merged",
        type=MERGE_CONFLICT,
        non_retryable=True,
    )


async def _conflict_settled(session: AsyncSession, item: Any) -> None:
    """A merge that went through erases the conflict a refused one recorded: it has served."""
    documents = dict(item.documents or {})
    if documents.pop(MERGE_CONFLICT_DOCUMENT, None) is not None:
        item.documents = documents
        await session.commit()


def _merge_order(delivery: Any, rows: list[ChangeRequest]) -> list[ChangeRequest]:
    """The change set's pull requests in the order they merge (ADR 0275 §7): the members
    `delivery.merge_order` names first, in its order, then the others in the default order — the
    secondaries as the project declares them, the primary last."""
    primary = delivery.primary_name
    secondaries = [name for name in delivery.repository_names() if name != primary]
    default = [*secondaries, *([primary] if primary else [])]
    listed = list(delivery.merge_order or [])
    ranked = [*listed, *(name for name in default if name not in listed)]
    rank = {name: index for index, name in enumerate(ranked)}
    return sorted(rows, key=lambda row: rank.get(row.repository, len(rank)))


async def _members_to_merge(session: AsyncSession, bundle: Any, item: Any) -> list[ChangeRequest]:
    """The pull requests of the work item's change set, in their merge order; empty — the work item
    merges its one pull request as before — for a scope of one repository, and for a scope of several
    whose change set records none."""
    if len(scope_of(bundle, item)) < 2:
        return []
    rows = [row for row in await change_set(session, item.id) if row.pr_url]
    return _merge_order(bundle.config.delivery_section, rows)


def _stops_the_change(error: Exception, *, merged: bool) -> bool:
    """A forge's answer that stops the change set: the head moved, the merge cannot name a commit, or —
    once a member merged — the forge refused it (a 4xx: a conflict, a pull request that cannot be
    merged). Anything else (a 5xx, a network error, a 4xx before anything merged, as for one repository)
    is raised as it is and retried: the members merged so far are skipped on the retry."""
    if isinstance(error, HeadMovedError | ApplicationError):
        return True
    status = error.status_code if isinstance(error, UpstreamError) else None
    return merged and status is not None and 400 <= status < 500


def _listed(rows: list[ChangeRequest]) -> str:
    return ", ".join(f"`{row.repository}` ({row.pr_url})" for row in rows) or "none"


async def _merge_change_set(
    session: AsyncSession, bundle: Any, item: Any, rows: list[ChangeRequest]
) -> dict[str, Any]:
    """Merge a change of several repositories member by member (ADR 0275 §7), each at the commit its
    gates judged on its repository (ADR 0171).

    A member recorded merged at the commit judged there is skipped: a retry or a replay never merges it
    twice (ADR 0008). Each merge is committed on its row as soon as the forge says it landed. A member
    the forge's merge queue holds ends the walk with `pending`: the interpreter asks again, and the next
    members merge once it landed. The first refusal stops the walk and a merged member is never
    reverted: with none merged yet, the refusal is the one a work item of one repository gets
    (`HeadMoved`, `MergeUnpinned`); with some merged, it is `PartiallyMerged`, naming what merged and
    what did not, and the change set is `partially_merged`."""
    merged: list[tuple[ChangeRequest, str]] = []
    for index, row in enumerate(rows):
        repo = repo_slug(row.url)
        judged = judged_commit(item, repo)
        if row.state == "merged" and row.merged_sha and judged in (None, row.merged_sha):
            merged.append((row, row.merged_sha))
            continue
        ref = PrRef(repo=repo, number=row.pr_number or int(str(row.pr_url).rsplit("/", 1)[-1]))
        scm = await scm_for(session, bundle, row.url)
        sha = judged or ""
        try:
            if (refusal := merge_at_commit_refusal(scm)) is not None:
                raise ApplicationError(refusal, type=MERGE_UNPINNED, non_retryable=True)
            sha = sha or (await scm.get_pr(ref)).head_sha or ""
            if not sha:
                raise ApplicationError(
                    f"the pull request {row.pr_url} has no head commit the merge could name",
                    type=MERGE_UNPINNED,
                    non_retryable=True,
                )
            await scm.enqueue_merge(ref, sha)
            landed = (await scm.get_pr(ref)).merged
        except Exception as error:
            if not _stops_the_change(error, merged=bool(merged)):
                raise
            raise _stopped(bundle, item, row, sha, error, merged, rows[index + 1 :]) from error
        if not landed:
            waiting = f"the merge queue holds `{row.repository}` ({row.pr_url}) at {sha[:12]}"
            log.info(
                "change_set_merge_queued",
                project=bundle.slug,
                work_item=item.tracker_key,
                member=row.repository,
            )
            return {
                "enqueued": True,
                "pending": True,
                "pr_url": item.pr_url,
                "waiting": row.repository,
                "merged": [done.repository for done, _ in merged],
                "detail": f"{waiting}. Merged: {_listed([done for done, _ in merged])}. Not merged yet: "
                f"{_listed(rows[index:])}",
            }
        await record_merged(session, row, merged_sha=sha)
        # Committed as soon as it landed (ADR 0008): a retry skips it, whatever fails after.
        await session.commit()
        await limit_to_organisations(session, "*")  # the commit ended the transaction's scope
        merged.append((row, sha))
    lead = next((sha for row, sha in merged if row.pr_url == item.pr_url), merged[-1][1])
    return {
        "enqueued": True,
        "pr_url": item.pr_url,
        "sha": lead,
        "change_set": [{"repository": row.repository, "sha": sha} for row, sha in merged],
    }


def _stopped(
    bundle: Any,
    item: Any,
    row: ChangeRequest,
    sha: str,
    error: Exception,
    merged: list[tuple[ChangeRequest, str]],
    after: list[ChangeRequest],
) -> ApplicationError:
    """The error a change set's merge stops on, at `row`. Nothing merged yet: the refusal a work item of
    one repository gets, naming the member's pull request. Some merged: `PartiallyMerged`, naming each."""
    if isinstance(error, HeadMovedError):
        now = f"is now at {error.actual[:12]}" if error.actual else "has moved"
        cause = f"its pull request {row.pr_url} moved: its gates judged {sha[:12]} and its head {now}"
        kind = HEAD_MOVED
    elif isinstance(error, ApplicationError):
        cause, kind = str(error.message), str(error.type or MERGE_UNPINNED)
    else:
        cause, kind = f"the forge refused to merge {row.pr_url}: {error}", PARTIALLY_MERGED
    log.warning(
        "change_set_merge_stopped",
        project=bundle.slug,
        work_item=item.tracker_key,
        member=row.repository,
        merged=[done.repository for done, _ in merged],
        reason=kind,
    )
    if not merged:
        return ApplicationError(
            f"`{row.repository}`: {cause}. Nothing was merged. Start the work item again "
            "(`mark_agent_ready`): its gates will judge the new head",
            type=kind,
            non_retryable=True,
        )
    done = ", ".join(f"`{r.repository}` at {s[:12]} ({r.pr_url})" for r, s in merged)
    return ApplicationError(
        f"the change stopped at `{row.repository}`: {cause}. Merged, and never reverted: {done}. Not "
        f"merged: {_listed([row, *after])}. Settle `{row.repository}`, then start the work item again "
        "(`mark_agent_ready`): the members merged are skipped",
        type=PARTIALLY_MERGED,
        non_retryable=True,
    )


@activity.defn(name="ensure_branch")
async def ensure_branch(payload: dict[str, Any]) -> dict[str, Any]:
    """Create the work item's branch in every repository of its scope it may push to (ADR 0275 §5); the
    answer names the lead's, and, for a scope of several, each member's under `branches`."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        members = _scope(bundle, item)
        branches: dict[str, str] = {}
        for member in members:
            if member.access != "write":
                continue  # cloned for the agent to read, never pushed (ADR 0275 §4)
            branch = bundle.config.delivery_section.branch_for(item.tracker_key, repo=member.repo)
            scm = await scm_for(session, bundle, member.repo.url)
            await scm.ensure_branch(repo_slug(member.repo.url), branch, member.repo.default_branch)
            branches[member.name] = branch
        fix(bundle, item, members[0])
        lead = bundle.config.delivery_section.branch_for(item.tracker_key, repo=members[0].repo)
        if len(members) == 1:
            return {"branch": lead}
        return {"branch": lead, "branches": branches}


def _prefixed(name: str, diff: DiffSummary) -> list[DiffFile]:
    """A member's files, workspace-relative (ADR 0275 §3): `<name>/<path>`."""
    return [
        f.model_copy(
            update={"path": f"{name}/{f.path}", "old_path": f"{name}/{f.old_path}" if f.old_path else None}
        )
        for f in diff.files
    ]


async def _combined_diff(
    session: AsyncSession, bundle: Any, item: Any, members: list[Target], *, strict: bool
) -> DiffSummary:
    """The diff of a scope of several (ADR 0275 §6): each member's branch at its head, read once, against
    its default branch, its paths prefixed with its name, one diff for the whole change. A read-only
    member, a member a stage did not push to and a branch that is not there add nothing. `strict` raises
    a head the SCM cannot read; otherwise that member adds nothing either."""
    pushed = pushed_branches(item.documents)
    files: list[DiffFile] = []
    for member in members:
        if member.access != "write" or (pushed and member.name not in pushed):
            continue
        branch = _branch(bundle, item, member, pushed)
        scm = await scm_for(session, bundle, member.repo.url)
        head, unread = await _head(scm, member.repo, branch)
        if unread is not None:
            if strict:
                raise unread
            continue
        if head is None:
            continue
        diff = await scm.compare(repo_slug(member.repo.url), member.repo.default_branch, head)
        files += _prefixed(member.name, diff)
    return DiffSummary(base=members[0].repo.default_branch, files=files)


@activity.defn(name="collect_run_artifacts")
async def collect_run_artifacts(payload: dict[str, Any]) -> dict[str, Any]:
    """File the run's diff in its result: it is what the front end shows. A scope of several files the
    combined diff, its paths prefixed with each repository's name (ADR 0275 §6)."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        run = await session.get(Run, payload["run_id"])
        if run is None or not run.result:
            return {"files": 0}
        members = scope_or_none(bundle, item) or []
        found = members[0] if members else None
        if found is None:
            # A project without a repository: there is no diff to file, and that is not an
            # error. This activity is called after EVERY agent step, including those of a trade that
            # writes no code file; failing killed the work item right after a successful step. Seen on
            # the bench of 2026-09-24: the HR sourcing succeeded, then the workflow died on "no repository".
            # A target the project does not serve has no diff either; the next stage says why.
            return {"files": 0}
        repo = repo_slug(found.repo.url)
        branch = bundle.config.delivery_section.branch_for(item.tracker_key, repo=found.repo)
        try:
            if len(members) > 1:
                diff = await _combined_diff(session, bundle, item, members, strict=False)
            else:
                scm = await scm_for(session, bundle, found.repo.url)
                # The diff of the commit at the head of the branch, read once (ADR 0171); a branch that
                # is not there is compared by its name, and the SCM answers as it did.
                head_of = getattr(scm, "head_of", None)
                head = await head_of(repo, branch) if head_of is not None else None
                diff = await scm.compare(repo, found.repo.default_branch, head or branch)
        except Exception:
            return {"files": 0}
        result = StageResult.model_validate(run.result)
        result.artifacts.reports["diff_files"] = json.dumps(
            [
                {"path": f.path, "status": f.status, "additions": f.additions, "deletions": f.deletions}
                for f in diff.files
            ]
        )
        result.artifacts.reports["base"] = found.repo.default_branch
        # The diff as named facts (ADR 0181 C2): the source control's count replaces the runner's.
        result.evidence.facts = {
            **(result.evidence.facts or {}),
            "diff_files": len(diff.files),
            "diff_lines": diff.additions + diff.deletions,
        }
        run.result = result.model_dump(mode="json", by_alias=True)
        await record_the_diff(session, item, run, diff)
        return {"files": len(diff.files)}


async def _head(scm: Any, repo_config: Any, branch: str) -> tuple[str | None, Exception | None]:
    """The commit the head of `branch` is at (ADR 0171): `(sha, None)`; `(None, None)` when there is no
    such branch; `(None, error)` when the SCM cannot say."""
    head_of = getattr(scm, "head_of", None)
    if head_of is None:
        return None, UpstreamError("scm", f"the `{type(scm).__name__}` SCM cannot read the head of a branch")
    try:
        return await head_of(repo_slug(repo_config.url), branch), None
    except Exception as exc:
        return None, exc


@activity.defn(name="check_scope_violations")
async def check_scope_violations(payload: dict[str, Any]) -> list[str]:
    """The changed paths outside the work item's allowed paths or inside the project's denied ones. A scope
    of several reads every member's branch, its paths prefixed with the member's name, as the allowed and
    denied paths are written for it (ADR 0275 §3)."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        allowed = list(item.allowed_paths or [])
        denied = bundle.engine.deny_paths()
        members = scope_or_none(bundle, item) or []
        repo_config = members[0].repo if members else None
        if not (allowed or denied) or repo_config is None:
            # Without a repository there are no files to compare: no violation to report. That is
            # an absence of material, not an absence of violation, and the `scope_respected`
            # guarantee refuses (`diff_available`).
            return []
        if len(members) > 1:
            diff = await _combined_diff(session, bundle, item, members, strict=True)
            # The policy's denied paths are written from a repository's root: under every member here.
            denied = in_every_member(denied, [m.name for m in members])
        else:
            repo = repo_slug(repo_config.url)
            branch = bundle.config.delivery_section.branch_for(item.tracker_key, repo=repo_config)
            scm = await scm_for(session, bundle, repo_config.url)
            # The commit at the head of the branch, read once (ADR 0171); a branch that is not there is
            # compared by its name, and the SCM answers as it did.
            head, unread = await _head(scm, repo_config, branch)
            if unread is not None:
                raise unread
            diff = await scm.compare(repo, repo_config.default_branch, head or branch)
        return [
            path
            for path in diff.paths()
            if matches_any(path, denied) or (allowed and not matches_any(path, allowed))
        ]
