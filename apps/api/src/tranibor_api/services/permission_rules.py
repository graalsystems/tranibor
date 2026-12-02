# SPDX-License-Identifier: Apache-2.0
"""The permission rules of a run's three levels, and what they decide about a tool (S91-19, ADR 0257).

`tranibor_core.permissions.decide` is the one decision function; this module reads the levels (the
organisation's ceiling, the project's policy with the lists it compiles from, the agent version's
`permissions`) and the grants of the run, and answers for a tool the broker, the listing and the direct call
share. A grant of the run turns an `ask` into an `allow` and never a `deny`: it is intersected again at every
call, so a rule written after the grant still wins."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.permissions import Permissions
from tranibor_core.permissions import Call, Decision, Level, decide, levels_of

from ..db.models import Organization, Project, Run, RunCapabilityGrant
from .definitions import ceiling_of, effective_policy


def agent_permissions(spec: dict[str, Any] | None) -> Permissions | None:
    stored = (spec or {}).get("permissions")
    return Permissions.model_validate(stored) if stored else None


async def levels_for(session: AsyncSession, project: Project, spec: dict[str, Any] | None) -> list[Level]:
    ceiling = ceiling_of(await session.get(Organization, project.org_id))
    return levels_of(
        ceiling=ceiling.permissions if ceiling else None,
        policy=await effective_policy(session, project.id),
        agent=agent_permissions(spec),
    )


async def grants_of(session: AsyncSession, run: Run) -> set[tuple[str, str]]:
    rows = await session.execute(
        select(RunCapabilityGrant.kind, RunCapabilityGrant.name).where(RunCapabilityGrant.run_id == run.id)
    )
    return {(kind, name) for kind, name in rows.all()}


def tool_call(name: str, connector: tuple[str, str] | None, arguments: dict[str, Any] | None) -> Call:
    """A tool in the vocabulary of the rules: a connector's operation, a `<server>/<tool>` of a server, or a
    catalogue or extension tool (no server)."""
    if connector is not None:
        return Call("connector", connector[0], connector[1], arguments)
    server, slash, tool = name.partition("/")
    return Call("mcp", server, tool, arguments) if slash else Call("mcp", "", name, arguments)


def capability_of(call: Call) -> tuple[str, str]:
    """The `(kind, name)` a grant of this call carries (ADR 0256)."""
    if call.kind == "connector":
        return "operation", f"connector:{call.target}.{call.name}"
    return "tool", f"{call.target}/{call.name}" if call.target else call.name


def judged(call: Call, levels: list[Level], grants: set[tuple[str, str]]) -> Decision:
    """The decision for a call once the run's grants are read: a grant answers an `ask`, nothing answers a
    `deny`."""
    decision = decide(call, levels)
    if decision.effect == "ask" and capability_of(call) in grants:
        return Decision("allow", decision.rule, decision.level, decision.source, decision.trail)
    return decision
