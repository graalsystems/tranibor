# SPDX-License-Identifier: Apache-2.0
"""A personal agent's promotion, asked for by its owner and decided by whoever it needs (S105-17, ADR 0348
§13), and who read it, for its owner (S105-21)."""

from __future__ import annotations

from typing import Literal

from ...deps import Db, Me
from ...schemas import (
    AgentDto,
    AgentPromotionAsk,
    AgentPromotionRefusal,
    AgentPromotionRequestDto,
    AgentPromotionRequestList,
    AgentReadList,
)
from ...services import agent_promotions, agent_reads
from ...services.agent_access import load_visible_agent, require_agent_reader
from ...services.agent_views import agent_dto
from ...services.organisations import organisation_by_slug
from ._router import Slug, router


@router.post(
    "/orgs/{org}/agents/{slug}/promotion-requests",
    response_model=AgentPromotionRequestDto,
    status_code=201,
    operation_id="askAgentPromotion",
)
async def ask_agent_promotion(
    org: str, slug: Slug, body: AgentPromotionAsk, session: Db, principal: Me
) -> AgentPromotionRequestDto:
    """The owner of a personal agent asks for it to go to the organisation or to a project, for its latest
    version. Whoever decides it reads the agent while it is pending (ADR 0348 §13)."""
    organisation, agent, _ = await load_visible_agent(session, principal, org, slug)
    request = await agent_promotions.ask(session, principal, organisation, agent, body)
    return await agent_promotions.request_dto(session, request)


@router.get(
    "/orgs/{org}/agent-promotion-requests",
    response_model=AgentPromotionRequestList,
    operation_id="listAgentPromotionRequests",
)
async def list_agent_promotion_requests(
    org: str,
    session: Db,
    principal: Me,
    status: Literal["pending", "accepted", "refused", "withdrawn"] | None = None,
) -> AgentPromotionRequestList:
    """The promotions the caller asked for, decided, or decides now, newest first."""
    require_agent_reader(principal, org)
    organisation = await organisation_by_slug(session, org)
    rows = await agent_promotions.visible_requests(session, principal, organisation, status=status)
    return AgentPromotionRequestList(items=[await agent_promotions.request_dto(session, row) for row in rows])


@router.post(
    "/orgs/{org}/agent-promotion-requests/{request_id}/accept",
    response_model=AgentDto,
    operation_id="acceptAgentPromotion",
)
async def accept_agent_promotion(org: str, request_id: str, session: Db, principal: Me) -> AgentDto:
    """Moves the agent where its owner asked; refused once it has a newer version than the one asked for."""
    require_agent_reader(principal, org)
    organisation = await organisation_by_slug(session, org)
    _, agent = await agent_promotions.accept(session, principal, organisation, request_id)
    return await agent_dto(session, agent, principal, org)


@router.post(
    "/orgs/{org}/agent-promotion-requests/{request_id}/refuse",
    response_model=AgentPromotionRequestDto,
    operation_id="refuseAgentPromotion",
)
async def refuse_agent_promotion(
    org: str, request_id: str, body: AgentPromotionRefusal, session: Db, principal: Me
) -> AgentPromotionRequestDto:
    """Refuses the promotion and says why to the agent's owner."""
    require_agent_reader(principal, org)
    organisation = await organisation_by_slug(session, org)
    request = await agent_promotions.refuse(session, principal, organisation, request_id, body.reason)
    return await agent_promotions.request_dto(session, request)


@router.post(
    "/orgs/{org}/agent-promotion-requests/{request_id}/withdraw",
    response_model=AgentPromotionRequestDto,
    operation_id="withdrawAgentPromotion",
)
async def withdraw_agent_promotion(
    org: str, request_id: str, session: Db, principal: Me
) -> AgentPromotionRequestDto:
    """The owner takes their request back."""
    require_agent_reader(principal, org)
    organisation = await organisation_by_slug(session, org)
    request = await agent_promotions.withdraw(session, principal, organisation, request_id)
    return await agent_promotions.request_dto(session, request)


@router.get(
    "/orgs/{org}/agents/{slug}/reads",
    response_model=AgentReadList,
    operation_id="listAgentReads",
)
async def list_agent_reads(org: str, slug: Slug, session: Db, principal: Me) -> AgentReadList:
    """Who read the caller's own agent, when and what: its owner alone, newest first (S105-21, ADR 0348 §13).
    Reading this list is not itself a read of the agent: it writes nothing."""
    _, agent, subject = await load_visible_agent(session, principal, org, slug)
    return await agent_reads.reads_of(session, principal, agent, subject)
