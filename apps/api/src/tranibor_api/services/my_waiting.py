# SPDX-License-Identifier: Apache-2.0
"""What needs the person's OK, as one list for the Ask home strip and the top-bar badge (S63-57, ADR 0236).

It composes `my_pending.read_pending` (decisions waiting for the person, governed actions they may approve,
changes and starts an assistant proposed in their discussions and they have not confirmed) and adds nothing of
its own: every item has already passed the rule of the route that decides it, and the readability of the work
item behind it is checked in batches there. Reading it decides nothing and calls no model.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..rbac import Principal
from ..schemas.ask_home import WaitingItem, WaitingList
from ..schemas.pending import PendingItem
from .my_pending import read_pending


def open_path(item: PendingItem) -> str:
    """The console page where the person answers `item`."""
    where = item.where
    if item.kind in ("conversation_action", "launch"):
        return f"/ask/{where.conversation_id}"
    if item.kind == "event_proposal":
        # Answered in the waiting band of My space (ADR 0348): `/me/pending` was never a page of the console.
        return f"/space?proposal={item.id}"
    if item.kind == "human_step":
        return f"/p/{where.project_slug}/items/{where.work_item_id}#decision"
    # A governed action is approved on its own page, even when it belongs to a work item: the address
    # `/me/pending` gives as `decision.url`.
    return f"/p/{where.project_slug}/actions/{item.id}"


def _waiting(item: PendingItem) -> WaitingItem:
    proposal = item.kind in ("conversation_action", "launch", "event_proposal")
    return WaitingItem(
        kind="proposal" if proposal else "decision",
        source=item.kind,
        id=item.id,
        what=item.what,
        what_phrase=item.what_phrase,
        where=item.where,
        since=item.since,
        due_at=item.due_at,
        open_path=open_path(item),
    )


async def waiting_for(
    session: AsyncSession, principal: Principal, *, org: str | None = None, limit: int = 20
) -> WaitingList:
    """Everything that needs the person's OK, newest first as `/me/pending` lists it. `org` keeps one
    organisation's, in the queries themselves, so another's backlog hides none of them; `count` is the whole
    (a kind is read up to `my_pending.READ_AHEAD`), `items` the first `limit`."""
    pending = (await read_pending(session, principal, org=org)).items
    return WaitingList(count=len(pending), items=[_waiting(p) for p in pending[:limit]])
