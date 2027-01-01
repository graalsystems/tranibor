# SPDX-License-Identifier: Apache-2.0
"""What is asked before there is a session, under `/public/apps/{org}/{app}` (S112-23): `readPublicApp`,
`readAppManifest`, `readAppIcon`, `joinApp`, `askAppSignInCode`, `signInToApp`.

No route here depends on a sign-in, and nothing that includes this router may add one. The three `POST`s have
a limiter of their own (`rate_limit.py`); they take JSON only, so no form of another site sends one."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from ...deps import Config, PlatformDb
from ...doors import set_app_cookie
from ...errors import not_found
from ...services.apps import manifest, sign_in
from ...tenant_host import has_host_resolver, resolve_host


async def _of_this_host(request: Request, org: str, session: PlatformDb) -> None:
    """On a host an organisation owns (ADR 0175), only its own apps answer: its name is not lent to another's
    sign-in. The host is client-controlled, which is harmless: another one opens nothing more."""
    if not has_host_resolver():
        return
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    owner = await resolve_host(session, host)
    if owner is not None and owner != org:
        raise not_found("App", f"{org}/{request.path_params['app']}")


router = APIRouter(tags=["apps"], dependencies=[Depends(_of_this_host)])

_DAY = 86_400


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AppJoin(_Body):
    token: str = Field(min_length=20, max_length=200)
    client: Literal["browser", "phone"] = "browser"
    device_name: str | None = Field(default=None, max_length=80)


class AppCodeRequest(_Body):
    email: str = Field(max_length=254)


class AppSignIn(_Body):
    email: str = Field(max_length=254)
    code: str = Field(pattern=r"^[0-9]{6}$")
    client: Literal["browser", "phone"] = "browser"
    device_name: str | None = Field(default=None, max_length=80)


class AppLook(BaseModel):
    colour: str | None = None
    logo: str | None = None


class PublicAppPhone(BaseModel):
    """The phone application this deployment offers (S112-57)."""

    url: str
    sha256: str
    version: str


class PublicApp(BaseModel):
    name: str
    customer: str
    partner: str
    look: AppLook
    language: Literal["en", "fr"]
    #: Absent: this deployment offers none.
    phone: PublicAppPhone | None = Field(default=None, exclude_if=lambda value: value is None)


class MyAppEntry(BaseModel):
    org: str
    slug: str
    name: str
    customer: str
    look: AppLook


class AppSignedIn(BaseModel):
    app: MyAppEntry
    credential: str | None = None


async def _open_app(session: PlatformDb, org: str, app: str) -> manifest.OpenApp:
    found = await manifest.open_app(session, org, app)
    if found is None:
        raise not_found("App", f"{org}/{app}")
    return found


@router.get("/public/apps/{org}/{app}", response_model=PublicApp, operation_id="readPublicApp")
async def read_public_app(org: str, app: str, session: PlatformDb, settings: Config) -> PublicApp:
    found = await _open_app(session, org, app)
    return PublicApp(
        name=found.name,
        customer=found.installation.customer,
        partner=found.organisation.name,
        look=AppLook(**found.look),
        language="fr" if found.installation.language == "fr" else "en",
        phone=PublicAppPhone(
            url=settings.phone_apk_url,
            sha256=settings.phone_apk_sha256,
            version=settings.phone_apk_version,
        )
        if settings.phone_apk_url
        else None,
    )


@router.get("/public/apps/{org}/{app}/manifest", operation_id="readAppManifest")
async def read_app_manifest(org: str, app: str, session: PlatformDb) -> Response:
    found = await _open_app(session, org, app)
    document = manifest.web_manifest(found)
    icon = await manifest.icon_of(session, found.installation)
    document["icons"] = [manifest.icon_entry(found, icon)]
    return Response(
        content=json.dumps(document, ensure_ascii=False),
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/public/apps/{org}/{app}/icon", operation_id="readAppIcon")
async def read_app_icon(org: str, app: str, request: Request, session: PlatformDb) -> Response:
    found = await _open_app(session, org, app)
    version = found.installation.plugin_digest
    tag = f'"{version}"'
    # The manifest's address names the version (`?v=`): kept a year. Any other is checked again each day.
    keep = (
        f"public, max-age={365 * _DAY}, immutable"
        if request.query_params.get("v") == version
        else f"public, max-age={_DAY}"
    )
    headers = {"Cache-Control": keep, "ETag": tag, "X-Content-Type-Options": "nosniff"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    icon = await manifest.icon_of(session, found.installation)
    return Response(content=icon, media_type="image/png", headers=headers)


def _signed_in(
    signed: sign_in.SignedIn, request: Request, response: Response, settings: Config
) -> AppSignedIn:
    """The cookie for a browser, the bearer for a phone, never both."""
    found = signed.app
    org, slug = found.organisation.slug, found.installation.slug
    response.headers["Cache-Control"] = "no-store"
    if signed.client == "browser":
        set_app_cookie(
            response,
            request,
            settings,
            signed.value,
            org=org,
            app=slug,
            max_age=settings.app_session_max_days * _DAY,
        )
    return AppSignedIn(
        app=MyAppEntry(
            org=org,
            slug=slug,
            name=found.name,
            customer=found.installation.customer,
            look=AppLook(**found.look),
        ),
        credential=signed.bearer if signed.client == "phone" else None,
    )


@router.post("/public/apps/{org}/{app}/join", response_model=AppSignedIn, operation_id="joinApp")
async def join_app(
    org: str,
    app: str,
    body: AppJoin,
    request: Request,
    response: Response,
    session: PlatformDb,
    settings: Config,
) -> AppSignedIn:
    signed = await sign_in.join(session, org, app, request=request, settings=settings, **body.model_dump())
    return _signed_in(signed, request, response, settings)


@router.post(
    "/public/apps/{org}/{app}/sign-in-codes",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="askAppSignInCode",
)
async def ask_app_sign_in_code(
    org: str,
    app: str,
    body: AppCodeRequest,
    later: BackgroundTasks,
    settings: Config,
) -> Response:
    """Always 202, after no work that depends on who is asked for: all of it happens once this has left."""
    later.add_task(sign_in.send_code, org, app, body.email, settings)
    return Response(status_code=status.HTTP_202_ACCEPTED, background=later)


@router.post("/public/apps/{org}/{app}/sign-in", response_model=AppSignedIn, operation_id="signInToApp")
async def sign_in_to_app(
    org: str,
    app: str,
    body: AppSignIn,
    request: Request,
    response: Response,
    session: PlatformDb,
    settings: Config,
) -> AppSignedIn:
    signed = await sign_in.sign_in(session, org, app, request=request, settings=settings, **body.model_dump())
    return _signed_in(signed, request, response, settings)
