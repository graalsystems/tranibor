# SPDX-License-Identifier: Apache-2.0
"""Work items the platform opens by itself, on a cron (S38-11).

A project declares `schedules:`; each pass of its reconciliation loop calls `fire_schedules`, which
opens the work item of the current window if it does not exist yet. The window is the last minute the
cron matched, looked for over the past `CATCH_UP`: a loop that was late by a few passes still opens
the window it missed, a loop down for longer skips it rather than open it late.

The key of the work item is the window (`RESEARCH-weekly-20261019T0600Z`), so two firings of the same
window — a retried activity, two passes inside the same hour — find the same key and open one work
item; the `(project_id, tracker_key)` constraint holds even if two ran at once. The work item is
created without starting its interpreter: `reconcile_tracker`, on the same pass, starts it under its
deterministic identifier, the one path every internal work item takes.

Each firing that opens a work item, and each one the workflow refuses, leaves a `received_events`
row (`schedule:<name>`, S56-01): the project's page answers "did the cron fire?" as it does for a
webhook. A window already served writes nothing more. A window skipped because it was found too late
leaves one too, `missed`, for a schedule that has fired before: nothing says when a schedule that
never fired was declared.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from temporalio import activity
from tranibor_api.db.models import ReceivedEvent, WorkItem
from tranibor_api.errors import ApiError
from tranibor_api.logging import get_logger

from .base import db, project_bundle, project_key

logger = get_logger("choregos.schedules")

#: How far back a window is still opened. Beyond, the loop was down: the window is skipped, not run late.
CATCH_UP = timedelta(minutes=60)
#: How far back a skipped window is still looked for, to say it was missed: a monthly cron's.
MISSED_LOOKBACK = timedelta(days=35)


def window_start(cron: str, now: datetime) -> datetime | None:
    """The last minute, within `CATCH_UP` of `now`, at which `cron` matched."""
    minute = now.astimezone(UTC).replace(second=0, microsecond=0)
    for back in range(int(CATCH_UP.total_seconds() // 60) + 1):
        candidate = minute - timedelta(minutes=back)
        if cron_due(cron, candidate):
            return candidate
    return None


def last_missed(cron: str, served: datetime, now: datetime) -> datetime | None:
    """The latest minute `cron` matched after `served` that is too old to be opened any more."""
    newest = now.astimezone(UTC).replace(second=0, microsecond=0) - CATCH_UP - timedelta(minutes=1)
    oldest = max(served, newest - MISSED_LOOKBACK)
    day = " ".join(["*", "*", *cron.split()[2:]])
    candidate = newest
    while candidate > oldest:
        if not cron_due(day, candidate):
            # Not a day of this cron: on to the previous day's last minute.
            candidate = candidate.replace(hour=0, minute=0) - timedelta(minutes=1)
            continue
        if cron_due(cron, candidate):
            return candidate
        candidate -= timedelta(minutes=1)
    return None


def window_of(key: str) -> datetime | None:
    """The window a `schedule_key` was made of, or None for another key."""
    try:
        return datetime.strptime(key.rsplit("-", 1)[-1], "%Y%m%dT%H%MZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def schedule_key(prefix: str, name: str, start: datetime) -> str:
    """The key of a window's work item. Its last segment is not a number: the platform's own
    numbering (`<PREFIX>-<n>`) never counts it."""
    return f"{prefix}-{name}-{start:%Y%m%dT%H%M}Z"


def window_fields(fields: dict[str, Any], start: datetime) -> dict[str, Any]:
    """The schedule's fields, `{window}` in a text value replaced by the window's date: a weekly
    campaign moves its `end` with the week instead of repeating the same test."""
    day = start.date().isoformat()
    return {k: v.replace("{window}", day) if isinstance(v, str) else v for k, v in fields.items()}


def cron_due(schedule: str, now: datetime) -> bool:
    """5-field cron, minute resolution: enough for a schedule's cadence (a draining release train, the
    `software-delivery` plugin's, reads it too). Unlike `tranibor_core.cron`, a day matches when BOTH its day
    of month and its day of week do."""
    try:
        minute, hour, dom, month, dow = schedule.split()
    except ValueError:
        return False

    def matches(field: str, value: int, *, names: dict[str, int] | None = None) -> bool:
        if field == "*":
            return True
        for part in field.split(","):
            if part.startswith("*/"):
                if value % int(part[2:]) == 0:
                    return True
            elif "-" in part:
                start, end = part.split("-", 1)
                lo = names[start.lower()[:3]] if names and not start.isdigit() else int(start)
                hi = names[end.lower()[:3]] if names and not end.isdigit() else int(end)
                if lo <= value <= hi:
                    return True
            else:
                target = names[part.lower()[:3]] if names and not part.isdigit() else int(part)
                if value == target:
                    return True
        return False

    dow_value = (now.weekday() + 1) % 7  # cron : 0 = dimanche
    return (
        matches(minute, now.minute)
        and matches(hour, now.hour)
        and matches(dom, now.day)
        and matches(month, now.month)
        and matches(
            dow, dow_value, names={"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
        )
    )


@activity.defn(name="fire_schedules")
async def fire_schedules(payload: dict[str, Any]) -> dict[str, Any]:
    """Open the work item of each schedule whose window is open and not yet served."""
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.schemas.tickets import WorkItemCreate

    # One statement for both: the orchestrator's imports of the API are capped (ADR 0099).
    from tranibor_api.services import initiator, received_events
    from tranibor_api.services.tickets import create_work_item, internal_work_item_key, tracker_is_internal

    now = datetime.fromisoformat(payload["now"]) if payload.get("now") else datetime.now(UTC)
    opened: list[str] = []
    served: list[str] = []
    refused: dict[str, str] = {}
    async with db() as session:
        bundle = await project_bundle(session, await project_key(session, payload))
        if not bundle.config.schedules:
            return {"opened": opened, "served": served, "refused": refused}
        if not await tracker_is_internal(session, bundle.project):
            logger.warning("schedules ignored: the project's tracker is external", project=bundle.slug)
            return {"opened": opened, "served": served, "skipped": "external tracker"}
        prefix = await internal_work_item_key(session, bundle.project, numerotee=False)
        for schedule in bundle.config.schedules:
            # Before this pass's own row, which would hide what came between the two.
            await _say_what_was_missed(session, received_events, bundle.project, schedule, prefix, now)
            start = window_start(schedule.cron, now)
            if start is None:
                continue
            key = schedule_key(prefix, schedule.name, start)
            exists = (
                await session.execute(
                    select(WorkItem.id).where(
                        WorkItem.project_id == bundle.project.id, WorkItem.tracker_key == key
                    )
                )
            ).scalar_one_or_none()
            if exists is not None:
                served.append(key)
                continue
            try:
                item = await create_work_item(
                    session,
                    SYSTEM,
                    bundle.project,
                    WorkItemCreate(
                        title=f"{schedule.title} — {start:%Y-%m-%d %H:%M} UTC",
                        fields=window_fields(schedule.fields, start),
                        workflow=schedule.workflow,
                        labels=[f"schedule:{schedule.name}"],
                        start=False,
                    ),
                    canal="schedule",
                    key=key,
                    initiated_by=initiator.initiator("schedule", schedule.name),
                )
                # Not held: the catch-up of this same pass is what starts it.
                item.start_held = False
            except ApiError as erreur:
                # Fields the workflow refuses, a workflow that does not exist: the schedule is wrong,
                # every retry would be refused the same way, and the other schedules must still fire.
                # Refused before anything is written, so the session stays clean.
                logger.error(
                    "schedule refused", project=bundle.slug, schedule=schedule.name, error=erreur.detail
                )
                refused[schedule.name] = erreur.detail
                if not await _refusal_recorded(session, bundle.project.id, schedule.name, key):
                    _audit(
                        received_events,
                        session,
                        bundle.project,
                        schedule.name,
                        key,
                        "refused",
                        f"refused: {erreur.detail}",
                    )
                continue
            _audit(
                received_events, session, bundle.project, schedule.name, key, "created_work_item", None, item
            )
            opened.append(key)
            logger.info("schedule fired", project=bundle.slug, schedule=schedule.name, key=key)
    return {"opened": opened, "served": served, "refused": refused}


async def _say_what_was_missed(
    session: Any, received_events: Any, project: Any, schedule: Any, prefix: str, now: datetime
) -> None:
    """One `missed` row for the latest window skipped since this schedule's last row. The row is then the
    last one, so the next pass finds nothing."""
    latest = (
        await session.execute(
            select(ReceivedEvent.delivery_id)
            .where(
                ReceivedEvent.project_id == project.id, ReceivedEvent.source == f"schedule:{schedule.name}"
            )
            .order_by(ReceivedEvent.delivery_id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    served = window_of(latest) if latest else None
    missed = last_missed(schedule.cron, served, now) if served else None
    if missed is None:
        return
    logger.warning("schedule missed", project=project.slug, schedule=schedule.name, window=missed.isoformat())
    _audit(
        received_events,
        session,
        project,
        schedule.name,
        schedule_key(prefix, schedule.name, missed),
        "missed",
        f"missed: due {missed:%Y-%m-%d %H:%M} UTC and not run, nor any earlier one since the last",
    )


async def _refusal_recorded(session: Any, project_id: str, name: str, key: str) -> bool:
    """A refused window is retried by every pass of its catch-up hour: its row is written once."""
    return (
        await session.execute(
            select(ReceivedEvent.id).where(
                ReceivedEvent.project_id == project_id,
                ReceivedEvent.source == f"schedule:{name}",
                ReceivedEvent.delivery_id == key,
            )
        )
    ).first() is not None


def _audit(
    received_events: Any,
    session: Any,
    project: Any,
    name: str,
    key: str,
    outcome: str,
    detail: str | None,
    item: Any = None,
) -> None:
    """The firing's `received_events` row, in the pass's session (S56-01). `detail` is the platform's own
    sentence (the workflow, the field paths, the window), never a field's value."""
    received_events.record_firing(
        session,
        org_id=project.org_id,
        project_id=project.id,
        source=f"schedule:{name}",
        event_type="schedule.fired",
        delivery_id=key,
        outcome=outcome,
        summary=f"schedule.fired · {name}" + (f" · {detail}" if detail else ""),
        item_id=item.id if item is not None else None,
        item_key=key,
    )
