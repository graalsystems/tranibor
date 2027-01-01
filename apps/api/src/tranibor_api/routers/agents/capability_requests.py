# SPDX-License-Identifier: Apache-2.0
"""What an agent asked for, and *Add it to the agent* (S91-24, ADR 0256 §5, §7)."""

from __future__ import annotations

from ...audit import record
from ...deps import Db, Me
from ...errors import conflict, unprocessable
from ...schemas import AgentSpec, AgentVersionDto
from ...schemas.capability_requests import CapabilitiesAsked, CapabilityProposal
from ...services.agent_access import load_visible_agent, require_read
from ...services.agent_views import agent_version_dto, agent_versions
from ...services.capability_proposals import (
    CannotAdd,
    ceiling_refusal,
    group,
    message_for,
    needs_of,
    requests_of,
    with_capability,
)
from ...services.hosted_builds import builds_for
from ._router import Slug, router
from .versions import _append_version


@router.get(
    "/orgs/{org}/agents/{slug}/capability-requests",
    response_model=CapabilitiesAsked,
    operation_id="listAgentCapabilityRequests",
)
async def list_capability_requests(org: str, slug: Slug, session: Db, principal: Me) -> CapabilitiesAsked:
    """What the runs of the agent asked for, once per capability: how many runs, the answer, who gave it, the
    reason it was refused, and the version proposed for it."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    await require_read(session, principal, org, agent, subject, read="capability_requests")
    asked = await requests_of(session, organisation.id, agent.slug)
    items = group(asked)
    await needs_of(session, organisation.id, items, asked)
    return CapabilitiesAsked(items=items)


@router.post(
    "/orgs/{org}/agents/{slug}/capability-requests/propose",
    response_model=AgentVersionDto,
    status_code=201,
    operation_id="proposeAgentCapability",
)
async def propose_capability(
    org: str, slug: Slug, body: CapabilityProposal, session: Db, principal: Me
) -> AgentVersionDto:
    """*Add it to the agent*: the latest version plus the granted capability, saved as the next version and
    not released (ADR 0071's gates apply when a person releases it). Only a capability a person or a threshold
    granted to one of its runs; nothing else in the version changes."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    rows = [
        r
        for r in await requests_of(session, organisation.id, agent.slug)
        if (r.payload or {}).get("kind") == body.kind and (r.payload or {}).get("name") == body.name
    ]
    granted = [r for r in rows if r.decided_at is not None and (r.decision or {}).get("approved")]
    if not granted:
        raise unprocessable("no run of this agent was granted this capability: there is nothing to add")
    if (why := ceiling_refusal(organisation, body.kind, body.name)) is not None:
        raise unprocessable(why)
    if any((r.payload or {}).get("proposed_version") for r in rows):
        raise conflict(
            "this capability is already proposed for the agent", extra={"code": "already_proposed"}
        )
    versions = await agent_versions(session, agent)
    if not versions:
        raise unprocessable("the agent has no version to revise")
    latest = versions[0]
    if body.base_version is not None and body.base_version != latest.version:
        raise conflict(
            f"v{latest.version} of `{agent.slug}` was published since you started from v{body.base_version}",
            extra={"code": "stale_base", "latest_version": latest.version},
        )
    source = granted[-1]
    try:
        spec = with_capability(
            AgentSpec.model_validate(latest.spec),
            body.kind,
            body.name,
            (source.payload or {}).get("arguments"),
        )
    except CannotAdd as error:
        raise unprocessable(str(error)) from error
    row = await _append_version(
        session, principal, org, organisation, agent, subject, spec, message=message_for(source), hold=True
    )
    for item in rows:
        item.payload = {**(item.payload or {}), "proposed_version": row.version}
    await record(
        session,
        principal,
        "agent.version.proposed",
        org_id=organisation.id,
        target_type="agent",
        target_id=agent.id,
        version=row.version,
        request_id=source.id,
        kind=body.kind,
        name=body.name,
    )
    return agent_version_dto(row, agent, builds=await builds_for(session, agent.org_id, [row.spec]))
