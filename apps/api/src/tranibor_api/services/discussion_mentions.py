# SPDX-License-Identifier: Apache-2.0
"""A message names the objects it is about (S63-170, ADR 0361 §4).

A mention is `{kind, ref}`, of one of the kinds of `named_objects` (ADR 0362 §8). Each is resolved AS THE
PERSON, under the rule that guards reading that object, inside the discussion's organisation; one that cannot
be read refuses the whole message with a 422 that says nothing of whether it exists. The turn is told the
kind, the reference and the title, as data (`mention_note`), never the object's content: the assistant reads
it with its own tools, under the person's rights. A mention says what the message is about; it is not a fence.

The note is appended to the message as the attachment note is (`discussion_files.attachment_note`), and left
out of what the person reads (`conversation_search.without_mention_note`, the console's `spoken`).
"""

from __future__ import annotations

import json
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
)
from ..errors import ApiError, unprocessable
from ..knowledge.access import visible_to
from ..rbac import Principal
from ..schemas.agent_sessions import ConversationMention, ConversationMessageCreate
from . import person_artifacts
from .agent_governance import is_member
from .conversation_web import carry_whole_mark, taint
from .discussion_files import MENTION_NOTE_OPENING
from .named_objects.base import Asker, NamedKind
from .named_objects.matching import clean_title

#: The key of a stored message that names them: `[{kind, ref, title}]`. It never leaves for a model.
MENTIONS_KEY: Final = "mentions"
#: What the note says of a title that reads as an instruction.
TITLE_WITHHELD = "title withheld: it reads as an instruction"
UNREADABLE_CODE = "mention_unreadable"
#: What the note says in the place of a reference that reads as an instruction.
REF_WITHHELD = "(reference withheld)"
#: What the skills named by one message weigh at most, all together (a stored message stays readable).
SKILL_NOTES_MAX = 60_000


@dataclass
class Mentioned:
    """An object the person reads, as the message names it."""

    kind: str
    ref: str
    title: str
    #: The restricted bases that mark it (ADR 0114): naming it marks the discussion as reading it does.
    marks: list[str] = field(default_factory=list)
    #: The version of a skill the message follows (S109-05).
    version: int | None = None
    #: The tool of Ask that reads it, told beside it.
    reader: str | None = None
    #: The discussion it is, whose whole mark naming it carries (`discussion.mark`'s rule).
    source: AgentSessionRecord | None = None
    #: A skill's instructions, which go with the message (S109-05).
    note: str = ""

    def stored(self) -> dict[str, Any]:
        kept: dict[str, Any] = {"kind": self.kind, "ref": self.ref, "title": self.title}
        return kept if self.version is None else {**kept, "version": self.version}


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
    return Mentioned("artifact", opened.head.id, clean_title(title))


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
    return Mentioned("knowledge_base", base.slug, clean_title(base.name or base.slug))


#: The kinds read here until the registry has their module.
_UNTIL_THEIR_MODULE = {"artifact": _artifact, "knowledge_base": _knowledge_base}
#: The tool that opens a named object whose kind has no reader of its own (S109-07).
OPENER: Final = "open_object"


async def _of_its_kind(who: Asker, ref: str, kind: NamedKind) -> Mentioned | None:
    named = await kind.resolve(who, ref)
    if named is None:
        return None
    found = Mentioned(named.kind, named.ref, clean_title(named.title), list(named.marks))
    found.reader = kind.reader or OPENER
    if named.kind == "discussion":
        found.source = named.row
    return found


async def _skill(
    session: AsyncSession, principal: Principal, organisation: Organization, ref: str
) -> Mentioned | None:
    # The one exception to "never the content": a person who names a skill asks for it to be followed.
    from .conversation_skills import skill_note

    found = await skill_note(session, principal, organisation, ref)
    if found is None:
        return None
    note, skill = found
    return Mentioned("skill", skill.id, clean_title(skill.name), version=skill.version, note=note)


async def _read(
    session: AsyncSession, principal: Principal, organisation: Organization, mention: ConversationMention
) -> Mentioned | None:
    """The object as the person reads it now, or None: missing and forbidden are one answer. An embed's token
    reaches its assistant alone (ADR 0139): through it, nothing is named."""
    if principal.credential == "frame" or not mention.ref.isprintable():
        return None
    from .named_objects.registry import KINDS  # the kinds read discussions, which read this module

    try:
        if mention.kind == "skill":
            return await _skill(session, principal, organisation, mention.ref)
        kind = KINDS.get(mention.kind)
        if kind is not None:
            return await _of_its_kind(Asker(session, principal, organisation), mention.ref, kind)
        read = _UNTIL_THEIR_MODULE.get(mention.kind)
        return await read(session, principal, organisation, mention.ref) if read else None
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
    """What the turn is told: kind, reference and title, one line each. NEVER the content, but a skill's
    instructions, which follow the lines."""
    if not mentions:
        return ""
    lines = [MENTION_NOTE_OPENING]
    for one in mentions:
        flagged = bool(suspicions(one.title, source="mention"))
        title = TITLE_WITHHELD if flagged else f"title {json.dumps(one.title, ensure_ascii=False)}"
        # A path or a name is written by people too.
        ref = REF_WITHHELD if suspicions(one.ref, source="mention") else one.ref
        how = f": read it with `{one.reader}`" if one.reader else ""
        lines.append(f"- {one.kind} {ref} ({title}){how}")
    notes = [one.note for one in mentions if one.note]
    share = SKILL_NOTES_MAX // max(1, len(notes))
    lines.append("\n\n".join(n if len(n) <= share else f"{n[:share]}\n[cut here]" for n in notes))
    return "\n".join(lines).rstrip("\n")


def mark_discussion(record: AgentSessionRecord, mentions: Sequence[Mentioned]) -> None:
    """A work item marked by a restricted base taints the discussion when named, as when it is read."""
    for one in mentions:
        if one.source is not None:
            carry_whole_mark(record, one.source)
        elif one.marks:
            taint(record, "marked_work_item", one.marks)


def for_the_model(body: dict[str, Any]) -> dict[str, Any]:
    """A model call's body without the key that keeps the mentions of a stored message."""
    messages = body.get("messages")
    if not isinstance(messages, list) or not any(isinstance(m, dict) and MENTIONS_KEY in m for m in messages):
        return body
    sent = [{k: v for k, v in m.items() if k != MENTIONS_KEY} if isinstance(m, dict) else m for m in messages]
    return {**body, "messages": sent}
