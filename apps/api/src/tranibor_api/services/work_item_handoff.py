# SPDX-License-Identifier: Apache-2.0
"""What a person needs to take a work item over in a code session (ADR 0344 §8, S104-03).

A read, nothing opened: the item's state and fields, its lead repository and work branch, its specification,
the recap of its last ended run, the guarantees that refused that run, the tail of the last CI log, a
pending question, who holds it and the last run. Everything text goes through the platform's redaction, and
what the injection patterns flag in the recap is withheld, as it is for an agent (`tranibor_core.recap`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore
from tranibor_core import PolicyEngine
from tranibor_core.gate_verdicts import refusals
from tranibor_core.recap import MAX_CHARS, build_recap
from tranibor_core.redaction import redact
from tranibor_core.run_journal import GATE_OUTCOME

from ..db.models import ChangeRequest, CodeSession, Project, Run, RunEvent, User, WorkItem
from ..errors import ApiError
from ..schemas.work_item_handoff import (
    HandoffCheckLog,
    HandoffHeldBy,
    HandoffLastRun,
    HandoffPendingQuestion,
    HandoffRecap,
    HandoffRefusedGate,
    HandoffWorkspace,
    WorkItemHandoff,
)
from .artifacts import content_or_conflict, revision
from .change_requests import change_set
from .definitions import effective_policy
from .tickets import work_item_dto
from .work_item_repository import config_of, repository_view

#: The lines of the CI log a person is given: the end of it is what failed.
CI_LOG_LINES = 200
#: The journal lines of the run the recap reads: a long run's end is what counts (the runner reads the last
#: four megabytes of its transcript for the same reason).
JOURNAL_LINES = 5_000
SPECIFICATION = "spec_markdown"
_RECAP_EVENT = "session/update"


async def handoff_of(
    session: AsyncSession, store: ObjectStore, item: WorkItem, project: Project
) -> WorkItemHandoff:
    """The handoff of `item`, as `getWorkItemHandoff` serves it."""
    dto = await work_item_dto(session, item, project)
    run = await _last_ended_run(session, item)
    pending = dto.pending_request
    return WorkItemHandoff(
        work_item_id=item.id,
        key=dto.tracker_key or None,
        title=dto.title,
        state=dto.state,
        state_display=dto.state_display or dto.state,
        paused=bool(dto.paused),
        fields=dto.fields,
        workspace=await _repository(session, project, item, run),
        specification=await _specification(session, store, item),
        recap=await _recap(session, project, run) if run is not None else None,
        refused_gates=await _refused_gates(session, run) if run is not None else [],
        check_log=_ci_log(item),
        pending_question=(
            HandoffPendingQuestion(
                request_id=pending.id, kind=pending.kind, text=redact(_question_text(pending.payload))
            )
            if pending is not None
            else None
        ),
        held_by=await _held_by(session, item),
        last_run=(
            HandoffLastRun(id=run.id, stage=run.stage_role, status=run.status, ended_at=run.ended_at)
            if run is not None
            else None
        ),
    )


async def _held_by(session: AsyncSession, item: WorkItem) -> HandoffHeldBy | None:
    """The open code session that holds the item, `None` when none does (a session nobody beats for is
    not a hold: its expiry is past)."""
    row = (
        await session.execute(
            select(CodeSession)
            .where(
                CodeSession.work_item_id == item.id,
                CodeSession.status == "open",
                CodeSession.expires_at > datetime.now(UTC),
            )
            .order_by(CodeSession.opened_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    user = await session.get(User, row.user_id)
    return HandoffHeldBy(
        code_session_id=row.id,
        user_display=(user.display_name or user.email) if user is not None else None,
        since=row.opened_at,
    )


async def _last_ended_run(session: AsyncSession, item: WorkItem) -> Run | None:
    return (
        await session.execute(
            select(Run)
            .where(Run.work_item_id == item.id, Run.ended_at.is_not(None))
            .order_by(Run.ended_at.desc(), Run.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _repository(
    session: AsyncSession, project: Project, item: WorkItem, run: Run | None
) -> HandoffWorkspace | None:
    """The lead repository: its URL and base branch from the project (or the last run's stage input), its
    work branch from the change request when the item has one, else from the last run's stage input."""
    config = config_of(project)
    name = (await repository_view(session, project, item)).workspace
    if config is None or name is None:
        return None
    configured = config.delivery_section.repository_named(name)
    recorded = _recorded_repo(run)
    url = (configured.url if configured is not None else None) or (recorded or {}).get("url")
    if not url:
        return None
    base = (configured.default_branch if configured is not None else None) or (recorded or {}).get(
        "base_branch"
    )
    requests = await change_set(session, item.id)
    request = next((r for r in requests if r.repository == name), None)
    work_branch, head = _work_branch(request, recorded)
    return HandoffWorkspace(
        url=redact(str(url)),
        name=name,
        base_ref=str(base or "main"),
        work_ref=work_branch,
        head=head,
    )


def _recorded_repo(run: Run | None) -> dict[str, Any] | None:
    delivery = (run.stage_input or {}).get("delivery") if run is not None else None
    repo = delivery.get("repo") if isinstance(delivery, dict) else None
    return repo if isinstance(repo, dict) else None


def _work_branch(
    request: ChangeRequest | None, recorded: dict[str, Any] | None
) -> tuple[str | None, str | None]:
    if request is not None:
        return request.branch, request.head
    branch = (recorded or {}).get("work_branch")
    return (str(branch) if branch else None), None


async def _specification(session: AsyncSession, store: ObjectStore, item: WorkItem) -> str | None:
    """The specification artifact's text (the content route's reader), else the document the item kept."""
    try:
        row = await revision(session, item.id, SPECIFICATION)
    except ApiError as error:
        if error.status_code != 404:
            raise
        kept = (item.documents or {}).get(SPECIFICATION)
        return redact(kept) if isinstance(kept, str) and kept.strip() else None
    return redact((await content_or_conflict(store, row)).decode("utf-8", errors="replace"))


async def _recap(session: AsyncSession, project: Project, run: Run) -> HandoffRecap | None:
    """The recap of the run's journal, 8,000 characters at most. The injection patterns withhold the
    excerpts they flag whatever the project's mode; under `block` the whole recap is withheld."""
    rows = (
        await session.execute(
            select(RunEvent.seq, RunEvent.type, RunEvent.payload)
            .where(RunEvent.run_id == run.id, RunEvent.type == _RECAP_EVENT)
            .order_by(RunEvent.seq.desc())
            .limit(JOURNAL_LINES)
        )
    ).all()
    events = [{"seq": seq, "type": kind, "payload": payload} for seq, kind, payload in reversed(rows)]
    recap = build_recap(events, stage=run.stage_role, task=None, max_chars=MAX_CHARS)
    if not recap:
        return None
    blocked = (
        recap.withheld
        and PolicyEngine(await effective_policy(session, project.id)).policy.sandbox.prompt_injection
        == "block"
    )
    return HandoffRecap(
        run_id=run.id,
        stage=run.stage_role,
        text="" if blocked else recap.text,
        truncated=recap.truncated,
        withheld=bool(blocked),
    )


async def _refused_gates(session: AsyncSession, run: Run) -> list[HandoffRefusedGate]:
    rows = await session.execute(
        select(RunEvent.payload)
        .where(RunEvent.run_id == run.id, RunEvent.type == GATE_OUTCOME)
        .order_by(RunEvent.seq)
    )
    return [
        HandoffRefusedGate(
            name=r.name,
            detail=redact(r.detail),
            annotations=[redact(a) for a in r.annotations],
        )
        for r in refusals(rows.scalars())
    ]


def _ci_log(item: WorkItem) -> HandoffCheckLog | None:
    documents = item.documents or {}
    raw = documents.get("ci_logs")
    if not isinstance(raw, str) or not raw.strip():
        return None
    lines = redact(raw).splitlines()
    ref = documents.get("ci_ref")
    return HandoffCheckLog(
        lines=lines[-CI_LOG_LINES:], truncated=len(lines) > CI_LOG_LINES, ref=str(ref) if ref else None
    )


def _question_text(payload: dict[str, Any]) -> str:
    for key in ("question", "summary", "reason"):
        if isinstance(payload.get(key), str) and payload[key].strip():
            return str(payload[key])
    return ""


__all__ = ["CI_LOG_LINES", "handoff_of"]
