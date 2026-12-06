# SPDX-License-Identifier: Apache-2.0
"""A discussion follows what it started (S63-65, synthesis 5.10): pull, no event consumer.

A work item a discussion filed (a `ConversationAction` of status `executed` whose `result` carries
`work_item_id`) is followed. What the discussion last knew of it is `context.followed[work_item_id]`:
`{"key", "seen_state"}`, where `seen_state` is the item's state and whether a person's decision is open on it.

- `GET /me/conversations` rows say `followed_waiting` (followed items that wait for a decision) and
  `followed_changed` (followed items that are not as the discussion last saw them), without writing anything.
- `GET /me/conversations/{id}` appends ONE note per change ("LEG-88 moved to Waiting for Legal approval
  [Open]") and records the new state, so a second read appends nothing. A note is text the platform writes: it
  costs no model call, it is stored as a system message the next turn reads, and the console shows it apart.

Only what the person may read in this discussion is followed: a work item of another organisation, of a
project they do not read, or whose restricted bases they do not read, is silent (no note, no flag, nothing
recorded: if they read it again later, the note says where it stands then). The person is read through the
discussion's origin (`conversation_origin.narrowed`, S63-48): a discussion opened by a token bound to one
project hears only of that project, since its next turn reads the notes. While a turn holds the conversation
nothing is appended (the turn would overwrite it): the read after the turn does."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware

from ..db.models import (
    AgentSessionRecord,
    ConversationAction,
    HumanRequest,
    Organization,
    Project,
    WorkItem,
)
from ..knowledge.marked import readable_ids
from ..rbac import Permission, Principal
from .conversation_origin import bound_project_id, narrowed
from .conversation_phrases import humanise_state, note_text
from .tickets import work_item_dto

FOLLOWED = "followed"
#: What a note opens with: the platform wrote it, the console shows it as a note, the model reads it as a
#: system message.
NOTE_PREFIX = "Note: "


def is_note(message: dict[str, Any]) -> bool:
    return message.get("role") == "system" and str(message.get("content") or "").startswith(NOTE_PREFIX)


def _snapshot(state: str, waiting: bool) -> str:
    return f"{state}|{'open' if waiting else 'none'}"


@dataclass(frozen=True)
class _Seen:
    item: WorkItem
    project: Project
    waiting: bool

    @property
    def snapshot(self) -> str:
        return _snapshot(self.item.state, self.waiting)


@dataclass(frozen=True)
class Flags:
    waiting: int = 0
    changed: int = 0


async def _waiting(session: AsyncSession, item_ids: list[str]) -> set[str]:
    if not item_ids:
        return set()
    rows = await session.execute(
        select(HumanRequest.work_item_id).where(
            HumanRequest.work_item_id.in_(item_ids), HumanRequest.decided_at.is_(None)
        )
    )
    return {str(r) for r in rows.scalars()}


async def start_following(session: AsyncSession, record: AgentSessionRecord, item: WorkItem) -> None:
    """The discussion filed `item`: what it is now is what the discussion knows."""
    followed = dict((record.context or {}).get(FOLLOWED) or {})
    followed[item.id] = {
        "key": item.tracker_key,
        "seen_state": _snapshot(item.state, item.id in await _waiting(session, [item.id])),
    }
    record.context = {**(record.context or {}), FOLLOWED: followed}


async def _watched(session: AsyncSession, records: list[AgentSessionRecord]) -> dict[str, list[str]]:
    """`{conversation id: work item ids it filed, oldest first}`."""
    found: dict[str, list[str]] = {r.id: [] for r in records}
    if not records:
        return found
    rows = await session.execute(
        select(ConversationAction.conversation_id, ConversationAction.result)
        .where(
            ConversationAction.conversation_id.in_(found),
            ConversationAction.status == "executed",
        )
        .order_by(ConversationAction.created_at, ConversationAction.id)
    )
    for conversation_id, result in rows.all():
        item_id = str((result or {}).get("work_item_id") or "")
        if item_id and item_id not in found[conversation_id]:
            found[conversation_id].append(item_id)
    return found


async def _contexts(session: AsyncSession, records: list[AgentSessionRecord]) -> dict[str, dict[str, Any]]:
    """The `followed` map of each conversation (a list's rows do not load their context)."""
    if not records:
        return {}
    rows = await session.execute(
        select(AgentSessionRecord.id, AgentSessionRecord.context).where(
            AgentSessionRecord.id.in_([r.id for r in records])
        )
    )
    return {str(i): dict((c or {}).get(FOLLOWED) or {}) for i, c in rows.all()}


async def _readable(
    session: AsyncSession, principal: Principal, records: list[AgentSessionRecord], item_ids: set[str]
) -> dict[tuple[str, str], _Seen]:
    """`{(conversation id, work item id): _Seen}` of the followed items the person reads now: in the
    conversation's organisation, project readable, restricted bases readable."""
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(WorkItem, Project, Organization.slug)
            .join(Project, Project.id == WorkItem.project_id)
            .join(Organization, Organization.id == Project.org_id)
            .where(WorkItem.id.in_(item_ids))
        )
    ).all()
    waiting = await _waiting(session, sorted(item_ids))
    allowed: dict[str, set[str]] = {}
    for org_id in {row[1].org_id for row in rows}:
        mine = [row[0] for row in rows if row[1].org_id == org_id]
        allowed[org_id] = await readable_ids(session, principal, mine, org_id)
    by_item = {
        row[0].id: (row[0], row[1], row[2])
        for row in rows
        if row[0].id in allowed[row[1].org_id] and principal.can(Permission.PROJECT_READ, row[2], row[1].slug)
    }
    return {
        (record.id, item_id): _Seen(by_item[item_id][0], by_item[item_id][1], item_id in waiting)
        for record in records
        for item_id in item_ids
        if item_id in by_item and by_item[item_id][1].org_id == record.org_id
    }


def _known(
    watched: dict[str, list[str]], contexts: dict[str, dict[str, Any]], record: AgentSessionRecord
) -> list[str]:
    ids = [*contexts.get(record.id, {}), *watched.get(record.id, [])]
    return list(dict.fromkeys(ids))


async def flags_of(
    session: AsyncSession, principal: Principal, records: list[AgentSessionRecord]
) -> dict[str, Flags]:
    """The two counters of each conversation's row. Reads only."""
    watched, contexts = await _watched(session, records), await _contexts(session, records)
    # One reader per origin: the person as they are for every console discussion, narrowed to its project
    # for a discussion a bound token opened (a bound project implies its organisation).
    readers: dict[str | None, tuple[Principal | None, list[AgentSessionRecord]]] = {}
    for record in records:
        bound = bound_project_id(record)
        if bound not in readers:
            readers[bound] = (await narrowed(session, principal, record), [])
        readers[bound][1].append(record)
    seen: dict[tuple[str, str], _Seen] = {}
    for reader, group in readers.values():
        if reader is not None:
            every = {i for r in group for i in _known(watched, contexts, r)}
            seen |= await _readable(session, reader, group, every)
    found: dict[str, Flags] = {}
    for record in records:
        waiting = changed = 0
        for item_id in _known(watched, contexts, record):
            now = seen.get((record.id, item_id))
            if now is None:
                continue
            waiting += now.waiting
            before = contexts.get(record.id, {}).get(item_id)
            # An item the discussion filed before it kept a memory of it has none to differ from.
            changed += before is not None and before.get("seen_state") != now.snapshot
        if waiting or changed:
            found[record.id] = Flags(waiting, changed)
    return found


async def _moved(
    session: AsyncSession, principal: Principal, row: AgentSessionRecord
) -> tuple[list[dict[str, str]], dict[str, Any]] | None:
    """The notes owed for `row` and the `followed` map to keep, or `None` when nothing moved."""
    lease = aware(row.turn_lease_until)
    if lease is not None and lease > utcnow():
        return None
    reader = await narrowed(session, principal, row)
    if reader is None:  # the bound project is gone: nothing is readable
        return None
    watched, contexts = await _watched(session, [row]), await _contexts(session, [row])
    seen = await _readable(session, reader, [row], set(_known(watched, contexts, row)))
    followed = dict(contexts.get(row.id, {}))
    notes: list[dict[str, str]] = []
    dirty = False
    for item_id in _known(watched, contexts, row):
        now = seen.get((row.id, item_id))
        if now is None:
            continue
        before = followed.get(item_id)
        if before is not None and before.get("seen_state") != now.snapshot:
            dto = await work_item_dto(session, now.item, now.project)
            # A state that declares no display name reads as words, not as its key (`waiting_legal`).
            where = (
                humanise_state(dto.state) if dto.state_display in (None, "", dto.state) else dto.state_display
            )
            notes.append(
                {
                    "role": "system",
                    "content": NOTE_PREFIX + note_text(now.item.tracker_key, where, now.waiting),
                }
            )
        if before is None or before.get("seen_state") != now.snapshot:
            followed[item_id] = {"key": now.item.tracker_key, "seen_state": now.snapshot}
            dirty = True
    return (notes, followed) if dirty else None


async def append_notes(session: AsyncSession, principal: Principal, record: AgentSessionRecord) -> int:
    """One note per followed item that moved since the discussion last saw it; how many were appended."""
    # Compared first without a lock (S63-110): a read with nothing new, the usual one, takes no row lock.
    if await _moved(session, principal, record) is None:
        return 0
    # Something changed: locked and re-read, so two reads at once give one note and a turn that claims the
    # row meanwhile does not find its messages overwritten by a stale list (the pattern of `claim_turn`).
    row = (
        await session.execute(
            select(AgentSessionRecord)
            .where(AgentSessionRecord.id == record.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    owed = await _moved(session, principal, row)
    if owed is None:
        return 0
    notes, followed = owed
    row.messages = [*(row.messages or []), *notes]
    row.context = {**(row.context or {}), FOLLOWED: followed}
    await session.flush()
    return len(notes)
