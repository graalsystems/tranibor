# SPDX-License-Identifier: Apache-2.0
"""The restriction a discussion keeps from the door that opened it (S63-48, ADR 0235).

A person who asks the assistant through the MCP door with a token bound to one project, or a token without
`mcp:write`, must not get more out of the assistant than the token gives. The assistant's platform tools act
as the person, so the discussion keeps what the token was (`agent_sessions.origin`, set when `ask_assistant`
opens it, never given by a caller, never shown) and every tool reads the person through it:

- `project_id`: the discussion's platform readers and proposals see that project and no other, with the
  person's best role there (their organisation role carries no further than that project);
- `writes` false: no tool that proposes a change on the platform is offered (`conversation_extras`).

A console discussion has no origin: the person's rights are its only fence.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role

from ..db.models import AgentSessionRecord, Organization, Project
from ..rbac import Principal, rank_of
from .spaces import is_space, owner_of


def origin_of(bound_project_id: str | None, scopes: frozenset[str] | set[str]) -> dict[str, Any] | None:
    """What a token with this project binding and these scopes leaves on the discussions it opens; `None`
    for a token that is neither bound nor read-only."""
    writes = "mcp:write" in scopes
    if bound_project_id is None and writes:
        return None
    return {"project_id": bound_project_id, "writes": writes}


def writes_allowed(record: AgentSessionRecord) -> bool:
    """Whether the door that opened the discussion could write: a missing origin is the console's."""
    return bool((record.origin or {}).get("writes", True))


def bound_project_id(record: AgentSessionRecord) -> str | None:
    value = (record.origin or {}).get("project_id")
    return value if isinstance(value, str) and value else None


async def narrowed(session: AsyncSession, person: Principal, record: AgentSessionRecord) -> Principal | None:
    """`person` as the discussion's origin lets them act: unchanged without a project binding; otherwise
    holding only a role in the bound project (the better of their organisation's and their own there). `None`
    when the bound project is gone or is not in the discussion's organisation: nothing is readable."""
    project_id = bound_project_id(record)
    if project_id is None:
        return person
    project = await session.get(Project, project_id)
    organisation = await session.get(Organization, record.org_id)
    if project is None or organisation is None or project.org_id != record.org_id:
        return None
    if is_space(project):
        # Bound to a space: its owner keeps their role there and no other; nobody else has one (ADR 0348 §4).
        if owner_of(project) != person.user_id:
            return None
        return replace(person, org_roles={}, project_roles={}, spaces={organisation.slug: project.slug})
    key = f"{organisation.slug}/{project.slug}"
    org_role = person.org_roles.get(organisation.slug)
    if key in person.confidential and org_role is not Role.ORG_ADMIN:
        org_role = None  # a confidential project: the project's role alone (ADR 0372 §2)
    # `role_for` is None on a confidential project without a role of its own, so the organisation's cannot
    # become a project's.
    best = (
        None
        if person.role_for(organisation.slug, project.slug) is None
        else max((org_role, person.project_roles.get(key)), key=rank_of)
    )
    if best is None:
        return None
    return replace(
        person, org_roles={}, project_roles={f"{organisation.slug}/{project.slug}": best}, spaces={}
    )
