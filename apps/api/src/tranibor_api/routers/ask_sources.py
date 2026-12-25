# SPDX-License-Identifier: Apache-2.0
"""The MCP servers an administrator opens to Ask (S63-118, ADR 0277): the administrator's table and switch."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from ..deps import Db, Me
from ..schemas.ask_sources import (
    AskConnector,
    AskConnectorList,
    AskConnectorOffer,
    AskConnectorScheduledReads,
)
from ..services import ask_sources as service
from ..services.org_connector_access import require_connector_admin
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["assistants"])

Connector = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{1,62}$")]


@router.get("/orgs/{org}/ask/connectors", response_model=AskConnectorList, operation_id="listAskConnectors")
async def list_ask_connectors(org: str, session: Db, principal: Me) -> AskConnectorList:
    """Administrators only: every connector, whether Ask is offered it, as whom, what is left out."""
    require_connector_admin(principal, org)
    return await service.admin_view(session, principal, await organisation_by_slug(session, org))


@router.put(
    "/orgs/{org}/ask/connectors/{name}", response_model=AskConnector, operation_id="offerAskConnector"
)
async def offer_ask_connector(
    org: str, name: Connector, session: Db, principal: Me, body: AskConnectorOffer | None = None
) -> AskConnector:
    """Opens an MCP connector to Ask (idempotent): every member's discussion is offered its operations, each
    calling as the person; answers the connector as the table shows it. 422 `not_offerable` for a connector
    that cannot call as the person. When it goes from closed to open its server is first asked (ADR 0286):
    422 `identity_not_enforced` if it lists its tools to a caller it cannot identify, unless the body accepts
    it with a `reason`; 502 `probe_failed` when it cannot be asked."""
    require_connector_admin(principal, org)
    return await service.offer(session, principal, await organisation_by_slug(session, org), name, body)


@router.put(
    "/orgs/{org}/ask/connectors/{name}/scheduled-reads",
    response_model=AskConnector,
    operation_id="setAskConnectorScheduledReads",
)
async def set_ask_connector_scheduled_reads(
    org: str, name: Connector, body: AskConnectorScheduledReads, session: Db, principal: Me
) -> AskConnector:
    """Whether members' scheduled automations may read this connector in their owner's name (idempotent, ADR
    0356 §2). Ask, runs by hand and a grant of the connector's own identity are untouched."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.set_scheduled_reads(session, principal, organisation, name, body.allowed)


@router.delete(
    "/orgs/{org}/ask/connectors/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="withdrawAskConnector",
)
async def withdraw_ask_connector(org: str, name: Connector, session: Db, principal: Me) -> Response:
    """Closes it to Ask again (idempotent)."""
    require_connector_admin(principal, org)
    await service.withdraw(session, principal, await organisation_by_slug(session, org), name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
