# SPDX-License-Identifier: Apache-2.0
"""A member asks an administrator for an MCP server or a plugin (ADR 0267), as for a host (ADR 0066).

Only an administrator installs a server (ADR 0074). A member who wants one asks: the request waits in the
inbox of those who can install, who approve it (the install drawer opens ready to fill) or refuse it. The
request carries no secret and installs nothing; the install stays the one door connectors already use. A
request for a plugin (S100-12) closes when the plugin is installed (`mcp_requests.plugin_installed`)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, status
from sqlalchemy import select
from tranibor_core import mcp_catalogue as catalogue
from tranibor_core import utcnow
from tranibor_core.catalogues import CatalogueError

from ..audit import record
from ..config import get_settings
from ..db.models import McpServerRequest
from ..decision_session import require_person_session
from ..deps import Db, Me, Pagination
from ..errors import ApiError, conflict, forbidden, not_found, unprocessable
from ..keyset import keyset_page
from ..rbac import Permission
from ..schemas.mcp_requests import McpRequest, McpRequestCreate, McpRequestDecision, McpRequestPage
from ..services import mcp_requests as service
from ..services.catalogue_rights import CatalogueAction, decide
from ..services.organisations import organisation_by_slug
from ..services.plugin_files import installed_row
from ..services.plugin_offers import offered_plugins

router = APIRouter(tags=["connectors"])

RequestId = Annotated[str, Path(min_length=1, max_length=64)]


def _may_decide(principal: Me, org: str) -> bool:
    return decide(principal, org, CatalogueAction.INSTALL).allowed


@router.post(
    "/orgs/{org}/mcp-requests",
    response_model=McpRequest,
    status_code=status.HTTP_201_CREATED,
    operation_id="requestMcpServer",
)
async def request_mcp_server(org: str, body: McpRequestCreate, session: Db, principal: Me) -> McpRequest:
    """A member asks for a server of the library, for an address it does not list, or for a plugin one of the
    sources offers. Asking again for the same one answers with the request already waiting. At most 20 open
    requests per person. Audited."""
    seeing = decide(principal, org, CatalogueAction.SEE)
    if not seeing.allowed:
        raise forbidden(seeing.reason or "refused")
    if _may_decide(principal, org):
        raise conflict(f"you install servers and plugins in {org} yourself: nothing to request")
    organisation = await organisation_by_slug(session, org)
    entry_id = url = None
    if body.plugin is not None:
        if await installed_row(session, organisation.id, body.plugin) is not None:
            raise conflict(f"`{body.plugin}` is already installed in {org}")
        offer = (await offered_plugins()).get(body.plugin)
        if offer is None:
            raise not_found("plugin", body.plugin)
        if not offer.admissible:
            raise conflict(f"no version of `{body.plugin}` runs on this version of the platform")
        target, title = service.target_of_plugin(body.plugin), body.plugin
    elif body.entry_id is not None:
        try:
            entry = catalogue.load_with_site(get_settings().mcp_catalogue_extra or None).by_id(body.entry_id)
        except CatalogueError as refusal:
            raise unprocessable(f"the site MCP catalogue is invalid: {refusal}") from refusal
        if entry is None:
            raise not_found("MCP server", body.entry_id)
        if body.entry_id in await service.installed_entry_ids(session, organisation.id):
            raise conflict(f"`{body.entry_id}` is already installed in {org}")
        target, title, entry_id = service.target_of_entry(entry.id), entry.title, entry.id
    else:
        assert body.url is not None
        host = body.url.removeprefix("https://").split("/", maxsplit=1)[0]
        target, title, url = service.target_of_url(body.url), host, body.url
    waiting = await service.open_request(session, organisation.id, target)
    if waiting is not None:
        return service.dto(waiting)
    if await service.count_open(session, organisation.id, principal.email) >= service.MAX_OPEN_REQUESTS:
        raise ApiError(
            429,
            "Too many requests",
            f"you already have {service.MAX_OPEN_REQUESTS} requests waiting: wait for a decision",
        )
    row = McpServerRequest(
        org_id=organisation.id,
        target=target,
        entry_id=entry_id,
        url=url,
        title=title,
        status="requested",
        reason=body.reason,
        requested_by=principal.email,
        requested_at=utcnow(),
    )
    session.add(row)
    await session.flush()
    await record(
        session,
        principal,
        "mcp.request.create",
        org_id=organisation.id,
        target_type="mcp_request",
        target_id=row.id,
        entry_id=entry_id,
        url=url,
        reason=row.reason,
        **({"plugin": body.plugin} if body.plugin else {}),
    )
    return service.dto(row)


@router.get("/orgs/{org}/mcp-requests", response_model=McpRequestPage, operation_id="listMcpRequests")
async def list_mcp_requests(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    state: Annotated[Literal["requested", "approved", "refused", "all"], Query(alias="status")] = "requested",
) -> McpRequestPage:
    """The requests, newest first: an administrator reads every one, a member their own."""
    seeing = decide(principal, org, CatalogueAction.SEE)
    if not seeing.allowed:
        raise forbidden(seeing.reason or "refused")
    organisation = await organisation_by_slug(session, org)
    deciding = _may_decide(principal, org)
    query = select(McpServerRequest).where(McpServerRequest.org_id == organisation.id)
    if state != "all":
        query = query.where(McpServerRequest.status == state)
    if not deciding:
        query = query.where(McpServerRequest.requested_by == principal.email)
    rows, meta = await keyset_page(
        session, query, sort=McpServerRequest.requested_at, tiebreak=McpServerRequest.id, page=page
    )
    return McpRequestPage(items=[service.dto(r) for r in rows], meta=meta, can_decide=deciding)


async def _decision(
    org: str,
    request_id: str,
    body: McpRequestDecision,
    session: Db,
    principal: Me,
    *,
    approve: bool,
) -> McpRequest:
    verb = "approving" if approve else "refusing"
    require_person_session(principal, f"{verb} a request for an MCP server or a plugin")
    if not principal.can(Permission.TOOLS_GRANT, org):
        raise forbidden(f"the requests for MCP servers and plugins of {org} are decided by its administrator")
    organisation = await organisation_by_slug(session, org)
    row = (
        await session.execute(
            select(McpServerRequest).where(
                McpServerRequest.org_id == organisation.id, McpServerRequest.id == request_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("MCP request", request_id)
    if row.status != "requested":
        raise conflict(f"the request is already {row.status}")
    row.status = "approved" if approve else "refused"
    row.decided_by = principal.email
    row.decided_at = utcnow()
    row.decision_note = body.note
    row.connector = body.connector if approve else None
    await session.flush()
    await record(
        session,
        principal,
        "mcp.request.approve" if approve else "mcp.request.refuse",
        org_id=organisation.id,
        target_type="mcp_request",
        target_id=row.id,
        entry_id=row.entry_id,
        url=row.url,
        connector=row.connector,
        note=body.note,
        **({"plugin": row.plugin} if row.plugin else {}),
    )
    return service.dto(row)


@router.post(
    "/orgs/{org}/mcp-requests/{request_id}/approve",
    response_model=McpRequest,
    operation_id="approveMcpRequest",
)
async def approve_mcp_request(
    org: str, request_id: RequestId, session: Db, principal: Me, body: McpRequestDecision | None = None
) -> McpRequest:
    return await _decision(org, request_id, body or McpRequestDecision(), session, principal, approve=True)


@router.post(
    "/orgs/{org}/mcp-requests/{request_id}/refuse",
    response_model=McpRequest,
    operation_id="refuseMcpRequest",
)
async def refuse_mcp_request(
    org: str, request_id: RequestId, session: Db, principal: Me, body: McpRequestDecision | None = None
) -> McpRequest:
    return await _decision(org, request_id, body or McpRequestDecision(), session, principal, approve=False)
