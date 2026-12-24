# SPDX-License-Identifier: Apache-2.0
"""The `delivery` context provider and its `judged` hook (ADR 0181, round C2): what the twelve gates of
software delivery read, and what the plugin does once they ruled.

They were the gate activity's own code (`tranibor_orchestrator.activities.gates.evaluate_gates`) until
round C2. The activity now calls the provider when a declared gate reads it, and the hook after every
evaluation, through the core's gate seam (`tranibor_core.gates.context_provider`). The activity's name
and its payload did not change, so no recorded history moves.

The provider reads the head of the work item's branch ONCE (ADR 0171) and every read of the branch is a
read of that commit: the diff from the default branch, the run's own writes since the commit it began
on, the default branch's files for `adr_number_free`, the pull request's checks and review when its
head is that commit, and whether the branch exists. The hook marks the pull request's checks with the
verdicts (`tranibor/scope`, `tranibor/evidence`), leaves the judged commit on the work item for the
merge to name, and adds `head_sha` to each verdict's line of the run's journal.

The worker's modules are imported when the provider is called, not when the extension loads: a process
that only validates workflows (the API's publication, the CLI) registers the gates without the worker.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tranibor_contracts import wire
from tranibor_contracts.delivery import branch_of
from tranibor_core.gates import (
    ALREADY_FIXED_GATE,
    JudgedRequest,
    ProviderRequest,
    judged_on_a_run,
    scan_secrets,
    unchanged_run,
)
from tranibor_core.repositories import Target

from .gates import (
    ADR_PATTERN,
    CI_GREEN,
    DIFF_GATES,
    PULL_REQUEST_GATES,
    SCAN_OK,
    DeliveryFacts,
    member_pattern,
)

#: The check-runs the verdicts are published as on the pull request (S3-05): `tranibor/<check>` (ADR 0226,
#: R9c: the former twin is not posted since 0.34.0).
CHECK_RUNS = {
    "scope_respected": (wire.check_name("scope"),),
    "evidence_present": (wire.check_name("evidence"),),
}

#: The run's report of the commit where it began (S22-11); in a scope of several repositories, each
#: member's is `start_commit:<name>` (S58-09).
START_COMMIT = "start_commit"


async def read_delivery_facts(request: ProviderRequest) -> Mapping[str, Any]:
    """The `delivery` facts of one evaluation, for the declarations in `request.gates`."""
    from tranibor_api.db.models import Run
    from tranibor_orchestrator.activities.base import load_work_item
    from tranibor_orchestrator.activities.repositories import target_or_none

    from .connectors import scm_of
    from .source_control import scm_for

    session, bundle, result = request.session, request.project, request.result
    item = await load_work_item(session, request.work_item_id)
    run = await session.get(Run, request.run_id) if request.run_id else None
    gates: list[dict[str, Any]] = [{"name": name, "params": dict(params)} for name, params in request.gates]

    allowed = list(run.allowed_paths if run else item.allowed_paths or [])
    # A change set of several repositories (ADR 0275 §6): every member read as the one repository is,
    # then one set of facts for the whole change.
    members = await change_set_members(session, bundle, item)
    if members:
        parts: list[tuple[ChangeSetMember, DeliveryFacts]] = []
        for member in members:
            read = await _facts_of(
                request,
                run,
                gates,
                allowed,
                await scm_for(session, bundle, member.target.repo.url),
                member.target.repo,
                member.branch,
                member.pr_url,
                # Where the run began in this member: the runner reports it per member (S58-09).
                start_report=f"{START_COMMIT}:{member.target.name}",
                member=member.target.name,
                names=[m.target.name for m in members],
                size=item.size,
            )
            parts.append((member, read))
        return combine(parts).as_mapping()
    # Without a repository there is no diff, and no error either: the guarantee refuses by itself
    # (`diff_available`), which is exactly what we want it to do. The repository is the work item's
    # target (ADR 0124); one the project does not serve has no diff either.
    found = target_or_none(bundle, item)
    repo_config = found.repo if found is not None else None
    scm = (
        await scm_for(session, bundle, repo_config.url)
        if repo_config is not None
        else scm_of(bundle.adapters)
    )
    branch = (branch_of(result.artifacts) if result else None) or (
        bundle.config.delivery_section.branch_for(item.tracker_key, repo=repo_config)
        if repo_config is not None
        else ""
    )
    facts = await _facts_of(
        request, run, gates, allowed, scm, repo_config, branch, item.pr_url, size=item.size
    )
    return facts.as_mapping()


async def _facts_of(  # noqa: PLR0913 - one repository's reads, with what the evaluation already holds
    request: ProviderRequest,
    run: Any,
    gates: list[dict[str, Any]],
    allowed: list[str],
    scm: Any,
    repo_config: Any,
    branch: str,
    pr_url: str | None,
    *,
    start_report: str = START_COMMIT,
    member: str | None = None,
    names: Sequence[str] = (),
    size: str | None = None,
) -> DeliveryFacts:
    """The facts of one repository: the head of its branch read once, its diff, its pull request's checks
    and review on that commit. A work item of one repository is exactly this; a change set of several
    reads it for each `member` (of the members `names`), then `combine`s them."""
    from tranibor_adapters.errors import UpstreamError
    from tranibor_orchestrator.activities.repositories import repo_slug

    bundle, result = request.project, request.result
    diff = None
    changed: list[str] = []
    additions = deletions = 0
    secrets: list[str] = []
    added: dict[str, str] = {}
    file_lines: dict[str, int] = {}
    needs_diff = any(g["name"] in DIFF_GATES for g in gates)
    # The commit this evaluation judges (ADR 0171): the head of the branch, read once. Every read of
    # the branch below is a read of THAT commit, never of what the name designates by then.
    head, head_unread = await head_of(scm, repo_config, branch)
    if needs_diff and repo_config is not None:
        repo = repo_slug(repo_config.url)
        try:
            if head is None:
                # No commit to compare: the branch is not there — what a comparison by name answered
                # with a 404 — or its head could not be read.
                raise head_unread or UpstreamError("scm", f"no branch `{branch}`", status_code=404)
            diff = await scm.compare(repo, repo_config.default_branch, head)
        except Exception as exc:
            # A run that changed nothing pushed no branch: its diff is EMPTY, not unreadable (#536).
            # Any other failure stays "diff unavailable" and the guarantee refuses.
            diff = empty_diff_of_unchanged_run(
                exc, result, repo_config.default_branch, branch, cloned=_run_cloned(run)
            )
        if diff is not None:
            changed = diff.paths()
            additions, deletions = diff.additions, diff.deletions
            file_lines = {file.path: file.additions + file.deletions for file in diff.files}
            for file in diff.files:
                if file.patch:
                    secrets.extend(scan_secrets(file.patch))
                    added[file.path] = added_text_of(file.patch)

    reads_branch = any(g["name"] == ALREADY_FIXED_GATE for g in gates)
    branch_pushed = await _branch_pushed(scm, repo_config, branch) if reads_branch else None

    ci_status = review_state = None
    scans: dict[str, str] = {}
    signed: bool | None = None
    asked = any(g["name"] == "ci_green" for g in gates)
    project_ci = None if pr_url else "no_pr"
    if any(g["name"] in PULL_REQUEST_GATES for g in gates) and pr_url and repo_config is not None:
        ci_status, review_state, scans, signed, project_ci = await _pull_request_state(
            scm, repo_slug(repo_config.url), pr_url, head
        )

    # The scope is judged on what the RUN wrote, since the commit where it began (S22-11): from the
    # base, it counted the work of the earlier steps. On the dev tenant, on 10/09, the ADR of study #5
    # turned red on the Makefile that the framing step had pushed. A declaration that says `over:
    # work_item` reads the whole diff instead, and no run (ADR 0171).
    run_scope = (
        await _run_diff(scm, repo_config, result, head, gates, start_report) if diff is not None else None
    )
    if run_scope is not None:
        # What the base branch brought in is charged to no run, whoever merged it (ADR 0315 §6): a person
        # who merges or rebases the work branch onto the base after the last run pushes the base's files
        # between the run's start and the judged commit. A file the branch no longer changes against the
        # base is not the run's work, so only the files of the work item's own diff stay.
        own = set(changed)
        run_scope = [path for path in run_scope if path in own]
    default_branch_files: list[str] | None = None
    patterns = sorted(
        {str(g["params"].get("pattern") or ADR_PATTERN) for g in gates if g["name"] == "adr_number_free"}
    )
    if member is not None:
        # A member of a change set lists its own default branch, in the folder each pattern names inside
        # it, and only for a pattern its change matches: a member that adds no record needs no list.
        inside = [member_pattern(p, member, names) for p in patterns]
        patterns = sorted(
            {p for p in inside if p is not None and any(fnmatch.fnmatch(path, p) for path in changed)}
        )
        if diff is not None and not patterns:
            default_branch_files = []
    if diff is not None and patterns:
        # The files of each declaration's folder, together: each declaration keeps those its own
        # pattern matches. One folder unread, and none is said to be listed.
        listed = [await _default_branch_files(scm, repo_config, pattern) for pattern in patterns]
        if all(files is not None for files in listed):
            default_branch_files = sorted({path for files in listed for path in files or []})

    # The policy's diff bounds are the plugin's section (`delivery.scope`, ADR 0181): the core's policy
    # engine does not read them. A bound by size is read for the work item's size.
    bounds = bundle.engine.policy.delivery.scope
    max_files, max_lines = bounds.for_size(size)
    return DeliveryFacts(
        # `needs_diff` says a guarantee depends on it; `diff` says whether we got it.
        diff_available=(diff is not None) if needs_diff else True,
        changed_files=changed,
        additions=additions,
        deletions=deletions,
        run_changed_files=run_scope,
        allowed_paths=allowed,
        denied_paths=bundle.engine.deny_paths(),
        secrets_found=sorted(set(secrets)),
        added_text=added,
        default_branch_files=default_branch_files,
        max_diff=(int(max_files), int(max_lines)),
        size=size,
        diff_exclude=bounds.excluded(),
        file_lines=file_lines,
        ci_status=ci_status,
        project_ci=project_ci if asked else None,
        review_state=review_state,
        scans=scans,
        signed=signed,
        branch_pushed=branch_pushed,
        head_sha=head,
        repository=repo_slug(repo_config.url) if repo_config is not None else None,
        branch=branch or None,
    )


async def judged(judgment: JudgedRequest) -> Mapping[str, Any] | None:
    """After every evaluation: the verdicts marked on the pull request, on the commit they were given on;
    that commit left on the work item, for the merge to name (ADR 0171); `head_sha` for the journal.

    The commit is the one the provider read when a gate of the plugin was declared, else the head read
    here, once: a merge transition whose gates are all the core's still names what was judged."""
    from tranibor_orchestrator.activities.base import load_work_item
    from tranibor_orchestrator.activities.judged import record_judged
    from tranibor_orchestrator.activities.repositories import repo_slug, target_or_none

    from .source_control import scm_for

    request = judgment.request
    session, bundle = request.session, request.project
    item = await load_work_item(session, request.work_item_id)
    if judgment.facts is not None:
        provided = DeliveryFacts.from_mapping(judgment.facts).members
        if provided:
            return await _judged_members(session, bundle, item, judgment.outcomes, provided)
    else:
        members = await change_set_members(session, bundle, item)
        if members:
            read = []
            for member in members:
                scm = await scm_for(session, bundle, member.target.repo.url)
                head, _ = await head_of(scm, member.target.repo, member.branch)
                read.append(member.as_mapping(head))
            return await _judged_members(session, bundle, item, judgment.outcomes, read)
    found = target_or_none(bundle, item)
    if found is None:
        return None
    repo_config = found.repo
    scm = await scm_for(session, bundle, repo_config.url)
    if judgment.facts is not None:
        facts = DeliveryFacts.from_mapping(judgment.facts)
        head, branch = facts.head_sha, facts.branch or ""
    else:
        result = request.result
        branch = (
            branch_of(result.artifacts) if result else None
        ) or bundle.config.delivery_section.branch_for(item.tracker_key, repo=repo_config)
        head, _ = await head_of(scm, repo_config, branch)
    if head is None:
        return None
    repo = repo_slug(repo_config.url)
    await _publish_check_runs(scm, repo, item.pr_url, judgment.outcomes, head)
    # What the merge will name: the commit these verdicts are about, and no other.
    record_judged(item, repository=repo, branch=branch, sha=head)
    return {"head_sha": head}


async def _judged_members(
    session: Any, bundle: Any, item: Any, outcomes: Any, members: list[dict[str, Any]]
) -> Mapping[str, Any] | None:
    """The verdicts on a change set of several (ADR 0275 §6): marked on each member's pull request at the
    member's own judged commit, and each commit recorded by repository for the merge to name. The
    journal's `head_sha` is the lead member's."""
    from tranibor_orchestrator.activities.judged import record_judged
    from tranibor_orchestrator.activities.repositories import repo_slug

    from .source_control import scm_for

    names = {str(m["name"]) for m in members}
    lead: str | None = None
    for member in members:
        head = member.get("head_sha")
        if not head:
            continue  # its branch could not be read: nothing judged there, nothing for a merge to name
        url = str(member["url"])
        scm = await scm_for(session, bundle, url)
        repo = repo_slug(url)
        await _publish_check_runs(
            scm, repo, member.get("pr_url"), outcomes, head, member=str(member["name"]), names=names
        )
        record_judged(item, repository=repo, branch=str(member["branch"]), sha=head)
        lead = lead or head
    return {"head_sha": lead} if lead else None


@dataclass(frozen=True, slots=True)
class ChangeSetMember:
    """A repository of the work item's change set the gates judge: a `write` member of its scope with a
    pull request (a `change_requests` row) or a branch a stage pushed (`documents.repositories`)."""

    target: Target
    branch: str
    pr_url: str | None = None

    def as_mapping(self, head: str | None, **facts: Any) -> dict[str, Any]:
        """What `DeliveryFacts.members` says of it: its name, address, branch, judged commit and pull
        request, and the pull request's facts on that commit."""
        return {
            "name": self.target.name,
            "url": self.target.repo.url,
            "branch": self.branch,
            "head_sha": head,
            "pr_url": self.pr_url,
            **facts,
        }


async def change_set_members(session: Any, bundle: Any, item: Any) -> list[ChangeSetMember]:
    """The members the gates of a scope of several repositories judge, in the scope's order (ADR 0275 §6).

    Empty — the work item is judged as one repository, exactly as before — for a scope of one, and for
    a scope of several where nothing changed yet. A read-only member, and one with neither a pull
    request nor a pushed branch, proposes nothing and is left out."""
    from tranibor_api.services.change_requests import change_set, pushed_branches
    from tranibor_orchestrator.activities.repositories import scope_or_none

    scope = scope_or_none(bundle, item) or []
    if len(scope) < 2:
        return []
    rows = {row.repository: row for row in await change_set(session, item.id) if row.pr_url}
    pushed = pushed_branches(item.documents)
    found: list[ChangeSetMember] = []
    for member in scope:
        row = rows.get(member.name)
        recorded = pushed.get(member.name, {}).get("branch")
        if member.access != "write" or (row is None and not recorded):
            continue
        branch = (row.branch if row is not None else None) or str(recorded)
        found.append(ChangeSetMember(member, branch, row.pr_url if row is not None else None))
    return found


#: The CI conclusions that say the CI finished.
CI_FINISHED = frozenset({"success", "succeeded", "failure", "neutral"})


def combine(parts: Sequence[tuple[ChangeSetMember, DeliveryFacts]]) -> DeliveryFacts:
    """One set of facts for a change set of several repositories, from each member's (ADR 0275 §6).

    The diff is one change: each member's paths prefixed with its name (`<name>/<path>`, its workspace
    folder), so the size and scope bounds hold over the whole change. The pull requests' facts are the
    worst of the members': a failure anywhere fails, a pending anywhere is pending. Only the members with
    a pull request say anything of checks or review. The judged commit, repository and branch named
    singly are the lead's (the first member); `members` keeps each one's, for the verdicts to name a
    member and for the judged hook to record and mark each. What the run wrote is known when it is known
    in every member; otherwise the whole diff holds, as for one repository."""
    lead = parts[0][1]

    def prefixed(member: ChangeSetMember, paths: Sequence[str]) -> list[str]:
        return [f"{member.target.name}/{path}" for path in paths]

    changed = [path for member, facts in parts for path in prefixed(member, facts.changed_files)]
    run_changed = (
        None
        if any(facts.run_changed_files is None for _, facts in parts)
        else [path for member, facts in parts for path in prefixed(member, facts.run_changed_files or [])]
    )
    # Each member's default branch, prefixed; which member could not be listed is said per member
    # (`listed`), so that one unread member does not hide what the others listed.
    on_default = (
        None
        if all(facts.default_branch_files is None for _, facts in parts)
        else sorted(
            path for member, facts in parts for path in prefixed(member, facts.default_branch_files or [])
        )
    )
    reviewed = [(member, facts) for member, facts in parts if member.pr_url]
    return DeliveryFacts(
        diff_available=all(facts.diff_available for _, facts in parts),
        changed_files=changed,
        additions=sum(facts.additions for _, facts in parts),
        deletions=sum(facts.deletions for _, facts in parts),
        run_changed_files=run_changed,
        allowed_paths=lead.allowed_paths,
        denied_paths=lead.denied_paths,
        secrets_found=sorted({found for _, facts in parts for found in facts.secrets_found}),
        added_text={
            f"{member.target.name}/{path}": text
            for member, facts in parts
            for path, text in facts.added_text.items()
        },
        default_branch_files=on_default,
        max_diff=lead.max_diff,
        size=lead.size,
        diff_exclude=lead.diff_exclude,
        file_lines={
            f"{member.target.name}/{path}": count
            for member, facts in parts
            for path, count in facts.file_lines.items()
        },
        ci_status=_worst_ci([facts.ci_status for _, facts in reviewed]),
        project_ci=_worst_project_ci([facts.project_ci for _, facts in reviewed]),
        review_state=_worst_review([facts.review_state for _, facts in reviewed]),
        scans=_worst_scans([facts for _, facts in reviewed]),
        signed=_worst_signed([facts.signed for _, facts in reviewed]),
        branch_pushed=_worst_pushed([facts.branch_pushed for _, facts in parts]),
        head_sha=lead.head_sha,
        repository=lead.repository,
        branch=lead.branch,
        members=[
            member.as_mapping(
                facts.head_sha,
                ci_status=facts.ci_status,
                review_state=facts.review_state,
                scans=dict(facts.scans),
                signed=facts.signed,
                listed=facts.default_branch_files is not None,
            )
            for member, facts in parts
        ],
    )


def _worst_ci(statuses: Sequence[str | None]) -> str | None:
    """A failure anywhere, else pending when a member's CI is (`None` when no member has checks at all),
    else green."""
    failed = [s for s in statuses if s is not None and s != "pending" and s not in CI_GREEN]
    if failed:
        return failed[0]
    if any(s is None or s == "pending" for s in statuses):
        return None if all(s is None for s in statuses) else "pending"
    if not statuses:
        return None
    return "success" if "success" in statuses else statuses[0]


def _worst_project_ci(states: Sequence[str | None]) -> str | None:
    """A failure anywhere fails; green only when every member's own CI is."""
    if not states:
        return "no_pr"
    for state in ("failure", None, "pending", "no_checks", "merged"):
        if state in states:
            return state
    return "success"


def _worst_review(states: Sequence[str | None]) -> str | None:
    """Changes requested anywhere, else any other state short of an approval, else pending (`None`) when a
    member has none yet, else approved: approved on one member only is not approved."""
    short = [s for s in states if s is not None and s != "approved"]
    if short:
        return "changes_requested" if "changes_requested" in short else short[0]
    if not states or any(s is None for s in states):
        return None
    return "approved"


def _worst_scans(members: Sequence[DeliveryFacts]) -> dict[str, str]:
    """Each scanner's worst result over the members: failed anywhere fails; absent from a member whose CI
    finished is `missing` (it will never come), absent from one whose CI runs leaves it pending."""
    names = sorted({name for facts in members for name in facts.scans})
    worst: dict[str, str] = {}
    for name in names:
        results = [facts.scans.get(name) for facts in members]
        failed = [r for r in results if r is not None and r not in SCAN_OK]
        if failed:
            worst[name] = failed[0]
            continue
        lacking = [facts for facts in members if facts.scans.get(name) is None]
        if not lacking:
            worst[name] = "ok"
        elif all(facts.ci_status in CI_FINISHED for facts in lacking):
            worst[name] = "missing"
    return worst


def _worst_signed(signed: Sequence[bool | None]) -> bool | None:
    if any(s is False for s in signed):
        return False
    if not signed or any(s is None for s in signed):
        return None
    return True


def _worst_pushed(pushed: Sequence[bool | None]) -> bool | None:
    """`already_fixed_proven` holds only where no branch was pushed: a branch anywhere is pushed."""
    if any(p is True for p in pushed):
        return True
    if any(p is None for p in pushed):
        return None
    return False


async def _pull_request_state(
    scm: Any, repo: str, pr_url: str, head: str | None
) -> tuple[str | None, str | None, dict[str, str], bool | None, str | None]:
    """The checks, the review, the scans and the provenance of the pull request, when its head is the
    judged commit. A pull request whose head is elsewhere says nothing of it: the guarantees stay
    pending and are read again."""
    from tranibor_core.domain import PrRef

    last = pr_url.rsplit("/", 1)[-1]
    number = int(last) if last.isdigit() else 0
    if not number:
        return None, None, {}, None, "no_pr"
    try:
        pr = await scm.get_pr(PrRef(repo=repo, number=number))
    except Exception:
        return None, None, {}, None, None
    if head is None or pr.head_sha != head:
        return None, None, {}, None, "merged" if pr.merged else None
    scans = {
        check.name: ("ok" if check.conclusion == "success" else "failed")
        for check in pr.checks
        if check.name in {"semgrep", "trivy", "gitleaks"}
    }
    # The platform's own verdicts are checks of the pull request too: they say nothing of the tests, so the
    # CI is what the project's checks say (ADR 0171, amendment of 2026-12-24). A pull request already merged
    # is not held for a CI that will not come: every check counts there, as before.
    ours = wire.check_name("")
    theirs = pr.model_copy(update={"checks": [c for c in pr.checks if not c.name.startswith(ours)]})
    conclusion = theirs.checks_conclusion()
    project_ci = "merged" if pr.merged else conclusion or "no_checks"
    ci_status = conclusion or (pr.checks_conclusion() if pr.merged else None)
    return ci_status, pr.review_conclusion(), scans, provenance(pr.checks), project_ci


def _run_cloned(run: Any) -> bool:
    """Whether the run cloned the repository: its stage input's `delivery.repo` (ADR 0119, ADR 0181 C2).
    A run not prepared yet is assumed to."""
    stage_input = (run.stage_input if run is not None else None) or {}
    if not stage_input:
        return True
    section = stage_input.get("delivery")
    return isinstance(section, dict) and section.get("repo") is not None


def empty_diff_of_unchanged_run(
    exc: Exception, result: Any, base: str, branch: str, *, cloned: bool = True
) -> Any:
    """The empty diff of a run that changed nothing, or `None` when the diff is truly unreadable.

    On the dev tenant (#536), an implement run found the bug already fixed, changed nothing, and
    pushed no branch: the SCM answered 404 on the comparison and the three diff guarantees refused
    with "diff unavailable", three attempts in a row, then `needs_human`. Both conditions are
    required: the SCM says the branch does not exist (not an outage, a timeout or a 403), AND the
    runner MEASURED an empty change (git's `diff_files` / `diff_lines`, not the agent's word) with
    no commit. A run whose push failed has commits and a non-empty diff: it is still refused.
    """
    from tranibor_adapters.errors import UpstreamError
    from tranibor_core.domain import DiffSummary

    if not (isinstance(exc, UpstreamError) and exc.status_code == 404):
        return None
    # A run that never cloned the repository (`workspace: none`, ADR 0119) cannot have pushed to it:
    # what it wrote in its empty directory is no change to the repository.
    if not cloned:
        return DiffSummary(base=base, head=branch)
    # A runner that does not measure its diff proves nothing; a measured change or a commit is not empty.
    if not unchanged_run(result):
        return None
    return DiffSummary(base=base, head=branch)


async def head_of(scm: Any, repo_config: Any, branch: str) -> tuple[str | None, Exception | None]:
    """The commit the head of `branch` is at, read once per evaluation (ADR 0171).

    `(sha, None)`; `(None, None)` when there is no such branch, or no repository; `(None, error)`
    when the SCM cannot say — a connector that cannot read a head, a 403, an outage. Without a
    commit nothing is judged on the branch: the diff is unavailable, and no merge is named."""
    from tranibor_adapters.errors import UpstreamError
    from tranibor_orchestrator.activities.repositories import repo_slug

    if repo_config is None or not branch:
        return None, None
    read = getattr(scm, "head_of", None)
    if read is None:
        return None, UpstreamError("scm", f"the `{type(scm).__name__}` SCM cannot read the head of a branch")
    try:
        return await read(repo_slug(repo_config.url), branch), None
    except Exception as exc:
        return None, exc


async def _branch_pushed(scm: Any, repo_config: Any, branch: str) -> bool | None:
    """Whether the work item's branch exists on its target repository (S22-47, ADR 0124), for
    `already_fixed_proven`.

    `None` — the guarantee refuses — without a repository, or when the SCM cannot answer: a 403 or
    an outage proves nothing either way."""
    from tranibor_orchestrator.activities.repositories import repo_slug

    if repo_config is None:
        return None
    try:
        return bool(await scm.branch_exists(repo_slug(repo_config.url), branch))
    except Exception:
        return None


async def _run_diff(
    scm: Any,
    repo_config: Any,
    result: Any,
    head: str | None,
    gates: list[dict[str, Any]],
    start_report: str = START_COMMIT,
) -> list[str] | None:
    """The files the run changed, from the commit where it began (the report `start_report`: the
    repository's `start_commit`, a member's `start_commit:<name>`) to the judged one (`head`); `None`
    when the run does not say (a runner older than S22-11), no commit is judged, or the comparison
    fails: the work item's diff then holds. Read only for a guarantee judged on a run: one declared
    `over: work_item` reads the work item's whole diff, and nothing of a run (ADR 0171)."""
    from tranibor_orchestrator.activities.repositories import repo_slug

    start = (result.artifacts.reports.get(start_report) if result else None) or ""
    on_a_run = any(judged_on_a_run(g["name"], g.get("params")) for g in gates)
    if not start or not on_a_run or repo_config is None:
        return None
    if head is None:  # no commit judged: nothing to measure the run against
        return None
    try:
        diff = await scm.compare(repo_slug(repo_config.url), start, head)
    except Exception:
        return None
    return list(diff.paths())


async def _default_branch_files(scm: Any, repo_config: Any, pattern: str) -> list[str] | None:
    """The files already on the target's default branch, in the folder of the pattern of
    `adr_number_free` (`docs/adr/[0-9]...` gives `docs/adr`); `None` when the connector cannot list or
    fails: the guarantee then refuses rather than declare free a number it could not compare."""
    from tranibor_orchestrator.activities.repositories import repo_slug

    list_files = getattr(scm, "list_files", None)
    if repo_config is None or list_files is None:
        return None
    fixed = re.split(r"[*?\[]", pattern, maxsplit=1)[0]
    folder = fixed.rsplit("/", 1)[0] if "/" in fixed else ""
    try:
        return list(await list_files(repo_slug(repo_config.url), repo_config.default_branch, folder))
    except Exception:
        return None


def added_text_of(patch: str) -> str:
    """The lines a unified patch ADDS, without their `+`: a new file, entire."""
    return "\n".join(
        line[1:] for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++")
    )


async def _publish_check_runs(
    scm: Any,
    repo: str,
    pr_url: str | None,
    outcomes: Any,
    head: str,
    *,
    member: str | None = None,
    names: frozenset[str] | set[str] = frozenset(),
) -> None:
    """Check-runs `tranibor/scope` and `tranibor/evidence` (S3-05, ADR 0226 R9c): the verdict is visible in
    the PR,
    on the work item's target repository (ADR 0124), on the commit it was given on (`head`, ADR
    0171) — never on a commit a run declared. On a `member` of a change set of several (ADR 0275 §6),
    the verdict on the whole change, with the annotations of the member's own files, paths as its
    repository writes them."""
    if not pr_url or not hasattr(scm, "create_check_run"):
        return
    for outcome in outcomes:
        annotations = list(outcome.annotations)
        if member is not None:
            annotations = member_annotations(annotations, member, names)
        for name in CHECK_RUNS.get(outcome.name, ()):
            await scm.create_check_run(
                repo,
                head,
                name,
                "success" if outcome.passed else "failure",
                outcome.detail,
                annotations,
            )


def member_annotations(
    annotations: Sequence[str], member: str, names: frozenset[str] | set[str]
) -> list[str]:
    """The annotations of a verdict on a change set that concern `member`: its files without their
    `<member>/` prefix, and any annotation that names no member's file; another member's files are
    left to its own pull request."""
    kept: list[str] = []
    for annotation in annotations:
        first, slash, rest = annotation.partition("/")
        if slash and first in names:
            if first == member:
                kept.append(rest)
        else:
            kept.append(annotation)
    return kept


def provenance(checks: list[Any]) -> bool | None:
    """A finished provenance check on the PR (its name contains `provenance`): true if it succeeded.
    None, or not finished yet: we do not know, and the guarantee will say so when the CI is done."""
    finished = [c for c in checks if "provenance" in c.name.lower() and c.conclusion]
    if not finished:
        return None
    return all(c.conclusion == "success" for c in finished)


__all__ = [
    "CHECK_RUNS",
    "ChangeSetMember",
    "added_text_of",
    "change_set_members",
    "combine",
    "empty_diff_of_unchanged_run",
    "head_of",
    "judged",
    "member_annotations",
    "provenance",
    "read_delivery_facts",
]
