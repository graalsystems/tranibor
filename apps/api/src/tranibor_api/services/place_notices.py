# SPDX-License-Identifier: Apache-2.0
"""A project is told of what happens in it, by a link (ADR 0294 §8): the outbox of its destinations.

`personal_notices` tells one person; this module tells a place several people read. It keeps the same
promises (ADR 0246):

- **`tell_project`** writes one row per destination in the act's own transaction, inside a savepoint: its
  failure is logged (`place_notice.queue_failed`) and the act commits. Nothing is sent from the act, and an
  activity replayed writes nothing twice.
- **A notice is references, one title and a link.** Its title is the caller's closed words and references.
  Its `line` carries the one free text, a work item's or a finding's title, which is `WITHHELD` when the
  work item is marked (ADR 0114 §6), read again at delivery. No caller has a parameter for an evidence, a
  question or a log.
- **`deliver_due`** is the API loop's: it sends each row due, and retries a failure with a growing delay,
  five attempts, then closes it `undelivered`: recorded, never silent.

The rules of `notice_routes` choose the destinations when the event happens; the connector and the target of
each are read at delivery, so a channel corrected while a notice waits is the one used. An event no rule
matches, or that has nowhere to go, is one row `unrouted`. The organisation's own events (`tell_organisation`)
follow its own destinations, and never a project's.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Final, Literal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import build
from tranibor_adapters.errors import NotReachableError
from tranibor_core import Message, utcnow
from tranibor_core.domain import NoticeReference
from tranibor_core.restricted import WITHHELD, is_marked

from ..db.models import HumanRequest, Organization, PlaceNotice, Project, WorkItem
from ..db.models.notices import MOOT, QUEUED, SENT, UNDELIVERED, UNROUTED
from ..db.session import in_platform_scope, release_connection, session_scope
from ..logging import get_logger
from . import notice_routes
from .notice_routes import Route

log = get_logger("tranibor.place_notices")

MAX_ATTEMPTS: Final = 5
BACKOFF_S: Final = 60
BATCH: Final = 200
LEASE_S: Final = 300
Severity = Literal["info", "warning", "error", "success"]

#: What sends: `(kind, type, configuration, address, message)`.
Sender = Callable[[str, str, dict[str, Any], str, Message], Awaitable[None]]
_SENDERS: list[Sender] = []


def set_sender(sender: Sender | None) -> None:
    """For tests: a sender in place of the adapters'."""
    _SENDERS.clear()
    if sender is not None:
        _SENDERS.append(sender)


async def _send(
    kind: str, type_name: str, configuration: dict[str, Any], address: str, message: Message
) -> None:
    await build(kind, type_name, configuration).send(address, message)


# ───────────────────────────────── queueing ─────────────────────────────────────


async def tell_project(  # noqa: PLR0913 - a notice, field by field, keyword-only
    session: AsyncSession,
    project: Project,
    event: str,
    reference: str,
    *,
    title: str,
    line: str = "",
    url: str = "",
    severity: Severity = "info",
    level: str | None = None,
    item: WorkItem | None = None,
    request_id: str | None = None,
) -> bool:
    """Queue one notice per destination the project's rules choose; whether there is one. `line` is withheld
    when `item` is marked. `level` is a finding's severity, which a rule may narrow. `request_id` is the
    decision it asks for: decided before the delivery, the notice is `moot`. It never raises: a failure is
    logged and the caller's act goes on."""
    if project.app_person_id is not None:
        return False  # a person's own app tells no channel, address or webhook (ADR 0401)
    try:
        refs = {"work_item_id": item.id if item is not None else None, "request_id": request_id}
        payload = {
            "title": title,
            "line": WITHHELD if item is not None and is_marked(item) else line,
            "url": url,
            "severity": severity,
            "level": level,
            "refs": {name: value for name, value in refs.items() if value},
        }
        async with session.begin_nested(), in_platform_scope(session):
            routing = notice_routes.routing_of_project(project)
            if routing.destinations:
                chosen = notice_routes.destinations_for(routing, event, level)
            else:
                chosen = (
                    [notice_routes.DEFAULT] if await notice_routes.has_own_route(session, project) else []
                )
            return await _queue(session, project.org_id, project.id, event, reference, payload, chosen)
    except IntegrityError:
        return True  # another worker queued it first
    except Exception as error:  # a notice never fails the act
        log.warning("place_notice.queue_failed", notice=event, error=f"{type(error).__name__}: {error}"[:200])
        return False


async def tell_organisation(
    session: AsyncSession,
    organisation: Organization,
    event: str,
    reference: str,
    *,
    title: str,
    line: str = "",
    url: str = "",
    severity: Severity = "info",
) -> bool:
    """`tell_project` for an event that is the organisation's: its own destinations, none of a project."""
    try:
        payload = {"title": title, "line": line, "url": url, "severity": severity, "refs": {}}
        async with session.begin_nested(), in_platform_scope(session):
            chosen = notice_routes.destinations_for(
                notice_routes.routing_of_organisation(organisation), event, None
            )
            return await _queue(session, organisation.id, None, event, reference, payload, chosen)
    except IntegrityError:
        return True
    except Exception as error:
        log.warning("place_notice.queue_failed", notice=event, error=f"{type(error).__name__}: {error}"[:200])
        return False


async def _queue(
    session: AsyncSession,
    org_id: str,
    project_id: str | None,
    event: str,
    reference: str,
    payload: dict[str, Any],
    chosen: list[str],
) -> bool:
    """One row per destination, or the one that says there was none. An event already queued has the answer
    it had: the rules that changed since do not announce it again."""
    standing = (
        await session.execute(
            select(PlaceNotice.status).where(
                PlaceNotice.org_id == org_id,
                PlaceNotice.project_id == project_id
                if project_id is not None
                else PlaceNotice.project_id.is_(None),
                PlaceNotice.event == event,
                PlaceNotice.reference == reference,
            )
        )
    ).scalars()
    if states := list(standing):
        return any(state != UNROUTED for state in states)
    now = utcnow()
    for destination in chosen or [""]:
        notice = PlaceNotice(
            org_id=org_id,
            project_id=project_id,
            event=event,
            reference=reference,
            destination=destination,
            payload=payload,
            next_attempt_at=now,
        )
        if not chosen:
            _close(notice, UNROUTED, now)
        session.add(notice)
    await session.flush()
    return bool(chosen)


# ───────────────────────────────── delivery ─────────────────────────────────────


def _outcome(notice: PlaceNotice, outcome: str, now: datetime, error: str | None = None) -> None:
    entry: dict[str, Any] = {"outcome": outcome, "at": now.isoformat()}
    if error:
        entry["error"] = error
    notice.outcomes = [*(notice.outcomes or []), entry]


def _close(notice: PlaceNotice, status: str, now: datetime) -> None:
    notice.status = status
    notice.closed_at = now


async def _words(session: AsyncSession, notice: PlaceNotice) -> Message | None:
    """What leaves now: nothing when the decision it asks for is taken, no title when its work item has been
    marked since."""
    payload = notice.payload
    refs = payload.get("refs") or {}
    if refs.get("request_id"):
        request = await session.get(HumanRequest, refs["request_id"])
        if request is None or request.decided_at is not None:
            return None
    if refs.get("work_item_id"):
        item = await session.get(WorkItem, refs["work_item_id"])
        if (item is None or is_marked(item)) and payload.get("line") != WITHHELD:
            notice.payload = payload = {**payload, "line": WITHHELD}
    return Message(
        title=str(payload["title"]),
        body=str(payload.get("line") or ""),
        url=str(payload["url"]) if payload.get("url") else None,
        severity=payload.get("severity") or "info",
    )


async def send(session: AsyncSession, organisation: Organization, route: Route, message: Message) -> None:
    """Send through a destination, under the organisation's egress list. Raises what the tool answers."""
    from ..secret_store import resolved_configuration
    from .egress import egress_scope

    configuration = await resolved_configuration(
        session,
        organisation.id,
        route.kind,
        route.type,
        route.config,
        route.secret_refs,
        route.secret_ref,
    )
    sender = _SENDERS[0] if _SENDERS else _send
    async with egress_scope(session, organisation, "api", "project.notice"):
        await sender(route.kind, route.type, configuration, route.address, message)


async def _deliver(session: AsyncSession, notice: PlaceNotice, now: datetime) -> str:
    """Send one notice: the state it closes in. Any error it raises is a failed attempt."""
    message = await _words(session, notice)
    if message is None:
        return MOOT
    organisation = await session.get(Organization, notice.org_id)
    project = await session.get(Project, notice.project_id) if notice.project_id else None
    route = (
        await notice_routes.route_of(session, organisation, project, notice.destination)
        if organisation is not None
        else None
    )
    if organisation is None or route is None:
        _outcome(notice, "withdrawn", now)
        return UNDELIVERED
    message.notice = NoticeReference(
        id=notice.id,
        event=notice.event,
        organisation=organisation.slug,
        project=project.slug if project is not None else None,
        finding_severity=level if (level := notice.payload.get("level")) in notice_routes.LEVELS else None,
        refs=notice.payload.get("refs") or {},
        created_at=notice.created_at,
    )
    try:
        await send(session, organisation, route, message)
    except NotReachableError:
        _outcome(notice, "not_reachable", now)
        return UNDELIVERED
    _outcome(notice, SENT, now)
    return SENT


async def deliver_due(session: AsyncSession, *, now: datetime | None = None) -> dict[str, int]:
    """One pass of the API's loop, at the platform scope: what each row became, counted.

    The rows due are claimed, leased and committed, so a second replica finds them taken; the lease is
    renewed before each one. Each is sent in a savepoint and committed at once, so one bad row neither
    blocks nor replays the others. Delivery is at least once, as `personal_notices.deliver_due` says."""
    now = now or utcnow()
    counts = {SENT: 0, MOOT: 0, UNDELIVERED: 0, "waiting": 0}
    due = (
        (
            await session.execute(
                select(PlaceNotice)
                .where(PlaceNotice.status == QUEUED, PlaceNotice.next_attempt_at <= now)
                .order_by(PlaceNotice.next_attempt_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    for notice in due:
        notice.next_attempt_at = now + timedelta(seconds=LEASE_S)
    await release_connection(session)
    for notice in due:
        notice.next_attempt_at = max(now, utcnow()) + timedelta(seconds=LEASE_S)
        await release_connection(session)
        try:
            async with session.begin_nested():
                became = await _deliver(session, notice, now)
                _close(notice, became, now)
        except Exception as error:
            reason = type(error).__name__
            await session.refresh(notice)
            log.warning("place_notice.failed", notice=notice.event, error=f"{reason}: {error}"[:200])
            became = _failed(notice, reason, now)
        counts[became] += 1
        await release_connection(session)
    return counts


def _failed(notice: PlaceNotice, reason: str, now: datetime) -> str:
    _outcome(notice, "failed", now, reason)
    notice.attempts += 1
    if notice.attempts >= MAX_ATTEMPTS:
        _close(notice, UNDELIVERED, now)
        return UNDELIVERED
    notice.next_attempt_at = now + timedelta(seconds=BACKOFF_S * 2 ** (notice.attempts - 1))
    return "waiting"


async def forget_old(session: AsyncSession, *, now: datetime | None = None, days: int = 30) -> int:
    """Delete the rows closed more than `days` days ago, as the personal ones."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    old = (await session.execute(select(PlaceNotice).where(PlaceNotice.closed_at < cutoff))).scalars().all()
    for notice in old:
        await session.delete(notice)
    await session.flush()
    return len(old)


async def run_pass(*, now: datetime | None = None) -> None:
    """What the API's loop runs each minute, each step in a scope of its own."""
    for step in (deliver_due, forget_old):
        try:
            async with session_scope(orgs="*") as session:
                await step(session, now=now)
        except Exception as error:
            log.warning(
                "place_notice.pass_failed", step=step.__name__, error=f"{type(error).__name__}: {error}"[:200]
            )
