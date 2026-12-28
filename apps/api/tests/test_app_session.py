# SPDX-License-Identifier: Apache-2.0
"""An app's session and the only routes it opens (ADR 0392, S112-22).

The last tests run on PostgreSQL only (`TRANIBOR_TEST_DATABASE_URL`): the wall by project is made of its
policies, and SQLite has none."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import Response, routing
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from starlette.requests import Request
from tranibor_api.app_sessions import AppCtx, in_project
from tranibor_api.db.models import WorkItem
from tranibor_api.db.session import ALL_ORGS, limit_to_organisations, release_connection
from tranibor_api.deps import Db, Me
from tranibor_api.services.usage_activity import person_door, record_activity
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

CONTRACT = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "openapi.yaml"
CONSOLE = "http://localhost:3000"


@pytest.fixture
def unlimited(monkeypatch: pytest.MonkeyPatch) -> None:
    """Request it first: the sweep sends more than a minute's budget from one address."""
    monkeypatch.setenv("TRANIBOR_RATE_LIMIT_PER_MINUTE", "1000000")
    monkeypatch.setenv("TRANIBOR_DOWNLOAD_RATE_LIMIT_PER_MINUTE", "1000000")


@dataclass
class Customer:
    org_id: str
    project_id: str
    installation_id: str
    app: str


async def _customer(app_slug: str, *, org: str = "northwind", confidential: bool = True) -> Customer:
    """One installation and its project, as S112-24 will make them; the organisation when it is missing."""
    from tranibor_api.db.models import AppInstallation, Organization, Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org))
        ).scalar_one_or_none()
        if organisation is None:
            organisation = Organization(slug=org, name=org.title())
            session.add(organisation)
            await session.flush()
        project = Project(
            org_id=organisation.id,
            slug=f"c-{app_slug}",
            name=app_slug,
            status="active",
            config={"slug": f"c-{app_slug}", "org": org},
            confidential=confidential,
        )
        session.add(project)
        await session.flush()
        installation = AppInstallation(
            org_id=organisation.id,
            project_id=project.id,
            slug=app_slug,
            plugin="p",
            app_name="a",
            plugin_version="1.0.0",
            plugin_digest="sha256:0",
            customer=app_slug.title(),
            status="ready",
        )
        session.add(installation)
        session.add(WorkItem(project_id=project.id, tracker_key=f"{app_slug}-1", title="T", state="ready"))
        await session.flush()
        return Customer(organisation.id, project.id, installation.id, app_slug)


async def _person(email: str, *customers: Customer, org_admin_of: str | None = None) -> str:
    """A user with a live grant on each of `customers`, and no membership unless asked."""
    from tranibor_api.db.models import AppGrant, Membership, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            user = User(email=email, display_name=email.split("@", maxsplit=1)[0])
            session.add(user)
            await session.flush()
        for customer in customers:
            session.add(
                AppGrant(
                    org_id=customer.org_id,
                    installation_id=customer.installation_id,
                    user_id=user.id,
                    role="owner",
                )
            )
        if org_admin_of is not None:
            session.add(Membership(user_id=user.id, org_id=org_admin_of, role="org_admin"))
        return user.id


def _request() -> Request:
    return Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"})


async def _open(user_id: str, customer: Customer, client: str = "browser") -> tuple[str, str]:
    """(session's id, signed value): what `joinApp` of S112-23 will do."""
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = await session.get(User, user_id)
        assert user is not None
        row = await open_app_session(
            session,
            user,
            installation_id=customer.installation_id,
            client=client,
            request=_request(),
            settings=get_settings(),
        )
        return row.id, app_session_value(row, get_settings())


def _bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer cha_{value}"}


def _cookie(value: str, **more: str) -> dict[str, str]:
    return {"Cookie": f"tranibor_app={value}", "Origin": CONSOLE, **more}


def _sign_out(app: str, org: str = "northwind") -> str:
    return f"/api/v1/me/apps/{org}/{app}/sign-out"


async def _set(model: Any, row_id: str, **values: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(model, row_id)
        for name, value in values.items():
            setattr(row, name, value)


async def _revoked(*session_ids: str) -> list[bool]:
    from tranibor_api.db.models import UserSession
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = [await session.get(UserSession, sid) for sid in session_ids]
        return [row is not None and row.revoked_at is not None for row in rows]


# ───────────────────────── the closed list of routes ─────────────────────────


def test_app_operations_are_the_contract_s() -> None:
    from tranibor_api.deps import APP_OPERATIONS

    document = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    declared = {
        operation["operationId"]
        for path, item in document["paths"].items()
        if path == "/me/apps/{org}/{app}" or path.startswith("/me/apps/{org}/{app}/")
        for operation in item.values()
        if isinstance(operation, dict) and "operationId" in operation
    }
    assert len(declared) > 20
    assert declared == APP_OPERATIONS


def _calls(dependant: Any) -> set[Any]:
    found = {dependant.call}
    for sub in dependant.dependencies:
        found |= _calls(sub)
    return found


def test_every_route_of_the_list_stands_behind_the_app_s_frame(app: Any) -> None:
    """A route written in `APP_OPERATIONS` without `AppCtx` would answer for no installation."""
    from tranibor_api.app_sessions import app_context, app_context_even_suspended
    from tranibor_api.deps import APP_OPERATIONS, get_platform_db

    seen = set()
    for route in routing.iter_route_contexts(app.routes):
        operation = getattr(route.original_route, "operation_id", None)
        if operation not in APP_OPERATIONS:
            continue
        seen.add(operation)
        calls = _calls(route.original_route.dependant)
        assert calls & {app_context, app_context_even_suspended}, route.path
        assert get_platform_db not in calls, route.path
        assert route.path.startswith("/api/v1/me/apps/{org}/{app}"), route.path
    assert {"endMyAppSession", "signOutOfApp"} <= seen


#: The routes that answer an app's session with something other than 401 or 403, because they ask nobody who
#: they are: whoever calls them, signed in or not, gets the same. A new one is judged and written here.
ASKS_NOBODY: dict[str, str] = {
    name: reason
    for reason, names in (
        (
            "the probe of the platform's supervisor, a constant",
            (
                "GET /healthz",
                "GET /readyz",
            ),
        ),
        (
            "counters for the scraper: no credential is read (the ingress does not route it)",
            ("GET /metrics",),
        ),
        (
            "the description of the API and its two readers, the same for everyone",
            (
                "GET /openapi.json",
                "GET /docs",
                "GET /docs/oauth2-redirect",
                "GET /redoc",
            ),
        ),
        (
            "the edition and the theme are drawn before anybody signs in",
            (
                "GET /edition",
                "GET /api/v1/edition",
                "GET /api/v1/theme",
            ),
        ),
        (
            "the command-line and outpost binaries and their installers are public",
            (
                "GET /cli/install.sh",
                "GET /cli/install.ps1",
                "GET /downloads/cli/manifest.json",
                "GET /downloads/cli/{name}",
                "GET /downloads/outpost/manifest.json",
                "GET /downloads/outpost/{name}",
            ),
        ),
        (
            "the MCP door serves POST only: 405 before any credential",
            (
                "GET /mcp",
                "DELETE /mcp",
                "GET /mcp/projects/{project}",
                "DELETE /mcp/projects/{project}",
                "GET /mcp/assistants/{assistant}",
                "DELETE /mcp/assistants/{assistant}",
            ),
        ),
        (
            "OAuth discovery, public by its standard; 404 while the MCP door has no OAuth",
            (
                "GET /.well-known/oauth-protected-resource",
                "GET /.well-known/oauth-protected-resource/{path:path}",
            ),
        ),
        (
            "a public key set, or nothing: the gateway's",
            ("GET /api/v1/orgs/{org}/mcp-gateway/jwks.json",),
        ),
        (
            "a way IN, before anybody is known: the identity provider's",
            (
                "GET /api/v1/auth/methods",
                "GET /api/v1/auth/login",
                "GET /api/v1/auth/callback",
                "GET /api/v1/saml/{org}/login",
                "GET /api/v1/saml/{org}/metadata",
                "POST /api/v1/saml/{org}/acs",
            ),
        ),
        (
            "a developer surface asks for a device code before anybody approves it",
            (
                "POST /api/v1/auth/device",
                "POST /api/v1/auth/device/token",
            ),
        ),
        (
            "signing out of the console: it reads the console's cookie only, which an app's session is not",
            ("POST /api/v1/auth/logout",),
        ),
        (
            "a personal installation's only: 404 to everyone elsewhere",
            (
                "POST /api/v1/auth/owner",
                "POST /api/v1/auth/device/session",
                "POST /api/v1/auth/passkey",
                "POST /api/v1/auth/passkey/options",
                "POST /api/v1/me/device-pairings",
                "GET /api/v1/me/passkeys",
                "POST /api/v1/me/passkeys",
                "POST /api/v1/me/passkeys/options",
                "DELETE /api/v1/me/passkeys/{id}",
            ),
        ),
        (
            "GitHub's redirect: acts for a console session or a signed state, never for an app's",
            (
                "GET /api/v1/github/setup",
                "GET /api/v1/github/manifest/callback",
            ),
        ),
        (
            "a public page's embed description",
            ("GET /api/v1/public/assistants/{org}/{slug}/embed",),
        ),
        (
            "a webhook, authenticated by its sender's signature or secret, never by a session",
            (
                "POST /api/v1/webhooks/github",
                "POST /api/v1/webhooks/tekton",
                "POST /api/v1/webhooks/jenkins",
                "POST /api/v1/webhooks/trackers/{project_id}",
                "POST /api/v1/webhooks/triggers/{org}/{project}/{name}",
                "POST /api/v1/webhooks/chat/{org}/{connector}",
                "POST /api/v1/webhooks/plugins/{org}/{plugin}/{server}",
                "POST /api/v1/webhooks/assistants/{org}/{slug}/tasks/{task}/events",
            ),
        ),
    )
    for name in names
}


def _plausible(path: str, known: dict[str, str]) -> str:
    return re.sub(r"\{(\w+)(:\w+)?\}", lambda m: known.get(m[1], "x"), path)


async def _socket(app: Any, path: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []
    scope = {
        "type": "websocket",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "scheme": "ws",
        "query_string": b"project=c-mine",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
        "subprotocols": [],
    }
    incoming = [{"type": "websocket.connect"}]

    async def receive() -> dict[str, Any]:
        return incoming.pop(0) if incoming else {"type": "websocket.disconnect", "code": 1000}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await asyncio.wait_for(app(scope, receive, send), 30)
    return sent


async def test_an_app_session_opens_the_app_routes_only(unlimited: None, app: Any) -> None:
    """The person of the session is the organisation's administrator too: whatever a route would have given
    them, the session does not."""
    from tranibor_api.deps import APP_OPERATIONS

    mine = await _customer("mine")
    person = await _person("boss@northwind.dev", mine, org_admin_of=mine.org_id)
    _, value = await _open(person, mine)
    known = {"org": "northwind", "app": "mine", "id": mine.project_id, "slug": "c-mine", "name": "c-mine"}
    tried = sockets = 0
    holes: list[str] = []
    anyway: set[str] = set()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for route in routing.iter_route_contexts(app.routes):
            assert route.path is not None
            path = _plausible(route.path, known)
            if not route.methods:
                sockets += 1
                for headers in (_bearer(value), _cookie(value)):
                    sent = await _socket(app, path, headers)
                    assert [m["type"] for m in sent if m["type"] == "websocket.accept"] == [], path
                    assert sent and sent[-1]["type"] == "websocket.close", path
                continue
            if getattr(route.original_route, "operation_id", None) in APP_OPERATIONS:
                continue
            for method in sorted(set(route.methods) - {"HEAD", "OPTIONS"}):
                tried += 1
                name = f"{method} {route.path}"
                # By bearer, which the phone sends, and by the cookie, sent here where no browser would.
                for headers in (_bearer(value), _cookie(value)):
                    body = {"json": {}} if method in {"POST", "PUT", "PATCH"} else {}
                    answer = await asyncio.wait_for(client.request(method, path, headers=headers, **body), 30)
                    client.cookies.clear()
                    if answer.status_code in {401, 403}:
                        continue
                    anyway.add(name)
                    if name not in ASKS_NOBODY:
                        holes.append(f"{name} → {answer.status_code} {answer.text[:80]}")
    assert not holes, "\n".join(sorted(set(holes)))
    assert tried > 700, tried
    assert sockets >= 1
    assert not set(ASKS_NOBODY) - anyway, "listed, and it refuses: take it off"


# ───────────────────────── one session, one installation ─────────────────────────


def _probe(app: Any) -> None:
    """A route of the list that says what `AppCtx` gave it: what every later story's handler receives."""

    async def probe(org: str, ctx: AppCtx, session: Db, principal: Me) -> dict[str, Any]:
        await record_activity(session, ctx.installation.org_id, ctx.principal.user_id)
        return {
            "org": ctx.org_slug,
            "installation": ctx.installation.id,
            "project": ctx.project.id,
            "role": ctx.role,
            "answers_for": sorted(ctx.answers_for),
            "client": ctx.client,
            "roles": [*principal.org_roles, *principal.project_roles, *principal.spaces, *principal.groups],
            "door": person_door(session, principal.user_id),
            "items": (await session.execute(select(WorkItem.tracker_key))).scalars().all(),
        }

    app.add_api_route("/api/v1/me/apps/{org}/{app}/_probe", probe, operation_id="readAppScreen")


def _probe_path(app: str, org: str = "northwind") -> str:
    return f"/api/v1/me/apps/{org}/{app}/_probe"


async def test_a_session_opens_its_app_with_what_the_grant_says(app: Any, client: AsyncClient) -> None:
    _probe(app)
    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    for held_by in ("browser", "phone"):
        _, value = await _open(person, mine, held_by)
        headers = _cookie(value) if held_by == "browser" else _bearer(value)
        answer = await client.get(_probe_path("mine"), headers=headers)
        assert answer.status_code == 200, answer.text
        assert answer.json() == {
            "org": "northwind",
            "installation": mine.installation_id,
            "project": mine.project_id,
            "role": "owner",
            "answers_for": [],
            "client": held_by,
            "roles": [],
            "door": "app",
            "items": ["mine-1"],
        }


async def test_a_session_of_one_app_opens_no_other(app: Any, client: AsyncClient) -> None:
    """One person, two customers, one session: the other answers as an app that does not exist."""
    _probe(app)
    mine, theirs = await _customer("mine"), await _customer("theirs")
    person = await _person("ann@client.test", mine, theirs)
    _, value = await _open(person, mine)
    for headers in (_cookie(value), _bearer(value)):
        assert (await client.get(_probe_path("mine"), headers=headers)).status_code == 200
        for method, path in (("GET", _probe_path), ("POST", _sign_out)):
            refused = await client.request(method, path("theirs"), headers=headers)
            unknown = await client.request(method, path("nothing"), headers=headers)
            elsewhere = await client.request(method, path("mine", org="nowhere"), headers=headers)
            assert [refused.status_code, unknown.status_code, elsewhere.status_code] == [404] * 3
            words = [r.json() | {"instance": ""} for r in (refused, unknown)]
            words[0]["detail"] = words[0]["detail"].replace("theirs", "nothing")
            words[0]["title"] = words[0]["title"].replace("theirs", "nothing")
            assert words[0] == words[1]


async def test_a_session_ends_none_of_another_app_nor_of_the_console(
    app: Any, client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    mine, theirs = await _customer("mine"), await _customer("theirs")
    person = await _person(admin, mine, theirs)
    console = (await client.get("/api/v1/me/sessions")).json()["items"][0]["id"]
    console_cookie = client.cookies["tranibor_session"]
    client.cookies.clear()
    here, value = await _open(person, mine)
    also_here, _ = await _open(person, mine, "phone")
    there, _ = await _open(person, theirs)
    stranger = await _person("bob@client.test", mine)
    bobs, _ = await _open(stranger, mine)

    for other in (console, there, bobs, "no-such-session"):
        answer = await client.delete(
            f"/api/v1/me/apps/northwind/mine/sessions/{other}", headers=_cookie(value)
        )
        assert answer.status_code == 404, f"{other}: {answer.text}"
    assert await _revoked(console, there, bobs) == [False, False, False]

    ended = await client.delete(
        f"/api/v1/me/apps/northwind/mine/sessions/{also_here}", headers=_cookie(value)
    )
    assert ended.status_code == 204 and "set-cookie" not in ended.headers, ended.text
    assert await _revoked(also_here, here) == [True, False]

    # The console's cookie ends a session of the app it names, and signs out of none: it is not one.
    as_console = {"Cookie": f"tranibor_session={console_cookie}", "Origin": CONSOLE}
    refused = await client.post(_sign_out("mine"), headers=as_console)
    assert refused.status_code == 404, refused.text
    answer = await client.delete(f"/api/v1/me/apps/northwind/mine/sessions/{console}", headers=as_console)
    assert answer.status_code == 404
    assert await _revoked(console, here) == [False, False]

    # Both cookies, as a partner's browser has them: the app's speaks, and ends the app's session only.
    both = {"Cookie": f"tranibor_session={console_cookie}; tranibor_app={value}", "Origin": CONSOLE}
    assert (await client.post(_sign_out("mine"), headers=both)).status_code == 204
    assert await _revoked(console, here, there) == [False, True, False]
    # The dead app cookie is refused, and the console's does not take its place.
    assert (await client.post(_sign_out("mine"), headers=both)).status_code == 401
    async with session_scope(orgs="*") as session:
        assert await session.get(User, person) is not None


async def test_signing_out_ends_the_device_and_the_notifications(app: Any, client: AsyncClient) -> None:
    from tranibor_api.db.models import AppDevice, AuditLog, PushSubscription
    from tranibor_api.db.session import session_scope

    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    sid, value = await _open(person, mine, "phone")
    async with session_scope(orgs="*") as session:
        session.add(
            AppDevice(
                org_id=mine.org_id,
                installation_id=mine.installation_id,
                user_id=person,
                session_id=sid,
                name="phone",
            )
        )
        session.add(
            PushSubscription(
                user_id=person,
                session_id=sid,
                installation_id=mine.installation_id,
                endpoint="https://push.example/1",
                endpoint_hash="1",
                host="push.example",
                p256dh="k",
                auth="a",
                device_name="phone",
                confirmed_at=utcnow(),
            )
        )
    answer = await client.post(_sign_out("mine"), headers=_bearer(value))
    assert answer.status_code == 204, answer.text
    cleared = answer.headers["set-cookie"]
    assert 'tranibor_app=""' in cleared and "Path=/api/v1/me/apps/northwind/mine" in cleared
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(func.count(AppDevice.id)))).scalar_one() == 0
        assert (await session.execute(select(func.count(PushSubscription.id)))).scalar_one() == 0
        line = (await session.execute(select(AuditLog).where(AuditLog.action == "app.sign_out"))).scalar_one()
        assert (line.actor_id, line.org_id, line.target_id) == (person, mine.org_id, sid)
        assert line.payload["canal"] == "app/mine"
    assert (await client.post(_sign_out("mine"), headers=_bearer(value))).status_code == 401


# ───────────────────────── the cookie ─────────────────────────


async def test_the_cookie_is_sent_to_its_own_app_only() -> None:
    from tranibor_api.config import Settings
    from tranibor_api.doors import set_app_cookie

    response = Response()
    set_app_cookie(
        response,
        None,
        Settings(env="test", public_url="https://tranibor.example"),
        "v",
        org="northwind",
        app="mine",
        max_age=60,
    )
    cookie = response.headers["set-cookie"]
    parts = {part.strip().lower() for part in cookie.split(";")}
    assert parts == {
        "tranibor_app=v",
        "path=/api/v1/me/apps/northwind/mine",
        "max-age=60",
        "httponly",
        "samesite=lax",
        "secure",
    }, cookie  # and no `Domain`


def test_a_personal_installation_s_app_cookie_is_read_on_its_own_door() -> None:
    from tranibor_api.browser_sessions import APP_PURPOSE
    from tranibor_api.config import Settings
    from tranibor_api.doors import HEADER, read_app_cookie, set_app_cookie
    from tranibor_api.security import sign_session

    settings = Settings(
        env="personal",
        session_secret="s" * 40,
        public_url="https://relay.example",
        dev_login_enabled=False,
        fakes=False,
    )
    later = int(utcnow().timestamp()) + 60
    value = sign_session({"sid": "s", "door": "loopback", "exp": later}, settings, purpose=APP_PURPOSE)

    def through(door: str) -> Request:
        headers = [(HEADER.encode(), door.encode()), (b"cookie", f"tranibor_app={value}".encode())]
        return Request({"type": "http", "headers": headers})

    assert read_app_cookie(through("loopback"), settings, purpose=APP_PURPOSE) is not None
    assert read_app_cookie(through("relay"), settings, purpose=APP_PURPOSE) is None
    for door, secure in (("loopback", False), ("relay", True)):
        response = Response()
        set_app_cookie(response, through(door), settings, "v", org="o", app="a", max_age=1)
        assert ("secure" in response.headers["set-cookie"].lower()) is secure


async def test_a_browser_s_jar_keeps_one_cookie_per_app(app: Any, client: AsyncClient) -> None:
    _probe(app)
    mine, theirs = await _customer("mine"), await _customer("theirs")
    person = await _person("ann@client.test", mine, theirs)
    for customer in (mine, theirs):
        _, value = await _open(person, customer)
        client.cookies.set(
            "tranibor_app", value, domain="test.local", path=f"/api/v1/me/apps/northwind/{customer.app}"
        )
    for customer in (mine, theirs):
        answer = await client.get(_probe_path(customer.app))
        assert answer.json()["installation"] == customer.installation_id, answer.text
    assert (await client.get("/api/v1/me/sessions")).status_code == 401


async def test_a_foreign_origin_cannot_use_the_app_cookie(app: Any, client: AsyncClient) -> None:
    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    sid, value = await _open(person, mine)
    for foreign in ("https://evil.example", "null"):
        refused = await client.post(_sign_out("mine"), headers=_cookie(value) | {"Origin": foreign})
        assert refused.status_code == 403 and "cross-origin" in refused.json()["detail"], refused.text
    ahead = await client.get(
        _sign_out("mine"), headers={"Cookie": f"tranibor_app={value}", "Sec-Purpose": "prefetch"}
    )
    assert ahead.status_code == 403
    assert await _revoked(sid) == [False]


# ───────────────────────── what ends it ─────────────────────────


async def test_a_grant_ended_closes_every_session_at_once(app: Any, client: AsyncClient) -> None:
    from tranibor_api.db.models import AppGrant
    from tranibor_api.db.session import session_scope

    _probe(app)
    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    values = [(await _open(person, mine, held_by))[1] for held_by in ("browser", "phone")]
    for value in values:
        assert (await client.get(_probe_path("mine"), headers=_bearer(value))).status_code == 200
    async with session_scope(orgs="*") as session:
        grant = (await session.execute(select(AppGrant))).scalar_one()
        grant.ended_at = utcnow()
    for value in values:
        assert (await client.get(_probe_path("mine"), headers=_bearer(value))).status_code == 404


async def test_a_suspended_installation_answers_409(app: Any, client: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation

    _probe(app)
    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    sid, value = await _open(person, mine)
    await _set(AppInstallation, mine.installation_id, suspended_at=utcnow())
    answer = await client.get(_probe_path("mine"), headers=_cookie(value))
    assert answer.status_code == 409, answer.text
    assert (answer.json()["code"], answer.json()["detail"]) == ("app_suspended", "Northwind")
    # A person may still leave.
    assert (await client.post(_sign_out("mine"), headers=_cookie(value))).status_code == 204
    assert await _revoked(sid) == [True]


@pytest.mark.parametrize("how", ["revoked", "expired", "idle", "by-an-administrator", "person-gone"])
async def test_a_session_that_is_over_is_refused(app: Any, client: AsyncClient, how: str) -> None:
    from tranibor_api.browser_sessions import revoke_user_sessions
    from tranibor_api.db.models import User, UserSession
    from tranibor_api.db.session import session_scope

    _probe(app)
    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    sid, value = await _open(person, mine)
    past = utcnow() - timedelta(seconds=1)
    if how == "revoked":
        await _set(UserSession, sid, revoked_at=past)
    elif how == "expired":
        await _set(UserSession, sid, expires_at=past)
    elif how == "idle":
        await _set(UserSession, sid, idle_expires_at=past)
    else:
        async with session_scope(orgs="*") as session:
            user = await session.get(User, person)
            assert user is not None
            if how == "person-gone":
                await session.delete(user)
            else:
                await revoke_user_sessions(session, user)
    for headers in (_cookie(value), _bearer(value)):
        assert (await client.get(_probe_path("mine"), headers=headers)).status_code == 401


async def test_a_use_pushes_the_idle_limit_and_no_identity_provider_is_asked(
    app: Any, client: AsyncClient
) -> None:
    from tranibor_api.db.models import User, UserSession
    from tranibor_api.db.session import session_scope

    _probe(app)
    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    sid, value = await _open(person, mine)
    async with session_scope(orgs="*") as session:
        row = await session.get(UserSession, sid)
        assert row is not None and row.client == "browser" and row.kind == "app"
        assert row.app_installation_id == mine.installation_id
        assert row.expires_at - row.created_at > timedelta(days=179)
    # A person the identity provider vouched for long ago: their console sessions stop, an app's does not.
    await _set(User, person, oidc_sub="ann", idp_checked_at=utcnow() - timedelta(days=400))
    soon = utcnow() + timedelta(days=1)
    await _set(UserSession, sid, idle_expires_at=soon, last_seen_at=utcnow() - timedelta(hours=1))
    assert (await client.get(_probe_path("mine"), headers=_bearer(value))).status_code == 200
    async with session_scope(orgs="*") as session:
        row = await session.get(UserSession, sid)
        assert row is not None and row.idle_expires_at is not None
        assert row.idle_expires_at.replace(tzinfo=None) > (utcnow() + timedelta(days=29)).replace(tzinfo=None)


# ───────────────────────── no other credential, and no other use of it ─────────────────────────


async def test_an_app_session_is_no_other_credential(app: Any, client: AsyncClient, admin: str) -> None:
    from tranibor_api.browser_sessions import check_surface_session, live_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError

    _probe(app)
    mine = await _customer("mine")
    person = await _person(admin, mine)
    token = (await client.post("/api/v1/me/tokens", json={"name": "t"})).json()["token"]
    # The console's list still answers, and names no app's session (its `kind` has no such value).
    sid, value = await _open(person, mine)
    listed = await client.get("/api/v1/me/sessions")
    assert listed.status_code == 200, listed.text
    assert sid not in {row["id"] for row in listed.json()["items"]}
    client.cookies.clear()

    refused = await client.get("/api/v1/me", headers=_bearer(value))
    assert (refused.status_code, refused.json()["code"]) == (403, "app_session")
    for headers in (
        {"Authorization": f"Bearer chs_{value}"},
        {"Authorization": f"Bearer {value}"},
        {"Cookie": f"tranibor_session={value}"},
        _cookie(value),
    ):
        assert (await client.get("/api/v1/me", headers=headers)).status_code == 401, headers
    # A token of the API is the person's and opens no app, whatever their grants.
    answer = await client.get(_probe_path("mine"), headers={"Authorization": f"Bearer {token}"})
    assert answer.status_code == 403, answer.text
    async with session_scope(orgs="*") as session:
        assert await live_session(session, person, sid) is None  # what the content host rebuilds from
        user = await session.get(User, person)
        assert user is not None
        with pytest.raises(ApiError):
            await check_surface_session(session, user, sid, _request(), get_settings())


async def test_an_organisation_role_opens_no_app_without_a_grant(
    app: Any, client: AsyncClient, admin: str
) -> None:
    """And with one, the console's session passes by the same frame, its roles counting for nothing."""
    _probe(app)
    mine = await _customer("mine")
    refused = await client.get(_probe_path("mine"))
    assert refused.status_code == 404, refused.text
    assert (await client.post(_sign_out("mine"))).status_code == 404
    await _person(admin, mine)  # they invited themselves; the project is confidential and theirs by no role
    answer = await client.get(_probe_path("mine"))
    assert answer.status_code == 200, answer.text
    assert (answer.json()["roles"], answer.json()["door"], answer.json()["client"]) == ([], "app", "browser")
    assert answer.json()["items"] == ["mine-1"]


async def test_the_usage_of_an_organisation_still_answers(app: Any, client: AsyncClient, admin: str) -> None:
    """A person of an app is counted at the app's door, and is nobody among the organisation's people."""
    _probe(app)
    mine = await _customer("mine")
    person = await _person("ann@client.test", mine)
    _, value = await _open(person, mine)
    assert (await client.get(_probe_path("mine"), headers=_bearer(value))).status_code == 200
    report = await client.get("/api/v1/orgs/northwind/usage", params={"months": 1})
    assert report.status_code == 200, report.text
    figures = report.json()["months"][0]["figures"]
    assert figures["active_by_door"]["app"] == 1
    assert figures["active_people"] == 0
    assert figures["departments"]["other"] == 0 and not figures["departments"]["other_withheld"]


# ───────────────────────── the wall, on PostgreSQL ─────────────────────────


async def _items(session: Any) -> list[str]:
    return sorted((await session.execute(select(WorkItem.tracker_key))).scalars().all())


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_a_query_without_a_filter_shows_one_project(app: Any, client: AsyncClient, admin: str) -> None:
    """Every work item, selected by a handler behind `AppCtx`: before and after it commits, rolls back or
    releases its connection, even after code widened the organisations' scope, and through `in_project`."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    mine, theirs = await _customer("mine"), await _customer("theirs")
    await _customer("abroad", org="southwind")
    person = await _person("ann@client.test", mine, theirs)

    async def everything(ctx: AppCtx, session: Db) -> dict[str, list[str]]:
        seen = {"at first": await _items(session)}
        await session.commit()
        seen["after a commit"] = await _items(session)
        await session.rollback()
        seen["after a rollback"] = await _items(session)
        await release_connection(session)
        seen["after a release"] = await _items(session)
        await session.commit()
        await limit_to_organisations(session, ALL_ORGS)
        seen["with the scope widened"] = await _items(session)
        seen["projects"] = list((await session.execute(select(Project.slug))).scalars().all())
        async with in_project(ctx) as other:
            seen["in the project"] = await _items(other)
            await other.commit()
            seen["in the project, after a commit"] = await _items(other)
            await limit_to_organisations(other, ALL_ORGS)
            seen["in the project, widened"] = await _items(other)
        return seen

    app.add_api_route("/api/v1/me/apps/{org}/{app}/_wall", everything, operation_id="readAppScreen")
    async with session_scope(orgs="*") as session:
        assert await _items(session) == ["abroad-1", "mine-1", "theirs-1"]
    _, value = await _open(person, mine)
    await _person(admin, mine)
    console = {"Cookie": f"tranibor_session={client.cookies['tranibor_session']}", "Origin": CONSOLE}
    client.cookies.clear()
    for headers in (_cookie(value), _bearer(value), console):
        answer = await client.get("/api/v1/me/apps/northwind/mine/_wall", headers=headers)
        assert answer.status_code == 200, answer.text
        seen = answer.json()
        assert seen.pop("projects") == ["c-mine"]
        assert seen == {stage: ["mine-1"] for stage in seen}, seen
        assert len(seen) == 8
