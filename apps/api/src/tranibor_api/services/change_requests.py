# SPDX-License-Identifier: Apache-2.0
"""A work item's change set (ADR 0275 §5): the pull request of each repository it changed, one
`change_requests` row each, committed as soon as it opens.

The software-delivery plugin writes a row when it opens a pull request; the DTO reads them
(`WorkItem.change_set`, `change_set_state`); the API's narrowing of a fixed scope asks
`members_with_change` which members it may no longer drop (ADR 0275 §2); the webhooks match an event's
`(repo_path, branch)` against them (ADR 0275 §9).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import REPOSITORIES_DOCUMENT
from tranibor_core.repositories import fixed_scope

from ..db.models import ChangeRequest, Run, WorkItem

#: The changed paths kept on a merged pull request: a change of more is known by its first ones.
CHANGED_PATHS_MAX = 500
#: How many of a work item's latest runs are looked at for the diff read after them.
_RUNS_READ = 10

#: The `documents` key under which a stage records the branch it pushed in each repository of a scope of
#: several (S58-11): `{"<repository name>": {"branch": ..., "head": ...}}`.


def repository_path(address: str) -> str:
    """`owner/name` of a repository, lower-cased, from any way it is written: the webhooks' normalisation
    (`routers.webhooks.repository_path`), so that an event's repository finds the row."""
    text = address.strip().removesuffix("/").removesuffix(".git").lower()
    text = text.split("://", 1)[-1].replace(":", "/")
    parts = [p for p in text.split("/") if p]
    return "/".join(parts[-2:])


def pushed_branches(documents: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The branch (and head) a stage pushed in each member of a scope of several, by repository name, from
    `documents.repositories`; empty when no stage recorded any."""
    recorded = (documents or {}).get(REPOSITORIES_DOCUMENT)
    if not isinstance(recorded, Mapping):
        return {}
    return {
        str(name): dict(entry)
        for name, entry in recorded.items()
        if isinstance(entry, Mapping) and isinstance(entry.get("branch"), str) and entry["branch"]
    }


async def record_opened(  # noqa: PLR0913 - one row, its facts keyword-only
    session: AsyncSession,
    *,
    org_id: str,
    project_id: str,
    work_item_id: str,
    repository: str,
    url: str,
    branch: str,
    head: str | None,
    pr_url: str | None,
    pr_number: int | None,
) -> ChangeRequest:
    """The row of `repository`'s pull request, created or brought up to date (a replay writes the same row,
    ADR 0008). A member already merged keeps its state: a merged member is never reopened (ADR 0275 §7)."""
    row = (
        await session.execute(
            select(ChangeRequest).where(
                ChangeRequest.work_item_id == work_item_id, ChangeRequest.repository == repository
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = ChangeRequest(
            org_id=org_id,
            project_id=project_id,
            work_item_id=work_item_id,
            repository=repository,
            state="open",
        )
        session.add(row)
    row.repo_path = repository_path(url)
    row.url = url
    row.branch = branch
    row.head = head or row.head
    row.pr_url = pr_url or row.pr_url
    row.pr_number = pr_number if pr_number is not None else row.pr_number
    if row.state != "merged":
        row.state = "open"
    await session.flush()
    return row


async def change_sets(session: AsyncSession, work_item_ids: Sequence[str]) -> dict[str, list[ChangeRequest]]:
    """The change set of each work item, in the order its pull requests opened: one query for a page."""
    found: dict[str, list[ChangeRequest]] = {}
    if not work_item_ids:
        return found
    rows = await session.execute(
        select(ChangeRequest)
        .where(ChangeRequest.work_item_id.in_(list(work_item_ids)))
        .order_by(ChangeRequest.created_at, ChangeRequest.id)
    )
    for row in rows.scalars():
        found.setdefault(row.work_item_id, []).append(row)
    return found


async def change_set(session: AsyncSession, work_item_id: str) -> list[ChangeRequest]:
    """The work item's change set, in the order its pull requests opened."""
    return (await change_sets(session, [work_item_id])).get(work_item_id, [])


def change_set_state(states: Sequence[str]) -> str | None:
    """The change set as a whole (ADR 0275 §7) from its members' states: `merged` when every member is,
    `partially_merged` when one is and another is not, `closed` when every member is closed unmerged,
    `open` otherwise; `None` for an empty change set."""
    if not states:
        return None
    merged = sum(1 for s in states if s == "merged")
    if merged == len(states):
        return "merged"
    if merged:
        return "partially_merged"
    if all(s == "closed" for s in states):
        return "closed"
    return "open"


async def member_of_event(
    session: AsyncSession, *, org_id: str, project_id: str, repository: str, branch: str
) -> ChangeRequest | None:
    """The member of a change set a forge event is about (ADR 0275 §9): the row of `repository`'s pull
    request on `branch`, among the project's own rows only. The webhooks' session sees every organisation:
    the row is bound to the project the event routed to, and to its organisation, so an event never
    reaches a row of another organisation's that names the same `owner/name` and branch. When a branch
    served several work items in turn, the latest one's row."""
    return (
        (
            await session.execute(
                select(ChangeRequest)
                .where(
                    ChangeRequest.org_id == org_id,
                    ChangeRequest.project_id == project_id,
                    ChangeRequest.repo_path == repository_path(repository),
                    ChangeRequest.branch == branch,
                )
                .order_by(ChangeRequest.created_at.desc(), ChangeRequest.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def record_merged(session: AsyncSession, row: ChangeRequest, *, merged_sha: str | None) -> None:
    """`row`'s pull request merged: its state, the commit, when, and what it changed (ADR 0390 §3). Told again
    of the same commit (a retry, a webhook sent twice), it writes nothing more; of another commit, the date
    and the paths follow, a work item that came back having merged a second time."""
    again = row.state == "merged" and merged_sha in (None, row.merged_sha)
    row.state = "merged"
    row.merged_sha = merged_sha or row.merged_sha
    if again and row.merged_at is not None:
        return
    row.merged_at = utcnow()
    row.changed_paths = await _changed_paths(session, row)


async def _changed_paths(session: AsyncSession, row: ChangeRequest) -> list[str] | None:
    """The paths of `row`'s repository that its work item changed, from the diff the source control gave after
    its latest step (`collect_run_artifacts`), never from what an agent said; `None` when none was read."""
    results = await session.execute(
        select(Run.result)
        .where(Run.work_item_id == row.work_item_id, Run.result.is_not(None))
        .order_by(Run.started_at.desc(), Run.id.desc())
        .limit(_RUNS_READ)
    )
    for result in results.scalars():
        reports = ((result or {}).get("artifacts") or {}).get("reports") or {}
        if (diff := reports.get("diff_files")) is None:
            continue
        entries = json.loads(diff) if isinstance(diff, str) else diff
        paths = [str(entry["path"]) for entry in entries if entry.get("path")]
        item = await session.get(WorkItem, row.work_item_id)
        if len(fixed_scope(item.documents if item is not None else None) or []) > 1:
            # The diff of a scope of several names each path under its repository (ADR 0275 §6).
            prefix = f"{row.repository}/"
            paths = [path.removeprefix(prefix) for path in paths if path.startswith(prefix)]
        return paths[:CHANGED_PATHS_MAX]
    return None


async def record_ended(
    session: AsyncSession, row: ChangeRequest, *, merged: bool, merged_sha: str | None
) -> str | None:
    """A member's pull request was merged (`merged_sha`, the commit the merge made) or closed unmerged;
    answers the change set's state once it is recorded (`change_set_state`). A merged member stays merged:
    a late `closed` never undoes it (ADR 0275 §7)."""
    if merged:
        await record_merged(session, row, merged_sha=merged_sha)
    elif row.state != "merged":
        row.state = "closed"
    await session.flush()
    return change_set_state([member.state for member in await change_set(session, row.work_item_id)])


async def members_with_change(session: AsyncSession, work_item_id: str) -> list[str]:
    """The repositories of the work item's scope that carry a change: a pull request (a row of its change
    set) or a branch a stage pushed (`documents.repositories`). Narrowing a fixed scope may not drop one of
    them (ADR 0275 §2: 409). In the order the pull requests opened, then the pushed branches'."""
    names = [row.repository for row in await change_set(session, work_item_id)]
    item = await session.get(WorkItem, work_item_id)
    pushed = pushed_branches(item.documents if item is not None else None)
    return list(dict.fromkeys([*names, *pushed]))


__all__ = [
    "REPOSITORIES_DOCUMENT",
    "change_set",
    "change_set_state",
    "change_sets",
    "member_of_event",
    "members_with_change",
    "pushed_branches",
    "record_ended",
    "record_merged",
    "record_opened",
    "repository_path",
]
