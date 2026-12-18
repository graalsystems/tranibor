# SPDX-License-Identifier: Apache-2.0
"""A widening of a work item's scope, granted automatically or by a person (#3262).

An agent asks for paths outside its scope (`request_scope_change`): the policy grants them under
`scope.auto_grant_max_files`, or a person approves the `scope_change` request it files. Either way the
paths join the work item's `allowed_paths`, which the next run of a stage writes under
(`write_paths_for`), and the open run's own scope, which its runner reads again from its `StageInput`
before the end-of-run scope check (`check_scope`). An approval used to change nothing: the replayed
stage ran with the old scope, asked for the same path, and the work item looped.

A path the policy forbids (`scope.deny_paths`) is never added, whatever a request's payload says.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import PolicyEngine, matches_any
from tranibor_core.run_closure import run_is_closed
from tranibor_core.workspace import is_read_only_scope

from ..db.models import HumanRequest, Project, Run, WorkItem
from .definitions import effective_policy

#: The kind of the human request a scope widening files.
SCOPE_CHANGE_KIND = "scope_change"


def widened(current: list[str], paths: list[str]) -> list[str]:
    """`current`, then each of `paths` it does not cover yet, in order and once."""
    scope = list(current)
    for path in paths:
        if path and not matches_any(path, scope):
            scope.append(path)
    return scope


def widen_run(run: Run, paths: list[str]) -> list[str]:
    """Widen an open run's scope: its row, and the `StageInput` its runner reads again before the
    scope check (`GET /internal/runs/{id}/input`). A grant made during the run is thereby writable for
    the rest of it, instead of being reverted at its end."""
    scope = widened(list(run.allowed_paths or []), paths)
    run.allowed_paths = scope
    if run.stage_input:
        # A new mapping, not a change in place: the JSON column sees an assignment.
        run.stage_input = {**run.stage_input, "allowed_paths": list(scope)}
    return scope


async def grant_approved_scope_change(
    session: AsyncSession, project: Project, item: WorkItem, request_row: HumanRequest
) -> list[str]:
    """A person approved a `scope_change` request: its paths join the work item's scope (and the asking
    run's, while it is open). Returns the paths granted; a forbidden path is dropped, never granted.

    A work item without allowed paths has no scope to widen: its runs write everywhere (`**`) already,
    and writing the paths there would narrow it to them."""
    payload: dict[str, Any] = dict(request_row.payload or {})
    asked = [str(path) for path in payload.get("paths") or [] if str(path).strip()]
    engine = PolicyEngine(await effective_policy(session, project.id))
    granted = [path for path in asked if not engine.path_denied(path)]
    if not granted:
        return []
    if item.allowed_paths:
        item.allowed_paths = widened(list(item.allowed_paths), granted)
    run_id = payload.get("run_id")
    run = await session.get(Run, str(run_id)) if run_id else None
    if (
        run is not None
        and run.work_item_id == item.id
        and not run_is_closed(run)
        and not is_read_only_scope(run.allowed_paths)
    ):
        widen_run(run, granted)
    return granted


async def open_scope_change(
    session: AsyncSession, work_item_id: str, transition_id: str | None
) -> HumanRequest | None:
    """The undecided `scope_change` request of this step of the work item, the oldest when there are
    several (rows filed before the merge below existed): the one a person was told of first."""
    query = (
        select(HumanRequest)
        .where(
            HumanRequest.work_item_id == work_item_id,
            HumanRequest.transition_id == transition_id,
            HumanRequest.kind == SCOPE_CHANGE_KIND,
            HumanRequest.decided_at.is_(None),
        )
        .order_by(HumanRequest.requested_at.asc(), HumanRequest.id.asc())
    )
    return (await session.execute(query)).scalars().first()


def merge_scope_change(row: HumanRequest, paths: list[str], justification: str, run_id: str) -> list[str]:
    """A second ask of the same step joins the request a person has not answered yet, instead of a second
    row (#3262): its paths are added once, the latest run is the one an approval widens, and both
    justifications are kept. Returns the request's paths."""
    payload: dict[str, Any] = dict(row.payload or {})
    merged = list(payload.get("paths") or [])
    merged += [path for path in paths if path not in merged]
    earlier = str(payload.get("justification") or "")
    said = earlier if not justification or justification in earlier else f"{earlier}\n{justification}".strip()
    # A new mapping, not a change in place: the JSON column sees an assignment.
    row.payload = {**payload, "paths": merged, "justification": said, "run_id": run_id}
    return merged


__all__ = [
    "SCOPE_CHANGE_KIND",
    "grant_approved_scope_change",
    "merge_scope_change",
    "open_scope_change",
    "widen_run",
    "widened",
]
