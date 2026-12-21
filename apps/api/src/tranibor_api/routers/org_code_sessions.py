# SPDX-License-Identifier: Apache-2.0
"""The organisation's code sessions, for the people who govern them (ADR 0344 §6, S104-02):
`/orgs/{org}/code-sessions`. Metadata only, never a key or a token."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from ..deps import Db, Me, Pagination
from ..schemas.code_sessions import CodeSessionDto, CodeSessionPage, CodeSessionRevoke, CodeSessionStatus
from ..services import code_sessions as service
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["code-sessions"])


@router.get("/orgs/{org}/code-sessions", response_model=CodeSessionPage, operation_id="listOrgCodeSessions")
async def list_org_code_sessions(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    project: Annotated[str | None, Query(max_length=120)] = None,
    person: Annotated[str | None, Query(max_length=320)] = None,
    status: Annotated[CodeSessionStatus | None, Query()] = None,
) -> CodeSessionPage:
    service.require_served()
    organisation = await organisation_by_slug(session, org)
    return await service.list_org(
        session, principal, organisation, page, project=project, person=person, status=status
    )


@router.post(
    "/orgs/{org}/code-sessions/{session_id}/revoke",
    response_model=CodeSessionDto,
    operation_id="revokeCodeSession",
)
async def revoke_code_session(
    org: str, session_id: str, body: CodeSessionRevoke, session: Db, principal: Me
) -> CodeSessionDto:
    service.require_served()
    organisation = await organisation_by_slug(session, org)
    return await service.revoke(session, principal, organisation, session_id, body.reason)
