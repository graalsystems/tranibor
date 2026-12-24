# SPDX-License-Identifier: Apache-2.0
"""A discussion proposes a skill, and the person keeps it (S109-11, ADR 0362 §12).

`propose_skill(name, description, instructions, scope?)` is a proposal like every tool that acts: calling it
creates NOTHING. It builds the `SKILL.md`, holds it to the checks and the gate a publication passes, and
stores a `ConversationAction` of kind `write` with the reserved need `tranibor`, operation `create_skill`.
The card shows the whole text; where the discussion is about a project the person may write in, they choose
there whose it is (`fields.scope` of the confirmation).

Confirming reads everything again from the person's own request and publishes through
`scoped_skills.publish`. The audit row says the scope and the version, never the name: a person's own skill is
named to nobody else."""

from __future__ import annotations

from typing import Any, Final

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool

from ..db.models import AgentSessionRecord, ConversationAction, Organization, Project
from ..errors import conflict, forbidden, unprocessable
from ..rbac import Principal
from ..schemas.conversation_actions import ConversationActionConfirmation
from .agent_governance import is_member
from .conversation_origin import bound_project_id, writes_allowed
from .conversation_project_proposals import NEED, _booked, _finish, _store
from .conversation_skills import discussion_project, who
from .conversation_web import read_restricted
from .scoped_skills import named, own_skills_allowed, publish
from .skill_gate import raises_to_high
from .skill_shares import may_write_there
from .skills import NAME, SkillRefused, assess_version, validate
from .spaces import listed

PROPOSE_SKILL: Final = "propose_skill"
CREATE_SKILL: Final = "create_skill"
TOOLS: Final = frozenset({PROPOSE_SKILL})
OPERATIONS: Final = frozenset({CREATE_SKILL})
#: What the card shows whole, and a named skill's note holds.
INSTRUCTIONS_MAX: Final = 20_000
DESCRIPTION_MAX: Final = 500
_NOT_PROPOSED = "not proposed: "

TOOL: Final = LoopTool(
    PROPOSE_SKILL,
    "Propose to keep a skill: instructions for a kind of task, that a later discussion can follow. "
    "Calling it creates NOTHING: the person reads its whole text on a card and keeps it or not. Use it only "
    "when the person asked to keep a way of doing something. Write the instructions so that they stand "
    "alone, without secrets, web addresses or scripts, which are refused. `scope` `project` proposes it for "
    "the project this discussion is about, when the person may write there.",
    {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "pattern": NAME.pattern,
                "description": "Lowercase letters, digits, dashes.",
            },
            "description": {
                "type": "string",
                "minLength": 1,
                "maxLength": DESCRIPTION_MAX,
                "description": "When to use it, in one or two sentences.",
            },
            "instructions": {"type": "string", "minLength": 1, "maxLength": INSTRUCTIONS_MAX},
            "scope": {"type": "string", "enum": ["personal", "project"]},
        },
        "required": ["name", "description", "instructions"],
        "additionalProperties": False,
    },
)


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    """`propose_skill`, to the house assistant, where people may have skills and the discussion may write."""
    if not writes_allowed(record) or bound_project_id(record) is not None:
        return {}
    found = await who(session, record)
    if found is None or not is_member(found[0], found[1].slug) or not own_skills_allowed(found[1]):
        return {}
    return {PROPOSE_SKILL: TOOL}


def skill_md(name: str, description: str, instructions: str) -> str:
    header = yaml.safe_dump(
        {"name": name, "description": description}, sort_keys=False, allow_unicode=True, width=1000
    )
    return f"---\n{header}---\n\n{instructions}\n"


async def _writable(
    session: AsyncSession, principal: Principal, organisation: Organization, project_id: str | None
) -> Project | None:
    """The project, when `principal` may write its skills there."""
    if not project_id:
        return None
    project = (
        await session.execute(
            select(Project).where(
                Project.id == project_id,
                Project.org_id == organisation.id,
                Project.status != "archived",
                listed(),
            )
        )
    ).scalar_one_or_none()
    # `publish`'s own rule: a contributor reads and writes the project, and not its skills.
    if project is None or not may_write_there(principal, organisation.slug, "project", project.slug):
        return None
    return project


async def _taken(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    name: str,
    project: Project | None,
) -> bool:
    found = await named(
        session,
        organisation,
        scope="project" if project else "personal",
        project=project,
        owner_id=None if project else principal.user_id,
        name=name,
    )
    return found is not None


async def call(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    """The agent called `propose_skill`; what it reads back. Nothing is created."""
    if not await offered(session, record):
        return f"{_NOT_PROPOSED}this discussion cannot keep a skill. Nothing was proposed."
    found = await who(session, record)
    assert found is not None  # `offered` read it
    person, organisation = found
    if read_restricted(record):
        return (
            f"{_NOT_PROPOSED}this discussion read restricted content, and a skill would carry it into "
            "discussions that are not marked so. Nothing was proposed; a discussion that read none may do it."
        )
    name, description, instructions = (
        str(arguments.get(key) or "").strip() for key in ("name", "description", "instructions")
    )
    if not instructions or len(instructions) > INSTRUCTIONS_MAX or len(description) > DESCRIPTION_MAX:
        return (
            f"{_NOT_PROPOSED}give `instructions` of at most {INSTRUCTIONS_MAX} characters and a "
            f"`description` of at most {DESCRIPTION_MAX}."
        )
    files = {"SKILL.md": skill_md(name, description, instructions)}
    try:
        validate(files)
    except SkillRefused as refusal:
        return f"{_NOT_PROPOSED}{refusal}. Nothing was proposed."
    assessment = await assess_version(files)  # the gate `publish` holds it to
    if assessment.risk == "high":
        refused = "; ".join(f.detail for f in assessment.findings if raises_to_high(f))
        return f"{_NOT_PROPOSED}the check of a skill refuses it: {refused}. Nothing was proposed."
    about = await discussion_project(session, record)
    project = await _writable(session, person, organisation, about.id if about else None)
    scope = "project" if arguments.get("scope") == "project" else "personal"
    if scope == "project" and project is None:
        return (
            f"{_NOT_PROPOSED}the person may not keep a skill for this project, or the discussion is "
            "about none. Propose it for themselves, or nothing."
        )
    if await _taken(session, person, organisation, name, project if scope == "project" else None):
        return f"{_NOT_PROPOSED}a skill `{name}` already exists. Nothing was proposed; give another name."
    action = ConversationAction(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id or "",
        need=NEED,
        operation=CREATE_SKILL,
        kind="write",
        arguments={
            "name": name,
            "description": description,
            "skill_md": files["SKILL.md"],
            "scope": scope,
        },
        summary="Keep a skill",  # journalled: a personal skill is named to nobody else (the card names it)
        target={
            "org": organisation.slug,
            "project": project.slug if project else None,
            "project_id": project.id if project else None,
        },
    )
    return await _store(session, record, action)


async def confirm(
    session: AsyncSession,
    record: AgentSessionRecord,
    action: ConversationAction,
    principal: Principal,
    edits: ConversationActionConfirmation | None,
) -> ConversationAction:
    """Publishes the skill as `principal`, the conversation's owner, with the owner they chose."""
    organisation = await session.get(Organization, record.org_id)
    if principal.credential == "frame" or organisation is None or not is_member(principal, organisation.slug):
        raise forbidden("a skill is kept from the console, by a member: nothing was created")
    if not own_skills_allowed(organisation):
        raise conflict(
            "projects and people have no skills of their own in this organisation: nothing was created",
            extra={"code": "own_skills_off"},
        )
    # A skill keeps no mark of what it was written from, and its owner may share it: for nobody, then.
    if action.tainted_restricted or read_restricted(record):
        raise conflict(
            "this discussion read restricted content, and a skill would carry it out: nothing was created",
            extra={"code": "restricted_content"},
        )
    arguments, target = dict(action.arguments), dict(action.target or {})
    scope = ((edits.fields or {}) if edits else {}).get("scope") or arguments["scope"]
    if scope not in ("personal", "project"):
        raise unprocessable("`scope` is `personal` or `project`: nothing was created")
    project = None
    if scope == "project":
        project = await _writable(session, principal, organisation, target.get("project_id"))
        if project is None:
            raise forbidden("you may not write this project's skills: nothing was created")
    name = str(arguments["name"])
    if await _taken(session, principal, organisation, name, project):
        raise conflict(
            f"a skill `{name}` already exists: nothing was created", extra={"code": "skill_exists"}
        )
    skill, version = await publish(
        session,
        principal,
        organisation,
        scope=scope,
        project=project,
        files={"SKILL.md": str(arguments["skill_md"])},
    )
    _finish(
        record,
        action,
        principal,
        {
            "skill_id": skill.id,
            "name": name,
            "scope": scope,
            "project": project.slug if project else None,
            "version": version.version,
        },
    )
    where = f"the project `{project.slug}`" if project else "them alone"
    await _booked(
        session,
        record,
        action,
        principal,
        f"the skill `{name}` was kept for {where}.",
        scope=scope,
        version=version.version,
    )
    return action
