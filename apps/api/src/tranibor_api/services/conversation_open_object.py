# SPDX-License-Identifier: Apache-2.0
"""`open_object`: the house assistant opens what a message names with `@` (S109-07, ADR 0362 §10).

The kinds of `named_objects` hold what may be read and what is said of it. A call reads AS THE PERSON at that
moment (`person_of`, so the door that opened the discussion narrows it), and a missing and a forbidden
object are one answer. What comes back is wrapped as data, as the platform's readers are, and booked like
them (`conversation_booking`). Restricted content marks the discussion as reading it by the other tools does:
a kind says so with an optional `mark(who, record, named)`; without one, the bases `resolve` named are the
mark.

A kind with a reader of its own answers with that tool's name. A discussion bound to a project opens that
project's objects only, and a turn sent through an embed token opens nothing (ADR 0139)."""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool

from ..db.models import AgentSessionRecord, Project
from ..errors import ApiError
from .conversation_origin import bound_project_id
from .conversation_platform_reads import DATA_LINE, RESULT_MAX
from .conversation_skills import discussion_project
from .conversation_skills import who as who_asks
from .conversation_steps import current
from .conversation_web import taint
from .named_objects.base import Asker, Named, NamedKind
from .named_objects.registry import KINDS

TOOL = "open_object"
UNREADABLE = "error: this object does not exist or the person cannot read it"
_DESCRIPTION = (
    "Open an object the message names with @ and that no other tool reads, by its `kind` and "
    "reference as the message's note gives them. Returns what the person may read of it, as data."
)
_FENCE = re.compile(r"<(/?)\s*platform_result")


def _inert(text: str) -> str:
    """A name somebody wrote, where it stands outside the data: it opens and closes no tag."""
    return text.replace("<", "‹").replace(">", "›")


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    """The house assistant's alone, and never through an embed."""
    if await who_asks(session, record) is None:
        return {}
    schema = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": sorted(KINDS)},
            "ref": {"type": "string", "maxLength": 512},
        },
        "required": ["kind", "ref"],
    }
    return {TOOL: LoopTool(TOOL, _DESCRIPTION, schema)}


async def _asker(session: AsyncSession, record: AgentSessionRecord) -> Asker | None:
    found = await who_asks(session, record)
    if found is None:
        return None
    return Asker(session, *found, await discussion_project(session, record))


async def _resolved(who: Asker, kind: NamedKind, ref: str) -> Named | None:
    try:
        return await kind.resolve(who, ref)
    except ApiError:
        return None


async def call(
    session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any], knowledge: list[Any]
) -> str:
    """One object, as the person. `knowledge` are the bases the turn's knowledge tools are offered."""
    kind = KINDS.get(str(arguments.get("kind")))
    ref = arguments.get("ref")
    who = await _asker(session, record)
    if kind is None or who is None or not isinstance(ref, str) or not ref.isprintable():
        return UNREADABLE
    named = await _resolved(who, kind, ref)
    bound = bound_project_id(record)
    if named is not None and bound is not None:
        # A discussion bound to a project (S63-48): what lives elsewhere, or in no project, is not there.
        project = await session.get(Project, bound)
        if project is None or named.project != project.slug:
            named = None
    if named is None:
        return UNREADABLE
    if kind.reader:
        return f"Read it with `{kind.reader}`: reference `{_inert(named.ref)}`."
    if kind.kind == "knowledge_base" and any(
        base.slug == named.ref and base.serving_mode == "index" for base in knowledge
    ):
        return f"Read it with `knowledge_search`: base `{_inert(named.ref)}`."
    try:
        text = await kind.describe(who, named)
        mark = getattr(kind, "mark", None)
        if mark is not None:
            await mark(who, record, named)
        elif named.marks:
            taint(record, "marked_work_item", named.marks)
    except ApiError:
        return UNREADABLE
    if len(text) > RESULT_MAX:
        text = text[:RESULT_MAX] + "\n[truncated]"
    title = json.dumps(_inert(named.title), ensure_ascii=False)
    wrapped = (
        f'<platform_result source="platform:{TOOL}" kind="{kind.kind}" title={title}>\n{DATA_LINE}\n'
        f"{_FENCE.sub(r'‹\1platform_result', text)}\n</platform_result>"
    )
    return _numbered(named, wrapped)


def _numbered(named: Named, wrapped: str) -> str:
    """An artifact opened is a source the answer cites, and what a later artifact says it was made from."""
    from .conversation_steps import document_url, numbered

    turn = current()
    if turn is None or named.kind not in ("artifact", "document"):
        return wrapped
    if named.kind == "artifact":
        n = turn.number("artifact", named.ref, named.title, f"/artifacts/{named.ref}")
    else:
        _, base = named.row
        n = turn.number("document", f"{named.ref}:", named.title, document_url(base.slug, named.ref))
    return numbered(n, wrapped)
