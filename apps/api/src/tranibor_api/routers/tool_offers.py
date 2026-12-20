# SPDX-License-Identifier: Apache-2.0
"""A tool is offered to groups, approved by an administrator and taken by members (ADR 0338 §1, S102-11).

The owner of an automation: `GET|POST /artifacts/{id}/offers`, `POST
/artifacts/{id}/offers/{offer_id}/withdraw`. The organisation's administrators (`tools:grant`): `GET
/orgs/{org}/tool-offers`, and `POST /orgs/{org}/tool-offers/{offer_id}/approve|refuse|revoke`. A member of a
named group: `GET /me/tool-offers`, `POST /me/tool-offers/{offer_id}/take`, and on their copy `POST
/artifacts/{id}/follow` (`services.tool_offers`).

The owner of a tool, or of a copy, whose discussion was erased or is no longer theirs: `POST
/artifacts/{id}/discussion`, a new discussion that carries it (ADR 0341 §4, S102-19,
`services.tool_discussion`).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, status

from ..deps import Db, Me
from ..errors import forbidden
from ..rbac import Permission
from ..schemas.tool_offers import (
    ArtifactOffers,
    ToolDiscussion,
    ToolFollow,
    ToolFollowed,
    ToolOffer,
    ToolOfferCreate,
    ToolOfferDecision,
    ToolOfferList,
    ToolTaken,
)
from ..services import tool_discussion
from ..services import tool_offers as service
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["assistants"])

OfferId = Annotated[str, Path(min_length=1, max_length=36)]


def _require_admin(principal: Me, org: str) -> None:
    if not principal.can(Permission.TOOLS_GRANT, org):
        raise forbidden(f"the tools offered in {org} are approved by its administrators")


@router.get("/artifacts/{id}/offers", response_model=ArtifactOffers, operation_id="listArtifactOffers")
async def list_artifact_offers(id: str, session: Db, principal: Me) -> ArtifactOffers:
    """The offers of an automation: those its owner made, with who took each and on which revision; for a copy
    a member took, the offer it follows and a newer approved one. Its owner only (404 otherwise)."""
    return await service.offers_of_artifact(session, principal, id)


@router.post(
    "/artifacts/{id}/offers",
    response_model=ToolOffer,
    status_code=status.HTTP_201_CREATED,
    operation_id="offerArtifactTool",
)
async def offer_artifact_tool(id: str, body: ToolOfferCreate, session: Db, principal: Me) -> ToolOffer:
    """The owner offers one revision of their automation to groups of the organisation, pending until an
    administrator approves it. Their session only."""
    return await service.offer(session, principal, id, body)


@router.post(
    "/artifacts/{id}/offers/{offer_id}/withdraw", response_model=ToolOffer, operation_id="withdrawToolOffer"
)
async def withdraw_tool_offer(id: str, offer_id: OfferId, session: Db, principal: Me) -> ToolOffer:
    """The owner withdraws an offer: nobody takes it any more, and the copies already taken keep running."""
    return await service.withdraw(session, principal, id, offer_id)


@router.post("/artifacts/{id}/follow", response_model=ToolFollowed, operation_id="followToolOffer")
async def follow_tool_offer(id: str, body: ToolFollow, session: Db, principal: Me) -> ToolFollowed:
    """The member moves their copy to a newer approved revision of the tool it was taken from."""
    return await service.follow(session, principal, id, body.offer_id)


@router.post(
    "/artifacts/{id}/discussion",
    response_model=ToolDiscussion,
    status_code=status.HTTP_201_CREATED,
    operation_id="startToolDiscussion",
)
async def start_tool_discussion(id: str, session: Db, principal: Me) -> ToolDiscussion:
    """The owner of a tool whose discussion was erased or is no longer theirs opens a new one: the tool moves
    to it, seeded with its recipe, and a make there writes its next version. Their session only."""
    return await tool_discussion.start(session, principal, id)


@router.get("/orgs/{org}/tool-offers", response_model=ToolOfferList, operation_id="listToolOffers")
async def list_tool_offers(org: str, session: Db, principal: Me) -> ToolOfferList:
    """Administrators only: every offer of the organisation, pending first, with its script, tools, form."""
    _require_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.admin_list(session, organisation, can_decide=True)


@router.post(
    "/orgs/{org}/tool-offers/{offer_id}/approve", response_model=ToolOffer, operation_id="approveToolOffer"
)
async def approve_tool_offer(
    org: str, offer_id: OfferId, body: ToolOfferDecision, session: Db, principal: Me
) -> ToolOffer:
    """Approves a pending offer for the digest of the script the administrator read."""
    _require_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.approve(session, principal, organisation, offer_id, body.script_digest)


@router.post(
    "/orgs/{org}/tool-offers/{offer_id}/refuse", response_model=ToolOffer, operation_id="refuseToolOffer"
)
async def refuse_tool_offer(
    org: str, offer_id: OfferId, body: ToolOfferDecision, session: Db, principal: Me
) -> ToolOffer:
    """Refuses a pending offer, saying why."""
    _require_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.refuse(session, principal, organisation, offer_id, body.reason)


@router.post(
    "/orgs/{org}/tool-offers/{offer_id}/revoke", response_model=ToolOffer, operation_id="revokeToolOffer"
)
async def revoke_tool_offer(
    org: str, offer_id: OfferId, body: ToolOfferDecision, session: Db, principal: Me
) -> ToolOffer:
    """Revokes an approval: every copy's schedule stops, its owner told why, and its runs are refused."""
    _require_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.revoke(session, principal, organisation, offer_id, body.reason)


@router.get("/me/tool-offers", response_model=ToolOfferList, operation_id="listToolsOfferedToMe")
async def list_tools_offered_to_me(session: Db, principal: Me) -> ToolOfferList:
    """The approved offers that name one of the caller's groups: the tools offered to them."""
    return await service.offered_to_me(session, principal)


@router.post(
    "/me/tool-offers/{offer_id}/take",
    response_model=ToolTaken,
    status_code=status.HTTP_201_CREATED,
    operation_id="takeToolOffer",
)
async def take_tool_offer(offer_id: OfferId, session: Db, principal: Me) -> ToolTaken:
    """The member takes an approved offer: an automation of their own, with the offer's values and no
    schedule."""
    return await service.take(session, principal, offer_id)
