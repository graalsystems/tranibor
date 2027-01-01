# SPDX-License-Identifier: Apache-2.0
"""The windows of a schedule in a project whose tracker is external (ADR 0113, amendment of 2026-12-27), and
the time zone an installation writes in its schedules (`with_time_zone`, S112-28).

The issue is created in the tracker and its key is the work item's, so the key cannot say which window it
serves, as it does with the internal tracker. The window's `received_events` row does. Its id is derived from
the window and it is committed BEFORE the issue is asked for: only the pass that wrote it files the issue. A
creation nobody can confirm (the tracker timed out, the worker died) is never made again: the row says so, and
a person looks in the tracker. One the tracker clearly refused is tried again by the next pass.

Each function works in the session it is given; the orchestrator commits between the claim and the filing
(`activities/schedules.py`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.errors import ConfigurationError
from tranibor_contracts import ScheduleConfig
from tranibor_core.secrets import SecretNotFound

from ..db.models import Project, ReceivedEvent, WorkItem
from ..errors import ApiError
from ..rbac import SYSTEM
from ..schemas.tickets import WorkItemCreate
from .initiator import initiator
from .received_events import record_firing
from .tickets import create_work_item, interpreter_payload

#: The `received_events` type of a firing, and of one whose issue was asked for and never confirmed.
FIRED = "schedule.fired"
FILING = "schedule.filing"
UNCONFIRMED = "not confirmed: look in the tracker, this window is not opened again"


def with_time_zone(schedules: Sequence[ScheduleConfig], zone: str) -> list[ScheduleConfig]:
    """The schedules of a project being created for someone in `zone`: each one that names no time zone takes
    it, the others keep theirs (S112-28). A template cannot say it: nothing is substituted in `schedules:`.
    An unknown zone is refused (pydantic's `ValidationError`)."""
    return [
        schedule
        if schedule.time_zone is not None
        else ScheduleConfig.model_validate({**schedule.model_dump(), "time_zone": zone})
        for schedule in schedules
    ]


def claim_id(project_id: str, key: str) -> str:
    """The id of a window's row: the same for every attempt, so two of them cannot both write it."""
    return str(uuid5(NAMESPACE_URL, f"schedule:{project_id}:{key}"))


def nothing_was_filed(error: Exception) -> bool:
    """Whether the refusal proves that no issue exists: ours (a 4xx, before anything is asked), a connector
    that could not be built, or a 4xx answer of the tracker. A timeout or a 5xx proves nothing."""
    if not isinstance(error, ApiError):
        return False
    if error.status_code < 500 or isinstance(error.__cause__, ConfigurationError | SecretNotFound):
        return True
    answered = getattr(error.__cause__, "status_code", None)
    return isinstance(answered, int) and 400 <= answered < 500 and answered != 408


async def still_open(session: AsyncSession, project: Project, schedule: ScheduleConfig) -> str | None:
    """With `skip_while_open`: which of this schedule's earlier work items is still open, as the ledger
    says it, or None."""
    if not schedule.skip_while_open:
        return None
    key = (
        await session.execute(
            select(WorkItem.tracker_key)
            .where(
                WorkItem.project_id == project.id,
                WorkItem.initiated_by == initiator("schedule", schedule.name),
                WorkItem.closed_at.is_(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return f"{key} is still open" if key else None


async def claim(session: AsyncSession, project: Project, schedule: ScheduleConfig, key: str) -> bool:
    """Whether the caller is the one that files the window's issue, once this session has committed. A row
    that exists already is another pass's, except a clear refusal, which is taken over."""
    row = await session.get(ReceivedEvent, claim_id(project.id, key), with_for_update=True)
    if row is not None:
        if (row.event_type, row.outcome) != (FIRED, "refused"):
            return False
        row.event_type, row.summary = FILING, _summary(FILING, schedule, UNCONFIRMED)
        return True
    earlier = await still_open(session, project, schedule)
    kind, outcome = (FIRED, "already_open") if earlier else (FILING, "refused")
    record_firing(
        session,
        org_id=project.org_id,
        project_id=project.id,
        source=f"schedule:{schedule.name}",
        event_type=kind,
        delivery_id=key,
        outcome=outcome,
        summary=_summary(kind, schedule, earlier or UNCONFIRMED),
        item_key=key,
        row_id=claim_id(project.id, key),
    )
    return earlier is None


async def file(
    session: AsyncSession, project: Project, schedule: ScheduleConfig, key: str, request: dict[str, Any]
) -> tuple[WorkItem, dict[str, Any]]:
    """Files the claimed window's issue and its work item, and settles the claim in the same transaction.
    Returns the work item and what its interpreter is started with, which the caller does after its commit;
    `temporal_wf_id` is written here, so a start lost in between is made again by the relay (ADR 0085)."""
    from ..temporal import new_interpreter_id

    item = await create_work_item(
        session,
        SYSTEM,
        project,
        WorkItemCreate(**request),
        canal="schedule",
        initiated_by=initiator("schedule", schedule.name),
    )
    item.start_held = False
    item.temporal_wf_id = await new_interpreter_id(session, project, item.tracker_key)
    row = await session.get(ReceivedEvent, claim_id(project.id, key))
    if row is None:
        raise RuntimeError("a window's issue is filed only once its claim is committed")
    row.event_type, row.outcome, row.summary = FIRED, "created_work_item", _summary(FIRED, schedule)
    row.work_item_id, row.work_item_key = item.id, item.tracker_key
    return item, interpreter_payload(project, item)


async def refused(
    session: AsyncSession, project: Project, schedule: ScheduleConfig, key: str, error: Exception
) -> str:
    """Says on the window's row why no work item was opened, in the platform's own words, and lets the next
    pass try again only when nothing can have been filed."""
    detail = error.detail if isinstance(error, ApiError) else type(error).__name__
    kind, why = (FIRED, "refused") if nothing_was_filed(error) else (FILING, UNCONFIRMED)
    row = await session.get(ReceivedEvent, claim_id(project.id, key))
    if row is not None:
        row.event_type, row.summary = kind, _summary(kind, schedule, f"{why}: {detail}")
    return detail


def _summary(kind: str, schedule: ScheduleConfig, detail: str | None = None) -> str:
    return (f"{kind} · {schedule.name}" + (f" · {detail}" if detail else ""))[:300]
