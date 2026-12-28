# SPDX-License-Identifier: Apache-2.0
"""What arrives on a work item after it was opened (S112-64, ADR 0394 point 4, ADR 0395 point 3).

One row per delivery, once per `source_id` in the project. Every text and every sender was written by a
stranger: a step reads them fenced as data (`with_messages`), and the injection guard reads them raw.

The running workflow is never told: it keeps every signal it does not know, and one could satisfy a wait.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

import structlog
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType
from tranibor_core import outside
from tranibor_core.domain import aware

from ..db.models import Project, WorkItem
from ..db.models.apps import WorkItemMessage
from .events import persist_event

log = structlog.get_logger()

#: The title of the block a step reads after the work item's own text.
HEADING: Final = "Messages received since the request"
#: The messages a step reads: the last ones.
SHOWN: Final = 20
MAX_TEXT: Final = 4000
#: Past twice as many, a work item keeps its first and its last `KEPT` messages.
KEPT: Final = 100

Via = Literal["message", "call", "mail", "event"]


@dataclass(frozen=True, slots=True)
class Received:
    """One thing that arrived: by what, from whom as the channel says, its text and when."""

    via: Via
    sender: str
    text: str
    at: datetime


async def claim(session: AsyncSession, project: Project, key: str) -> WorkItem | None:
    """The project's work item of `key`, held until the transaction ends.

    On PostgreSQL the key is locked first, so that of two deliveries for a key with no work item yet one
    opens it and the other then finds it; and the row is locked, so that an item that is closing is read
    closed, not joined and left unread."""
    if session.get_bind().dialect.name == "postgresql":
        digest = hashlib.sha256(f"work-item-delivery:{project.id}:{key}".encode()).digest()
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:n)"),
            {"n": int.from_bytes(digest[:8], "big", signed=True)},
        )
    found = await session.execute(
        select(WorkItem)
        .where(WorkItem.project_id == project.id, WorkItem.tracker_key == key)
        .with_for_update(key_share=True, of=WorkItem)
        .execution_options(populate_existing=True)
    )
    return found.scalar_one_or_none()


async def append(
    session: AsyncSession,
    item: WorkItem,
    *,
    via: Via,
    source_id: str,
    sender: str,
    text: str,
    at: datetime,
) -> bool:
    """Keeps one message on the work item; False when the project already has `source_id`."""
    seen = await session.execute(
        select(WorkItemMessage.id).where(
            WorkItemMessage.project_id == item.project_id, WorkItemMessage.source_id == source_id[:255]
        )
    )
    if seen.first() is not None:
        return False
    project = await session.get_one(Project, item.project_id)
    session.add(
        WorkItemMessage(
            org_id=project.org_id,
            project_id=project.id,
            work_item_id=item.id,
            via=via,
            source_id=source_id[:255],
            sender=_storable(sender)[:320],
            text=_storable(text)[:MAX_TEXT],
            at=at,
        )
    )
    await session.flush()
    await _trim(session, item)
    # The event says that the item changed, never what was written.
    await persist_event(
        session,
        EventType.WORKITEM_MESSAGE_RECEIVED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        via=via,
    )
    return True


def _storable(value: str) -> str:
    """PostgreSQL stores no NUL."""
    return value.replace("\x00", "")


async def _trim(session: AsyncSession, item: WorkItem) -> None:
    of_item = WorkItemMessage.work_item_id == item.id
    count = (await session.execute(select(func.count()).select_from(WorkItemMessage).where(of_item))).scalar()
    extra = int(count or 0) - 2 * KEPT
    if extra <= 0:
        return
    middle = await session.execute(
        select(WorkItemMessage.id).where(of_item).order_by(*_OLDEST_FIRST).offset(KEPT).limit(extra)
    )
    await session.execute(delete(WorkItemMessage).where(WorkItemMessage.id.in_(list(middle.scalars()))))
    log.warning("work_item_messages_trimmed", work_item=item.id, removed=extra)


_OLDEST_FIRST: Final = (WorkItemMessage.at, WorkItemMessage.created_at, WorkItemMessage.id)


async def of_item(session: AsyncSession, item: WorkItem) -> list[WorkItemMessage]:
    """The work item's messages, the oldest first."""
    found = await session.execute(
        select(WorkItemMessage).where(WorkItemMessage.work_item_id == item.id).order_by(*_OLDEST_FIRST)
    )
    return list(found.scalars())


async def latest(session: AsyncSession, item: WorkItem) -> list[WorkItemMessage]:
    """The messages a step that starts now reads: the last `SHOWN`, the oldest first."""
    return (await of_item(session, item))[-SHOWN:]


async def last_id(session: AsyncSession, item: WorkItem) -> str | None:
    """The message recorded last, whenever it says it was sent: what a card that was read before it
    arrived did not show."""
    return (await last_ids(session, [item.id])).get(item.id)


async def last_ids(session: AsyncSession, item_ids: Sequence[str]) -> dict[str, str]:
    """`last_id` of several work items in one query; an item with no message is not in the answer."""
    newest = (WorkItemMessage.created_at.desc(), WorkItemMessage.id.desc())
    place = func.row_number().over(partition_by=WorkItemMessage.work_item_id, order_by=newest)
    ranked = (
        select(WorkItemMessage.work_item_id, WorkItemMessage.id, place.label("place"))
        .where(WorkItemMessage.work_item_id.in_(item_ids))
        .subquery()
    )
    found = await session.execute(select(ranked.c.work_item_id, ranked.c.id).where(ranked.c.place == 1))
    return {str(item_id): str(message_id) for item_id, message_id in found.all()}


def with_messages(body: str, rows: Sequence[WorkItemMessage]) -> str:
    """`body`, then the last messages as data; `body` alone when nothing arrived."""
    if not rows:
        return body
    said = "\n\n".join(
        f"{aware(row.at):%Y-%m-%d %H:%M} UTC, {row.via} from {outside.one_line(row.sender)}:\n{row.text}"
        for row in rows[-SHOWN:]
    )
    block = f"{HEADING}\n{outside.as_data(said)}"
    return f"{body}\n\n{block}" if body else block
