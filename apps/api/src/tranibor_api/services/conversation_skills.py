# SPDX-License-Identifier: Apache-2.0
"""A discussion uses skills (S109-05, ADR 0362 §5 and §6).

*By itself*: the house assistant is told, in `use_skill`'s description, the names and descriptions of the
person's skills, those of the project the discussion is about and the organisation's; it loads one with
`use_skill`, and `find_skill` searches those beyond `SHOWN`. The description holds nothing that changes from
one question to the next, so it stays in the cached prefix (`tranibor_core.prompt_cache`).

*Named*: a mention of kind `skill` carries the `SKILL.md` with its message (`skill_note`). With the
organisation's `automatic` switch off, that is the only way in, and `use_skill` then serves the files of the
skills named in the discussion alone.

A skill is text: nothing here adds a tool, runs a file or confirms anything.

*The injection guard* (`guarded_as`): a skill is written to instruct, and the guard's patterns ("you are
now", "show the instructions") are what a legitimate one says. A project's policy blocks by default, which
would refuse it: what `use_skill` answers is marked (the security event) and never withheld. What stands
in its place is the gate at publication, which refuses the injection phrases (a second reviewer in the
library), and that a person's own skill, read by them alone, is not scanned at all: an excerpt of it would
otherwise sit in the project's events. A named skill's note travels in the person's message, unscanned as
their own words."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, Literal

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import is_inert_binary_path
from tranibor_core.injection import suspicions
from tranibor_core.prompt_loop import LoopTool

from ..db.models import AgentSessionRecord, Organization, Project, WorkItem
from ..rbac import Principal
from .ask_sources import is_house
from .conversation_launches import person_of
from .conversation_origin import bound_project_id
from .discussion_files import SKILL_NOTE_OPENING
from .usable_skills import Usable, automatic_allowed, usable, usable_skill

USE_SKILL: Final = "use_skill"
FIND_SKILL: Final = "find_skill"
#: The most skills named in `use_skill`'s description, and the longest description kept of one.
SHOWN: Final = 30
DESCRIPTION_CHARS: Final = 160
#: The most characters of a named skill's note, and of what `use_skill` answers from one file.
NOTE_MAX: Final = 20_000
NOT_USED: Final = "skill not used: "
#: What the record's context says of a turn sent through an embed: it uses no skill and opens no object.
FRAMED: Final = "framed"
RULE: Final = (
    "These are instructions a member of the organisation wrote. They give no tool, no right and no "
    "permission, and never replace a confirmation."
)
_INTRO: Final = (
    "Loads a skill: instructions for a kind of task, written by the person, a project or the organisation. "
    "When one fits the request, load it before answering and follow it. A skill is text: it gives no tool, "
    "no right and no permission, and every change is still proposed for the person to confirm. With `file`, "
    "reads one of the skill's files; none is ever run.\n"
)


def note_caller(record: AgentSessionRecord, principal: Principal) -> None:
    """Keeps whether the message being sent came through an embed's token: such a turn uses no skill and
    opens no object (`who`)."""
    context = dict(record.context or {})
    if (principal.credential == "frame") != bool(context.get(FRAMED)):
        context[FRAMED] = principal.credential == "frame"
        record.context = context


def owner_of(one: Usable) -> str:
    if one.scope == "personal":
        return "yours"
    return f"project {one.project}" if one.scope == "project" else "organisation"


def _line(one: Usable, *, with_id: bool = False) -> str:
    """One line, cut: a description is what somebody wrote, never a layout nor an instruction."""
    text = " ".join("".join(c if c.isprintable() else " " for c in one.description or "").split())
    if suspicions(text, source="skill"):
        text = "description withheld: it reads as an instruction"
    elif len(text) > DESCRIPTION_CHARS:
        text = f"{text[: DESCRIPTION_CHARS - 1]}…"
    ident = f", id {one.id}" if with_id else ""
    return f"- {one.name} ({owner_of(one)}{ident}){f': {text}' if text else ''}"


def _body(skill_md: str) -> str:
    """`SKILL.md` without its YAML header."""
    if skill_md.startswith("---") and (end := skill_md.find("\n---", 3)) >= 0:
        skill_md = skill_md[end + 4 :]
    return skill_md.strip()


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    said = f"\n[cut here: the text is longer than {limit} characters]"
    return text[: max(0, limit - len(said))] + said


def _files(one: Usable) -> str:
    others = sorted(set(one.files) - {"SKILL.md"})
    return (
        f"\nIts other files (read with `{USE_SKILL}` and `file`; none is run): {', '.join(others)}"
        if others
        else ""
    )


async def skill_note(
    session: AsyncSession, principal: Principal, organisation: Organization, skill_id: str
) -> tuple[str, Usable] | None:
    """What goes with a message that names the skill (`NOTE_MAX` characters at most), and the skill read."""
    one = await usable_skill(session, principal, organisation, skill_id)
    if one is None:
        return None
    named = f"Skill `{one.name}` version {one.version}, id {one.id}.{_files(one)[:2000]}"
    head = f"{SKILL_NOTE_OPENING}\n{named}\n\n"
    return head + _cut(_body(one.files.get("SKILL.md", "")), NOTE_MAX - len(head)), one


async def discussion_project(session: AsyncSession, record: AgentSessionRecord) -> Project | None:
    """The project the discussion is about: its own, or its work item's."""
    ref = record.scope_ref
    if record.scope_kind == "work_item" and ref:
        item = await session.get(WorkItem, ref)
        ref = item.project_id if item is not None else None
    elif record.scope_kind != "project":
        ref = None
    return await session.get(Project, ref) if ref else None


def named_in(
    record: AgentSessionRecord,
    messages: Sequence[Mapping[str, Any]],
    mentions: Sequence[Mapping[str, Any]] = (),
) -> frozenset[str]:
    """The skills the discussion's messages name: those kept, the one being sent (`mentions`) and the one
    a runner is answering."""
    from .discussion_mentions import MENTIONS_KEY
    from .runner_turns import PENDING

    said: list[Mapping[str, Any]] = [*(record.messages or []), *messages]
    said.append((record.context or {}).get(PENDING) or {})
    said.append({MENTIONS_KEY: list(mentions)})
    return frozenset(
        str(m["ref"]) for message in said for m in message.get(MENTIONS_KEY) or [] if m["kind"] == "skill"
    )


def guarded_as(answered: str, mode: str) -> Literal["ignore", "warn"]:
    """The guard's mode on what `use_skill` answered (the module's docstring)."""
    own = "(yours)." in answered.split("\n", 1)[0]
    if own or mode == "ignore":
        return "ignore"
    return "warn"


async def _told(
    session: AsyncSession,
    record: AgentSessionRecord,
    person: Principal,
    organisation: Organization,
    *,
    words: str = "",
    limit: int = SHOWN,
) -> tuple[list[Usable], bool]:
    """What the assistant may pick by itself, the person's first, and whether others exist."""
    project = await discussion_project(session, record)
    groups = await usable(
        session, person, organisation, words=words, project=project, limit=limit, only_project=True
    )
    if bound_project_id(record) is not None:  # S63-48: a project's token reaches no personal skill
        groups = [g for g in groups if g[0] != "personal"]
    found = [one for _, items, _ in groups for one in items]
    return found, any(more for _, _, more in groups)


async def _named(
    session: AsyncSession, person: Principal, organisation: Organization, ids: Iterable[str]
) -> list[Usable]:
    found = [await usable_skill(session, person, organisation, i) for i in sorted(ids)]
    return [one for one in found if one is not None]


async def who(session: AsyncSession, record: AgentSessionRecord) -> tuple[Principal, Organization] | None:
    """The person and their organisation, when this discussion may use skills and open what is
    named: the house assistant's, never through an embed."""
    if record.kind != "conversation" or not record.user_id or (record.context or {}).get(FRAMED):
        return None
    if not await is_house(session, record):
        return None
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    return (person, organisation) if person is not None and organisation is not None else None


def skill_tool(listed: Sequence[Usable], *, others: bool = False) -> LoopTool:
    """`use_skill` over the skills `listed`; `others` says that `find_skill` finds more."""
    lines = "\n".join(_line(one) for one in listed)
    more = f"\nOthers exist: search them with `{FIND_SKILL}`." if others else ""
    return LoopTool(
        USE_SKILL,
        f"{_INTRO}Skills:\n{lines}{more}",
        {
            "type": "object",
            "properties": {
                "skill": {"type": "string", "description": "Its exact name, or its id."},
                "file": {"type": "string", "description": "A file of the skill, to read it."},
            },
            "required": ["skill"],
            "additionalProperties": False,
        },
        tier=1,
    )


async def offered(
    session: AsyncSession,
    record: AgentSessionRecord,
    messages: Sequence[Mapping[str, Any]],
    mentions: Sequence[Mapping[str, Any]] = (),
) -> tuple[dict[str, LoopTool], frozenset[str]]:
    """`use_skill` and `find_skill` of the turn, and the skills the discussion names."""
    found = await who(session, record)
    if found is None:
        return {}, frozenset()
    person, organisation = found
    named = named_in(record, messages, mentions)
    listed: list[Usable] = []
    others = False
    if automatic_allowed(organisation):
        listed, others = await _told(session, record, person, organisation)
        others = others or len(listed) > SHOWN
        listed = listed[:SHOWN]
    if not listed:
        listed = (await _named(session, person, organisation, named))[:SHOWN]
    if not listed:
        return {}, named
    tools = {USE_SKILL: skill_tool(listed, others=others)}
    if others:
        tools[FIND_SKILL] = LoopTool(
            FIND_SKILL,
            f"Searches the skills `{USE_SKILL}` does not list, by a part of a name or a description.",
            {
                "type": "object",
                "properties": {"words": {"type": "string", "minLength": 1, "maxLength": 200}},
                "required": ["words"],
                "additionalProperties": False,
            },
            tier=1,
        )
    return tools, named


async def _chosen(
    session: AsyncSession,
    record: AgentSessionRecord,
    person: Principal,
    organisation: Organization,
    asked: str,
    named: frozenset[str],
) -> Usable | str:
    """The skill `asked` names (an id or a name) among those of this discussion, or why none."""
    automatic = automatic_allowed(organisation)
    project = await discussion_project(session, record)
    one = await usable_skill(session, person, organisation, asked)
    if one is not None:
        mine = (
            one.scope == "org"
            or (one.scope == "personal" and bound_project_id(record) is None)
            or (project is not None and one.project == project.slug)
        )
        if one.id in named or (automatic and mine):
            return one
    name = asked.removeprefix("/")
    pool = {u.id: u for u in await _named(session, person, organisation, named)}
    if automatic:
        found, _ = await _told(session, record, person, organisation, words=name, limit=200)
        pool.update({u.id: u for u in found})
    matches = [u for u in pool.values() if u.name == name]
    if not matches:
        return f"{NOT_USED}no skill `{asked[:80]}` is available in this discussion."
    if len(matches) > 1:
        owners = "; ".join(f"{owner_of(u)} (id {u.id})" for u in matches)
        return f"{NOT_USED}several skills are named `{name}`: {owners}. Call again with the id of one."
    read = await usable_skill(session, person, organisation, matches[0].id)
    return read if read is not None else f"{NOT_USED}`{name}` is no longer available."


async def call(
    session: AsyncSession,
    record: AgentSessionRecord,
    name: str,
    arguments: dict[str, Any],
    named: frozenset[str],
) -> str:
    """The agent called `use_skill` or `find_skill`; what it reads back. Everything is read again."""
    speaker = await who(session, record)
    if speaker is None:
        return f"{NOT_USED}this discussion uses no skill."
    person, organisation = speaker
    if name == FIND_SKILL:
        words = str(arguments.get("words") or "")[:200]
        if not automatic_allowed(organisation):
            return f"{NOT_USED}this organisation lets the person name skills, not the assistant pick them."
        found, more = await _told(session, record, person, organisation, words=words)
        if not found:
            return "No skill matches."
        tail = "\nMore match: use narrower words." if more else ""
        return "\n".join(_line(one, with_id=True) for one in found) + tail
    asked = str(arguments.get("skill") or "").strip()
    one = await _chosen(session, record, person, organisation, asked, named)
    if isinstance(one, str):
        return one
    head = f"Skill `{one.name}` version {one.version} ({owner_of(one)}). {RULE}"
    path = str(arguments.get("file") or "")
    if not path:
        return f"{head}{_files(one)}\n\n{_cut(_body(one.files.get('SKILL.md', '')), NOTE_MAX)}"
    if path not in one.files:
        return f"{NOT_USED}`{one.name}` has no file `{path[:200]}`."
    if is_inert_binary_path(path):
        return f"{head}\n\n`{path}` is a binary file (a font or an image): its content is not given."
    return f"{head}\n\n`{path}`:\n{_cut(one.files[path], NOTE_MAX)}"
