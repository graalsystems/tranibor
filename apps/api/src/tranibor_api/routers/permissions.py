# SPDX-License-Identifier: Apache-2.0
"""Try a call against the permission rules (S91-25, ADR 0257 §9).

The same function a run uses (`tranibor_core.permissions.decide`) over the same levels, so the answer is the
one a run would get. It executes nothing and writes nothing."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select
from tranibor_core.permissions import Call, decide

from ..db.models import AgentVersion
from ..deps import Db, Me
from ..errors import not_found
from ..rbac import Permission
from ..schemas.permissions import LevelVerdict, TryAnswer, TryRequest
from ..services.agent_access import load_visible_agent, project_in_org, require_read
from ..services.agent_reach import version_of_project
from ..services.organisations import organisation_by_slug
from ..services.permission_rules import levels_for

router = APIRouter(tags=["permissions"])


@router.post("/orgs/{org}/permissions/try", response_model=TryAnswer, operation_id="tryPermissionCall")
async def try_a_call(org: str, body: TryRequest, session: Db, principal: Me) -> TryAnswer:
    """What the rules say of one call: allow, ask or deny, the rule and the level that decided, and what each
    level said. For whoever may read the project; the agent's own rules count when an agent is named."""
    organisation = await organisation_by_slug(session, org)
    project = await project_in_org(session, organisation, body.project)
    if not principal.can(Permission.PROJECT_READ, org, project.slug):
        raise not_found("Project", f"{org}/{body.project}")
    spec = None
    if body.agent is not None:
        _, agent, subject = await load_visible_agent(session, principal, org, body.agent)
        await require_read(session, principal, org, agent, subject, read="permission_trial")
        number = (
            body.version if body.version is not None else await version_of_project(session, agent, project)
        )
        spec = (
            await session.execute(
                select(AgentVersion.spec).where(
                    AgentVersion.agent_id == agent.id, AgentVersion.version == number
                )
            )
        ).scalar_one_or_none()
        if spec is None:
            raise not_found("Agent version", f"{body.agent}@{number}")
    call = Call(body.call.kind, body.call.target, body.call.name, body.call.arguments)
    decision = decide(call, await levels_for(session, project, spec))
    return TryAnswer(
        effect=decision.effect,
        rule=decision.rule,
        level=decision.level,
        source=decision.source,
        trail=[LevelVerdict(level=lv, effect=effect, rule=rule) for lv, effect, rule in decision.trail],
        sentence=decision.sentence(),
    )
