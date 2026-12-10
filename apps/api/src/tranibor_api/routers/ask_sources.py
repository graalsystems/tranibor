# SPDX-License-Identifier: Apache-2.0
"""The MCP servers an administrator opens to Ask (S63-118, ADR 0277): the administrator's table and switch."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Request, Response, status

from ..deps import Db, Me
from ..errors import ApiError
from ..schemas.ask_sources import AskConnector, AskConnectorList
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
    org: str, name: Connector, session: Db, principal: Me, request: Request
) -> AskConnector:
    """Opens an MCP connector to Ask (idempotent): every member's discussion is offered its read operations,
    each calling as the person; answers the connector as the table shows it. 422 `not_offerable` otherwise."""
    require_connector_admin(principal, org)
    if await request.body():  # the override of ADR 0286 is declared, not served yet: refuse, never ignore
        raise ApiError(422, "Not served yet", "A body is not honoured yet (S63-131).")
    return await service.offer(session, principal, await organisation_by_slug(session, org), name)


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
