# SPDX-License-Identifier: Apache-2.0
"""The person's own sessions in an app: `endMyAppSession` and `signOutOfApp` (S112-22), and `readMyAppAccount`
(S112-45).

Both ending gestures see the sessions of this person in this installation and no other: a link the partner
made can open an app as somebody who has other apps and a console, and it ends none of those."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import delete

from ... import audit
from ...app_sessions import AppContext, AppCtx, LeavingAppCtx
from ...browser_sessions import APP_KIND, end_session
from ...db.models import AppDevice, UserSession
from ...decision_session import APP_CREDENTIAL
from ...deps import Config, Db
from ...doors import clear_app_cookie
from ...errors import not_found
from ...services.apps import account

router = APIRouter(tags=["apps"])


class AppAccountSession(BaseModel):
    id: str
    current: bool
    name: str | None = None
    opened_at: datetime
    last_seen_at: datetime | None = None


class AppAccountPartner(BaseModel):
    name: str
    people: list[str]


class AppAccountPerson(BaseModel):
    name: str
    role: str
    since: datetime
    until: datetime | None = None


class AppAccountCopy(BaseModel):
    name: str
    at: datetime


class MyAppAccount(BaseModel):
    email: str
    display_name: str | None = None
    role: str
    sessions: list[AppAccountSession]
    partner: AppAccountPartner
    others: list[AppAccountPerson]
    #: Who asked for an export of this customer's data, the last ones first.
    copies: list[AppAccountCopy]
    attribution: str | None = None


@router.get("/me/apps/{org}/{app}/account", response_model=MyAppAccount, operation_id="readMyAppAccount")
async def read_my_app_account(ctx: AppCtx, session: Db) -> MyAppAccount:
    """Who the caller is in this app, their sessions, and who can read this customer's data."""
    return MyAppAccount(**await account.read(session, ctx))


async def _end(session: Db, ctx: AppContext, sid: str, action: str) -> None:
    """End the session `sid` of this person in this installation, its device and its notifications with it;
    404 for any other."""
    row = await session.get(UserSession, sid)
    if (
        row is None
        or row.user_id != ctx.principal.user_id
        or row.kind != APP_KIND
        or row.app_installation_id != ctx.installation.id
        or not await end_session(session, ctx.principal.user_id, sid)
    ):
        raise not_found("Session", sid)
    await session.execute(delete(AppDevice).where(AppDevice.session_id == sid))
    await audit.record(
        session,
        ctx.principal,
        action,
        org_id=ctx.installation.org_id,
        target_type="session",
        target_id=sid,
    )


def _signed_out(request: Request, settings: Config, ctx: AppContext) -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_app_cookie(response, request, settings, org=ctx.org_slug, app=ctx.installation.slug)
    return response


@router.delete(
    "/me/apps/{org}/{app}/sessions/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="endMyAppSession",
)
async def end_my_app_session(
    id: str, request: Request, ctx: LeavingAppCtx, session: Db, settings: Config
) -> Response:
    """End one of the caller's sessions of this app: its cookie is refused from its next request."""
    await _end(session, ctx, id, "app.session.end")
    if id == ctx.principal.session_id:
        return _signed_out(request, settings, ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/me/apps/{org}/{app}/sign-out", status_code=status.HTTP_204_NO_CONTENT, operation_id="signOutOfApp"
)
async def sign_out_of_app(request: Request, ctx: LeavingAppCtx, session: Db, settings: Config) -> Response:
    """End the app session this request came with. A console's cookie is no session of the app: 404."""
    sid = ctx.principal.session_id or ""
    if ctx.principal.credential != APP_CREDENTIAL:
        raise not_found("Session", sid)
    await _end(session, ctx, sid, "app.sign_out")
    return _signed_out(request, settings, ctx)
