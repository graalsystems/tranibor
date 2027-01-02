# SPDX-License-Identifier: Apache-2.0
"""The one way in for what has no trigger of its own: a phone (S112-51), a mailbox (S112-63) (S112-64).

A delivery opens the work item of its key, or joins the one that is open. The key holds the source and the
workflow, so that two workflows never share a work item.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Project, WorkItem
from ..errors import conflict
from ..rbac import SYSTEM
from ..schemas import WorkItemCreate
from . import work_item_messages
from .initiator import initiator
from .responsibility import trigger_holder

Outcome = Literal["opened", "appended", "duplicate"]


@dataclass(frozen=True, slots=True)
class Receipt:
    outcome: Outcome
    item: WorkItem | None


def _safe(part: str) -> str:
    return re.sub(r"[^A-Za-z0-9._]+", "_", part).strip("_")


def received_key(prefix: str, source: str, workflow: str, group: str) -> str:
    """`<PREFIX>-<source>.<workflow>.<group>`. The last `-` segment holds a `.`, so the platform's own
    numbering never counts it. A group the key cannot hold as written gets its digest, so that two senders
    never share a work item."""
    kept = _safe(group)[:80]
    if kept != group:
        kept = f"{kept}.{hashlib.sha256(group.encode()).hexdigest()[:12]}"
    return f"{prefix}-{_safe(source)[:32]}.{_safe(workflow)[:80]}.{kept}"


def _once(delivery: str) -> str:
    return delivery if len(delivery) <= 150 else hashlib.sha256(delivery.encode()).hexdigest()


async def receive(  # noqa: PLR0913 - what a delivery is made of, each said by its caller
    session: AsyncSession,
    project: Project,
    *,
    source: str,
    workflow: str | None,
    group: str,
    delivery: str,
    fields: dict[str, Any],
    title: str,
    body: str,
    message: work_item_messages.Received,
    when_open: Literal["ignore", "append"],
    labels: Sequence[str] = (),
) -> Receipt:
    """Opens a work item (`opened`; an ended one of the key starts again), adds `message` to the open one
    (`appended`), or does nothing (`duplicate`: the delivery was already taken, or `ignore` and the item is
    open). The message that opens a work item is its fields and body, not one of its messages.

    Holds the key's lock until the caller commits: a caller with several deliveries commits each."""
    try:
        async with session.begin_nested():
            return await _receive(
                session,
                project,
                source=source,
                workflow=workflow,
                group=group,
                delivery=_once(delivery),
                fields=fields,
                title=title,
                body=body,
                message=message,
                when_open=when_open,
                labels=labels,
            )
    except IntegrityError:
        # The same delivery taken twice at once: the other one has it.
        return Receipt("duplicate", None)


async def _receive(  # noqa: PLR0913 - `receive`, inside its savepoint
    session: AsyncSession,
    project: Project,
    *,
    source: str,
    workflow: str | None,
    group: str,
    delivery: str,
    fields: dict[str, Any],
    title: str,
    body: str,
    message: work_item_messages.Received,
    when_open: Literal["ignore", "append"],
    labels: Sequence[str],
) -> Receipt:
    from .recurrence import restart_work_item
    from .tickets import create_work_item, internal_work_item_key, tracker_is_internal
    from .triggers import first_delivery

    if not await tracker_is_internal(session, project):
        raise conflict(
            f"{source}: the project's tracker is external; what is received opens work items in the "
            "internal tracker only"
        )
    prefix = await internal_work_item_key(session, project, numerotee=False)
    key = received_key(prefix, source, workflow or "", group)
    if not await first_delivery(session, project, f"received:{source}", delivery):
        found = await session.execute(
            select(WorkItem).where(WorkItem.project_id == project.id, WorkItem.tracker_key == key)
        )
        return Receipt("duplicate", found.scalar_one_or_none())
    existing = await work_item_messages.claim(session, project, key)
    by = initiator("trigger", source)
    if existing is None:
        item = await create_work_item(
            session,
            SYSTEM,
            project,
            WorkItemCreate(
                title=" ".join(title.split())[:500] or source,
                body=body,
                workflow=workflow,
                labels=list(dict.fromkeys([f"trigger:{source}", *labels])),
                fields=fields,
                start=True,
            ),
            canal="trigger",
            key=key,
            initiated_by=by,
            birth=await trigger_holder(session, project, None),
        )
        return Receipt("opened", item)
    reopened = existing.closed_at is not None and await restart_work_item(
        session, project, existing, door=f"trigger:{source}", reason=by
    )
    if when_open == "append":
        await work_item_messages.append(
            session,
            existing,
            via=message.via,
            source_id=f"{source}:{delivery}",
            sender=message.sender,
            text=message.text,
            at=message.at,
        )
    if reopened:
        return Receipt("opened", existing)
    return Receipt("appended" if when_open == "append" else "duplicate", existing)
