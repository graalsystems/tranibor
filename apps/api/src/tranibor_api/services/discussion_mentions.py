# SPDX-License-Identifier: Apache-2.0
"""A message names the objects it is about (S63-170, ADR 0361 §4).

A mention is `{kind, ref}`: a project, a work item, an artifact or a knowledge base. Each is resolved AS THE
PERSON, under the rule that guards reading that object, inside the discussion's organisation; one that cannot
be read refuses the whole message with a 422 that says nothing of whether it exists. The turn is told the
kind, the reference and the title, as data (`mention_note`), never the object's content: the assistant reads
it with its own tools, under the person's rights. A mention says what the message is about; it is not a fence.

The note is appended to the message as the attachment note is (`discussion_files.attachment_note`), and left
out of what the person reads (`conversation_search.without_mention_note`, the console's `spoken`).
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.injection import suspicions

from ..db.models import (
    AgentSessionRecord,
    KnowledgeBase,
    KnowledgeGrant,
    Organization,
    Project,
    WorkItem,
)
from ..errors import ApiError, unprocessable
from ..knowledge.access import visible_to
from ..rbac import Principal
from ..schemas.agent_sessions import ConversationMention, ConversationMessageCreate
from ..schemas.assistants import ConversationScope
from . import person_artifacts
from .agent_governance import is_member
from .conversation_scope import resolve_scope
from .conversation_web import taint
from .discussion_files import MENTION_NOTE_OPENING
from .spaces import listed

#: The key of a stored message that names them: `[{kind, ref, title}]`. It never leaves for a model.
MENTIONS_KEY: Final = "mentions"
#: The most characters of a title kept.
TITLE_CHARS = 200
#: What the note says of a title that reads as an instruction.
TITLE_WITHHELD = "title withheld: it reads as an instruction"
UNREADABLE_CODE = "mention_unreadable"


@dataclass
class Mentioned:
    """An object the person reads, as the message names it."""

    kind: str
    ref: str
    title: str
    #: The restricted bases that mark it (ADR 0114): naming it marks the discussion as reading it does.
    marks: list[str] = field(default_factory=list)

    def stored(self) -> dict[str, str]:
        return {"kind": self.kind, "ref": self.ref, "title": self.title}


def _clean(title: str) -> str:
    """One line, no control or format characters, bounded."""
    spaced = "".join(" " if c.isspace() else c for c in title)
    kept = "".join(c for c in spaced if not unicodedata.category(c).startswith("C"))
    return " ".join(kept.split())[:TITLE_CHARS]


async def _project(
    session: AsyncSession, principal: Principal, organisation: Organization, ref: str
) -> Mentioned | None:
    found = (
        (
            await session.execute(
                select(Project).where(
                    Project.org_id == organisation.id,
                    listed(),  # a personal space is listed to nobody
                    or_(Project.id == ref, Project.slug == ref),
                )
            )
        )
        .scalars()
        .first()
    )
    if found is None:
        return None
    # The check a discussion about the project passes (`resolve_scope`).
    await resolve_scope(session, principal, organisation, ConversationScope(kind="project", ref=found.id))
    return Mentioned("project", found.slug, _clean(found.name or found.slug))


async def _work_item(
    session: AsyncSession, principal: Principal, organisation: Organization, ref: str
) -> Mentioned | None:
    # An id or a tracker key; the project's role and the restricted mark, as a discussion about it asks.
    _, item_id = await resolve_scope(
        session, principal, organisation, ConversationScope(kind="work_item", ref=ref)
    )
    item = await session.get(WorkItem, item_id)
    if item is None:
        return None
    title = f"{item.tracker_key} {item.title}"
    return Mentioned("work_item", item.id, _clean(title), list(item.restricted_knowledge or []))


async def _artifact(
    session: AsyncSession, principal: Principal, organisation: Organization, ref: str
) -> Mentioned | None:
    # Owner or reader of a published version; naming it is not reading it: no read is noted.
    opened = await person_artifacts.read_again(session, principal, ref)
    if opened is None or opened.head.org_id != organisation.id:
        return None
    title = (
        opened.head.title or opened.head.name
        if opened.is_owner
        else person_artifacts.published_title(opened.head)
    )
    return Mentioned("artifact", opened.head.id, _clean(title))


async def _knowledge_base(
    session: AsyncSession, principal: Principal, organisation: Organization, ref: str
) -> Mentioned | None:
    if not is_member(principal, organisation.slug):
        return None
    base = (
        (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.org_id == organisation.id,
                    or_(KnowledgeBase.id == ref, KnowledgeBase.slug == ref),
                )
            )
        )
        .scalars()
        .first()
    )
    if base is None:
        return None
    grants = (
        await session.execute(select(KnowledgeGrant).where(KnowledgeGrant.knowledge_base_id == base.id))
    ).scalars()
    if not visible_to(principal, organisation.slug, base, list(grants)):
        return None
    return Mentioned("knowledge_base", base.slug, _clean(base.name or base.slug))


_READERS = {
    "project": _project,
    "work_item": _work_item,
    "artifact": _artifact,
    "knowledge_base": _knowledge_base,
}


async def _read(
    session: AsyncSession, principal: Principal, organisation: Organization, mention: ConversationMention
) -> Mentioned | None:
    """The object as the person reads it now, or None: missing and forbidden are one answer. An embed's token
    reaches its assistant alone (ADR 0139): through it, nothing is named."""
    if principal.credential == "frame" or not mention.ref.isprintable():
        return None
    try:
        return await _READERS[mention.kind](session, principal, organisation, mention.ref)
    except ApiError:
        return None


def _refused(position: int, mention: ConversationMention) -> ApiError:
    said = (
        f"mention {position + 1} ({mention.kind} `{mention.ref}`) cannot be used: "
        "it does not exist or you cannot read it"
    )
    return unprocessable(
        said, [{"loc": ["body", "mentions", position], "msg": said}], extra={"code": UNREADABLE_CODE}
    )


def _kept(record: AgentSessionRecord) -> list[ConversationMention]:
    """The mentions of the message a Retry or an Edit replaces."""
    from .conversation_turns import last_user_index

    said = list(record.messages or [])
    last = last_user_index(said)
    stored: Sequence[Mapping[str, Any]] = (said[last].get(MENTIONS_KEY) or []) if last is not None else []
    return [ConversationMention(kind=m["kind"], ref=m["ref"]) for m in stored]


async def turn_mentions(
    session: AsyncSession,
    principal: Principal,
    record: AgentSessionRecord,
    body: ConversationMessageCreate,
) -> list[Mentioned]:
    """The mentions of the message about to be sent, each resolved as the person. One they named and cannot
    read is a 422; with `replace_last` and no `mentions`, those of the replaced message are kept, and one no
    longer readable is dropped without a word."""
    keeping = body.replace_last and body.mentions is None
    asked = _kept(record) if keeping else body.mentions or []
    if not asked:
        return []
    organisation = await session.get(Organization, record.org_id)
    assert organisation is not None  # the conversation is the person's, in an organisation of theirs
    found: dict[tuple[str, str], Mentioned] = {}
    for position, mention in enumerate(asked):
        read = await _read(session, principal, organisation, mention)
        if read is None:
            if keeping:
                continue
            raise _refused(position, mention)
        found.setdefault((read.kind, read.ref), read)  # an id and a key of one object are one mention
    return list(found.values())


def mention_note(mentions: Sequence[Mentioned]) -> str:
    """What the turn is told: kind, reference and title, one line each. NEVER the content."""
    if not mentions:
        return ""
    lines = [MENTION_NOTE_OPENING]
    for one in mentions:
        flagged = bool(suspicions(one.title, source="mention"))
        title = TITLE_WITHHELD if flagged else f"title {json.dumps(one.title, ensure_ascii=False)}"
        lines.append(f"- {one.kind} {one.ref} ({title})")
    return "\n".join(lines)


def mark_discussion(record: AgentSessionRecord, mentions: Sequence[Mentioned]) -> None:
    """A work item marked by a restricted base taints the discussion when named, as when it is read."""
    for one in mentions:
        if one.marks:
            taint(record, "marked_work_item", one.marks)


def for_the_model(body: dict[str, Any]) -> dict[str, Any]:
    """A model call's body without the key that keeps the mentions of a stored message."""
    messages = body.get("messages")
    if not isinstance(messages, list) or not any(isinstance(m, dict) and MENTIONS_KEY in m for m in messages):
        return body
    sent = [{k: v for k, v in m.items() if k != MENTIONS_KEY} if isinstance(m, dict) else m for m in messages]
    return {**body, "messages": sent}
