# SPDX-License-Identifier: Apache-2.0
"""A work item's repositories, its scope, where a caller can be answered (ADR 0124, ADR 0275).

`fields.repository` names one of the project's repositories (a string) or several (a list, at most
`MAX_SCOPE`); absent, the project's `delivery.work_item_scope` says which. A caller who gives it — a
person, the API, a door, a trigger, a schedule, a fan-out — is refused at once when it names one the
project does not hold, or too many (422). Once the scope is fixed (its first step on git), a person may
widen it; narrowing it is refused (409, `narrowing_removes`) when a member it drops already holds a
pushed branch or a pull request, the work item's change set (ADR 0275 §2). A tracker label is copied as
written: the tracker cannot be answered, and the first stage that touches git refuses an unknown name
(the orchestrator's `RepositoryRefused`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ProjectConfig
from tranibor_core.domain import REPOSITORY_FIELD
from tranibor_core.repositories import (
    FIXED_KEY,
    RepositoryRefusedError,
    asked,
    fixed,
    fixed_name,
    fixed_scope,
    from_labels,
    narrowing_removes,
    scope,
    unknown,
)

from ..db.models import Project, Run, WorkItem
from ..errors import conflict, unprocessable

#: The code of the 409 a narrowing answers when it drops a repository the work item already changed.
NARROWING_REMOVES = "narrowing_removes"


class RepositoryView(NamedTuple):
    """What the work item's page says of its repositories."""

    #: The lead of its scope (the primary when it is a member, else the first named); `None` without one.
    workspace: str | None
    #: Whether a step touched git, so its scope may widen and only lose what it has not changed.
    fixed: bool
    #: Its whole scope, the lead first; empty for a project without a repository.
    workspaces: list[str]


def config_of(project: Project) -> ProjectConfig | None:
    """The project's configuration as the model reads it; `None` for one stored before a field it no
    longer accepts (a work item is still readable then)."""
    try:
        return ProjectConfig.model_validate(project.config or {})
    except ValidationError:
        return None


def refuse_unknown_repository(project: Project, fields: Mapping[str, Any]) -> None:
    """A `fields.repository` that names no repository of the project, one of a list that does not, or
    more than a scope holds: 422, with the names the project holds."""
    if fields.get(REPOSITORY_FIELD) is None:
        return
    config = config_of(project)
    why = unknown(config, fields[REPOSITORY_FIELD]) if config is not None else None
    if why is not None:
        raise unprocessable(why, [{"loc": ["fields", REPOSITORY_FIELD], "msg": "unknown repository"}])


def birth_fields(project: Project, fields: Mapping[str, Any], labels: Iterable[str]) -> dict[str, Any]:
    """The fields a work item is born with: a given `repository` (a name or a list of names) is
    checked; without one, a `repository:<name>` label names it, copied as written (ADR 0124 §2)."""
    refuse_unknown_repository(project, fields)
    if fields.get(REPOSITORY_FIELD) is None and (labelled := from_labels(labels)) is not None:
        # A project without a repository has nothing to choose: its label is a tag like any other.
        config = config_of(project)
        if config is not None and config.delivery_section.has_repo:
            return {**fields, REPOSITORY_FIELD: labelled}
    return dict(fields)


async def _cloned(session: AsyncSession, items: Sequence[WorkItem]) -> set[str]:
    """The ids of the work items one of whose runs cloned a repository (its recorded
    `StageInput.delivery.repo`): one query for all of them, none for none."""
    if not items:
        return set()
    rows = await session.execute(
        select(Run.work_item_id, Run.stage_input).where(Run.work_item_id.in_([item.id for item in items]))
    )
    return {
        str(work_item_id)
        for work_item_id, recorded in rows
        if isinstance(recorded, dict) and (recorded.get("delivery") or {}).get("repo")
    }


def _asks_the_runs(config: ProjectConfig, item: WorkItem) -> bool:
    """Whether only the work item's runs can still say it is fixed: nothing else said it, the project
    has a choice of repositories and no pull request names one."""
    return (
        fixed(item.documents) is None
        and config.delivery_section.has_repo
        and bool(config.delivery_section.repositories)
        and not item.pr_url
    )


def _fixed_with(config: ProjectConfig, item: WorkItem, *, cloned: bool) -> str | None:
    if (kept := fixed(item.documents)) is not None or not config.delivery_section.has_repo:
        return kept
    return fixed_name(config, item.fields, item.documents, has_pull_request=bool(item.pr_url), cloned=cloned)


async def fixed_repository(session: AsyncSession, config: ProjectConfig, item: WorkItem) -> str | None:
    """The lead of the scope the work item is fixed to (ADR 0124 §3), `None` while it may change."""
    # A run that cloned before its project held a second repository fixes it too; asked only where a
    # choice exists and nothing else said it.
    cloned = _asks_the_runs(config, item) and item.id in await _cloned(session, [item])
    return _fixed_with(config, item, cloned=cloned)


# --- The change set ---------------------------------------------------------------------------------


def _address(url: str) -> str:
    """A repository or pull request URL as two of them compare: host and path, lower case, without the
    scheme, the user, `.git` or a trailing slash (`git@host:a/b.git` and `https://host/a/b` agree)."""
    text = url.strip().lower().split("://", 1)[-1]
    head, _, rest = text.partition("/")
    host = head.rsplit("@", 1)[-1]
    if ":" in host and not host.split(":", 1)[1].isdigit():  # `git@host:owner/name`, not `host:8443`
        host, _, first = host.partition(":")
        rest = f"{first}/{rest}" if rest else first
    return f"{host}/{rest}".removesuffix("/").removesuffix(".git")


def _named_url(config: ProjectConfig, url: str) -> str | None:
    """The name, in the project, of the repository at `url`; `None` when it holds none there."""
    wanted = _address(url)
    for name in config.delivery_section.repository_names():
        repo = config.delivery_section.repository_named(name)
        if repo is not None and _address(repo.url) == wanted:
            return name
    return None


def _holding_the_pull_request(config: ProjectConfig, pr_url: str) -> str | None:
    """The repository a pull request's URL lives under (GitHub's `/pull/`, GitLab's
    `/-/merge_requests/`, Azure DevOps' `/pullrequest/` all extend the repository's address)."""
    wanted = _address(pr_url)
    for name in config.delivery_section.repository_names():
        repo = config.delivery_section.repository_named(name)
        if repo is not None and wanted.startswith(_address(repo.url) + "/"):
            return name
    return None


def _named_slug(config: ProjectConfig, slug: str) -> str | None:
    """The repository an `owner/name` (the judged commit's record) designates."""
    for name in config.delivery_section.repository_names():
        repo = config.delivery_section.repository_named(name)
        if repo is not None and "/".join(_address(repo.url).split("/")[-2:]) == slug.lower():
            return name
    return None


def _pushed(config: ProjectConfig, stage_input: Any, result: Any) -> set[str]:
    """The repositories a run's recorded result says it pushed a branch to: each member of
    `delivery.repositories` (ADR 0275 §5), and the lead (`stage_input.delivery.repo`) for its
    `delivery.branch`."""
    delivery = (result or {}).get("delivery") if isinstance(result, dict) else None
    if not isinstance(delivery, dict):
        return set()
    names = {
        str(member["name"])
        for member in delivery.get("repositories") or []
        if isinstance(member, dict) and member.get("name") and member.get("branch")
    }
    lead = ((stage_input or {}).get("delivery") or {}).get("repo") if isinstance(stage_input, dict) else None
    if (
        delivery.get("branch")
        and isinstance(lead, dict)
        and isinstance(lead.get("url"), str)
        and (name := _named_url(config, lead["url"])) is not None
    ):
        names.add(name)
    return names


async def changed_repositories(
    session: AsyncSession, config: ProjectConfig, item: WorkItem, *, lead: str | None
) -> set[str]:
    """The repositories in which the work item holds a pushed branch or a pull request: its change set
    (ADR 0275 §5), what a narrowing may not drop.

    The seam S58-12 extends: until the `change_requests` table holds one row per member, the change set
    is read from what records it today — the repository of `item.pr_url` (`lead`, the fixed scope's lead,
    when its URL names none of the project's), the repository whose commit the gates judged
    (`documents.judged_commit`), and the branches the work item's runs report having pushed."""
    found: set[str] = set()
    if item.pr_url:
        holder = _holding_the_pull_request(config, item.pr_url) or lead
        if holder is not None:
            found.add(holder)
    judged = (item.documents or {}).get("judged_commit")
    if (
        isinstance(judged, dict)
        and isinstance(judged.get("repository"), str)
        and (name := _named_slug(config, judged["repository"])) is not None
    ):
        found.add(name)
    rows = await session.execute(
        select(Run.stage_input, Run.result).where(Run.work_item_id == item.id, Run.result.is_not(None))
    )
    for stage_input, result in rows:
        found |= _pushed(config, stage_input, result)
    # The change set's own rows and the per-repository branches the stages recorded (S58-11, S58-12).
    from .change_requests import members_with_change

    found |= set(await members_with_change(session, item.id))
    return found


# --- A person's change -------------------------------------------------------------------------------


def _quoted(names: Iterable[str]) -> str:
    return ", ".join(f"`{n}`" for n in names)


def _with_fixed(documents: Mapping[str, Any] | None, names: Sequence[str]) -> dict[str, Any]:
    """`documents` with the scope fixed to `names` (a string for one, a list for several), or unfixed."""
    written = {k: v for k, v in (documents or {}).items() if k != FIXED_KEY}
    if names:
        written[FIXED_KEY] = names[0] if len(names) == 1 else list(names)
    return written


async def apply_repository_change(
    session: AsyncSession, project: Project, item: WorkItem, change: Mapping[str, Any]
) -> None:
    """A person's change of `fields.repository` (`PATCH`, a task's values), checked before it is written.

    An unknown name, or more than a scope holds, is 422. A work item whose scope is fixed may widen it;
    a change that drops a fixed member holding a pushed branch or a pull request is 409
    (`narrowing_removes`, ADR 0275 §2). A change that drops only members it has not changed is taken, and
    the fixed scope keeps the others (unfixed when none is left: the next step on git fixes it again)."""
    if REPOSITORY_FIELD not in change:
        return
    refuse_unknown_repository(project, change)
    config = config_of(project)
    if config is None or not config.delivery_section.has_repo:
        return
    lead = await fixed_repository(session, config, item)
    if lead is None:
        return
    kept = fixed_scope(item.documents) or [lead]
    removed = narrowing_removes(kept, change[REPOSITORY_FIELD])
    if removed:
        changed = await changed_repositories(session, config, item, lead=lead)
        if refused := [n for n in removed if n in changed]:
            raise conflict(
                f"the work item holds a pushed branch or a pull request on {_quoted(refused)} since its "
                "first step there, and the new `fields.repository` leaves it out: a work item's repositories "
                "may widen, and drop one it has not changed yet, never one it has (ADR 0275 §2); keep "
                f"{_quoted(refused)} in `fields.repository`",
                extra={"code": NARROWING_REMOVES, "repositories": refused},
            )
    if config.delivery_section.repositories:
        # The fixed scope, written down: a scope fixed by a pull request or a run alone would otherwise
        # move with the field it just let change.
        remaining = [n for n in kept if n not in removed]
        if remaining != fixed_scope(item.documents):
            item.documents = _with_fixed(item.documents, remaining)


# --- The work item's page ----------------------------------------------------------------------------


def _scope_names(config: ProjectConfig, item: WorkItem) -> list[str] | None:
    """The names of the work item's scope, its lead first; `None` when it names what the project does
    not hold (the first stage on git refuses it)."""
    try:
        return [member.name for member in scope(config, item.fields, item.documents)]
    except RepositoryRefusedError:
        return None


def _view(config: ProjectConfig, item: WorkItem, *, cloned: bool) -> RepositoryView:
    kept = _fixed_with(config, item, cloned=cloned)
    names = _scope_names(config, item)
    if names:
        return RepositoryView(names[0], kept is not None, names)
    # A field the project cannot serve: the page still says what the work item was fixed to, or asked.
    workspace = kept or asked(item.fields) or config.delivery_section.primary_name
    return RepositoryView(workspace, kept is not None, [workspace] if workspace is not None else [])


async def repository_view(session: AsyncSession, project: Project, item: WorkItem) -> RepositoryView:
    """What the work item's page says: the repository it works on, whether that is fixed, its scope."""
    return (await repository_views(session, project, [item]))[item.id]


async def repository_views(
    session: AsyncSession, project: Project, items: Sequence[WorkItem]
) -> dict[str, RepositoryView]:
    """`repository_view` of each work item of the project, by id: at most one query for a page (#2285)."""
    config = config_of(project)
    if config is None or not config.delivery_section.has_repo:
        return {item.id: RepositoryView(None, False, []) for item in items}
    cloned = await _cloned(session, [item for item in items if _asks_the_runs(config, item)])
    return {item.id: _view(config, item, cloned=item.id in cloned) for item in items}


__all__ = [
    "NARROWING_REMOVES",
    "RepositoryView",
    "apply_repository_change",
    "birth_fields",
    "changed_repositories",
    "config_of",
    "fixed_repository",
    "refuse_unknown_repository",
    "repository_view",
    "repository_views",
]
