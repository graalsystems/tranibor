# SPDX-License-Identifier: Apache-2.0
"""A discussion of the person's own (`my_conversations.mine`): nobody names another's."""

from __future__ import annotations

from sqlalchemy import func, select

from ...db.models import AgentSessionRecord
from ...errors import ApiError
from .. import my_conversations
from ..conversation_scope import in_project
from ..conversation_search import without_attachment_note
from ..conversation_web import carry_whole_mark, restricted_bases_read
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import contains, ordered

UNTITLED = "Untitled discussion"


class _Discussions:
    kind = "discussion"
    inside: frozenset[str] = frozenset()
    reader = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        if who.organisation.slug not in who.principal.org_roles:
            return [], False
        last = func.coalesce(AgentSessionRecord.last_activity_at, AgentSessionRecord.created_at)
        wanted = select(AgentSessionRecord.id, AgentSessionRecord.title, last).where(
            AgentSessionRecord.kind == "conversation",
            AgentSessionRecord.user_id == who.principal.user_id,
            AgentSessionRecord.org_id == who.organisation.id,
            AgentSessionRecord.title.is_not(None),
        )
        if query.words:
            wanted = wanted.where(contains(query.words, AgentSessionRecord.title))
        first = in_project(who.project.id) if who.project else None
        order = ordered(query.words, (AgentSessionRecord.title,), first, last.desc(), AgentSessionRecord.id)
        rows = (await who.session.execute(wanted.order_by(*order).limit(query.limit + 1))).all()
        found = [
            Named("discussion", ref, title or UNTITLED, detail=f"{at:%Y-%m-%d}") for ref, title, at in rows
        ]
        return found[: query.limit], len(rows) > query.limit

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        try:
            record = await my_conversations.mine(who.session, who.principal, ref)
        except ApiError:
            return None
        if record.org_id != who.organisation.id:
            return None
        bases = tuple(sorted(restricted_bases_read(record) or ()))
        return Named("discussion", record.id, record.title or UNTITLED, marks=bases, row=record)

    async def mark(self, who: Asker, record: AgentSessionRecord, named: Named) -> None:
        """What naming or opening this discussion marks `record` with."""
        if named.row is not None:
            carry_whole_mark(record, named.row)

    async def describe(self, who: Asker, named: Named) -> str:
        from ..conversations import conversation_of  # it imports the mentions, which import the kinds

        record = named.row or await my_conversations.mine(who.session, who.principal, named.ref)
        head = f"Discussion: {named.title} (last messages first)"
        lines, left = [head], DESCRIBED_MAX - len(head)
        for message in reversed(conversation_of(record).messages):
            if message.role == "note":
                continue
            said = without_attachment_note(message.content).strip()
            line = f"{'person' if message.role == 'user' else 'assistant'}: {said}"[:2000]
            if not said or len(line) + 1 > left:
                if said:
                    break
                continue
            lines.append(line)
            left -= len(line) + 1
        return "\n".join(lines)


KIND = _Discussions()
