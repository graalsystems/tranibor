# SPDX-License-Identifier: Apache-2.0
"""A person's own code sessions (ADR 0344, S104-02): `/me/code-sessions`.

Opened from the person's own session, on a project where they hold `item:control`; theirs alone to read,
beat and close. Every route answers 404 while `TRANIBOR_CODE_SESSIONS` is off."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, status

from ..deps import Db, Me, Pagination
from ..errors import not_found
from ..schemas.code_sessions import (
    CodeSessionBeat,
    CodeSessionClose,
    CodeSessionClosed,
    CodeSessionDto,
    CodeSessionOpen,
    CodeSessionOpened,
    CodeSessionPage,
    CodeSessionStatus,
)
from ..services import code_sessions as service
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["code-sessions"])

Org = Annotated[str, Query(min_length=1, max_length=63)]


@router.post(
    "/me/code-sessions",
    response_model=CodeSessionOpened,
    status_code=status.HTTP_201_CREATED,
    operation_id="openMyCodeSession",
)
async def open_my_code_session(
    body: CodeSessionOpen, org: Org, session: Db, principal: Me
) -> CodeSessionOpened:
    """Open a code session; the model key and the MCP token are in this answer and nowhere else."""
    service.require_served()
    if not service.member_of(principal, org):
        raise not_found("Organisation", org)
    return await service.open_session(session, principal, await organisation_by_slug(session, org), body)


@router.get("/me/code-sessions", response_model=CodeSessionPage, operation_id="listMyCodeSessions")
async def list_my_code_sessions(
    org: Org,
    session: Db,
    principal: Me,
    page: Pagination,
    status: Annotated[CodeSessionStatus | None, Query()] = None,
) -> CodeSessionPage:
    service.require_served()
    if not service.member_of(principal, org):
        raise not_found("Organisation", org)
    organisation = await organisation_by_slug(session, org)
    return await service.list_mine(session, principal, organisation, page, status)


@router.get("/me/code-sessions/{session_id}", response_model=CodeSessionDto, operation_id="getMyCodeSession")
async def get_my_code_session(session_id: str, session: Db, principal: Me) -> CodeSessionDto:
    service.require_served()
    return await service.get_mine(session, principal, session_id)


@router.post(
    "/me/code-sessions/{session_id}/heartbeat",
    response_model=CodeSessionBeat,
    operation_id="beatMyCodeSession",
)
async def beat_my_code_session(session_id: str, session: Db, principal: Me) -> CodeSessionBeat:
    service.require_served()
    return await service.beat(session, principal, session_id)


@router.post(
    "/me/code-sessions/{session_id}/close",
    response_model=CodeSessionClosed,
    operation_id="closeMyCodeSession",
)
async def close_my_code_session(
    session_id: str, body: CodeSessionClose, session: Db, principal: Me
) -> CodeSessionClosed:
    service.require_served()
    return await service.close(session, principal, session_id, body)
