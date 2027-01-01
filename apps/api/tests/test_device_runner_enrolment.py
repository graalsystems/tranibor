"""A person enrols their runner with the device flow (S89-85, ADR 0248 §10, ADR 0262 §2).

On a hosted deployment the daemon cannot be handed an owner ticket (ADR 0242 §4 is a personal installation's):
it starts a device authorization of kind `runner` that carries the fingerprint of the key it made, and prints
the user code with that fingerprint. The person opens `/device`, under a fresh sign-in, compares the
fingerprint the page shows with what their machine printed and approves. The daemon then holds a session of
kind `runner`: it opens `createMyRunnerEnrolment` and `approveMyRunnerInstance` and nothing else (403
everywhere else), for 10 minutes, for one enrolment: one token, then the approval of the instance whose
fingerprint the person approved (409 for any other), and then it is ended. No administrator and no API token
takes part.
"""

from __future__ import annotations

import importlib.util
import re
import time
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from tranibor_api.config import get_settings, reset_settings_cache
from tranibor_api.db.models import DeviceAuthorization, UserSession
from tranibor_api.db.session import session_scope
from tranibor_api.security import read_session, sign_session
from tranibor_contracts import wire
from tranibor_contracts.outpost import fingerprint_of
from tranibor_core import utcnow

from .kits import outposts as kit
from .kits.outposts import ORG
from .test_device_pairing import owner, owner_key, personal  # noqa: F401 - fixtures of the personal posture

ADA = "ada@northwind.dev"
BOB = "bob@northwind.dev"
GRANT = "urn:ietf:params:oauth:grant-type:device_code"
ME = "/api/v1/me/runners"
#: The two operations a runner session opens (ADR 0248 §10), and no other.
OPENED = frozenset({"createMyRunnerEnrolment", "approveMyRunnerInstance"})
#: Routes that refuse every caller before they ask who calls, here 404 outside a personal installation
#: (the device pairing, outside its loopback door; the passkeys, outside its relay door, ADR 0242 §4): a
#: runner session meets that answer, which opens nothing either.
REFUSED_BEFORE_WHO: dict[str, int] = {
    "createMyDevicePairing": 404,
    "listMyPasskeys": 404,
    "startMyPasskeyRegistration": 404,
    "registerMyPasskey": 404,
    "deleteMyPasskey": 404,
}


@pytest.fixture(autouse=True)
def _runners(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Outposts on with a door that has its keys, personal runners on, and the development sign-in."""
    kit.switch_on(monkeypatch)
    kit.configure(monkeypatch, personal_runners="on", dev_login_enabled="true")
    yield
    reset_settings_cache()


@pytest.fixture
async def daemon(app: Any) -> AsyncIterator[AsyncClient]:
    """The daemon's HTTP client: no cookie, ever; it speaks with the bearer the device flow gave it."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def people(app: Any) -> AsyncIterator[Any]:
    """A person's browser, signed in to the console; `auth_time` dates their sign-in at the provider."""
    opened: list[AsyncClient] = []

    async def open_one(email: str = ADA, *, auth_time: int | None = None) -> AsyncClient:
        http = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        opened.append(http)
        start = await http.get("/api/v1/auth/login", params={"as": email})
        done = await http.get(start.headers["location"])
        assert done.status_code == 307, done.text
        settings = get_settings()
        payload = read_session(http.cookies.get(settings.session_cookie) or "", settings)
        assert payload is not None
        stamp = int(time.time()) if auth_time is None else auth_time
        http.cookies.set(settings.session_cookie, sign_session({**payload, "auth_time": stamp}, settings))
        return http

    yield open_one
    for http in opened:
        await http.aclose()


class Machine:
    """A machine's signing key, as the daemon makes it, and the fingerprint it prints."""

    def __init__(self) -> None:
        self.signing_key = kit.signing_key()
        self.fingerprint = fingerprint_of(self.signing_key)


async def _start(daemon: AsyncClient, machine: Machine, **changes: Any) -> dict[str, Any]:
    body = {
        "client_kind": "runner",
        "client_name": "tranibor-outpost on ada-laptop",
        "org": ORG,
        "fingerprint": machine.fingerprint,
    } | changes
    response = await daemon.post("/api/v1/auth/device", json=body)
    assert response.status_code == 200, response.text
    codes: dict[str, Any] = response.json()
    return codes


async def _poll(daemon: AsyncClient, codes: dict[str, Any]) -> Any:
    """One poll, after the interval has passed, as a well-behaved daemon polls."""
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(DeviceAuthorization).values(last_polled_at=utcnow() - timedelta(seconds=60))
        )
    return await daemon.post(
        "/api/v1/auth/device/token", json={"grant_type": GRANT, "device_code": codes["device_code"]}
    )


async def _approve(person: AsyncClient, codes: dict[str, Any]) -> Any:
    return await person.post(
        f"/api/v1/auth/device/requests/{codes['user_code']}/decision", json={"decision": "approve"}
    )


async def _runner_session(daemon: AsyncClient, people: Any, machine: Machine) -> dict[str, str]:
    """The whole grant: the daemon starts it, Ada approves it, the daemon's poll gets its session."""
    codes = await _start(daemon, machine)
    ada = await people(ADA)
    assert (await _approve(ada, codes)).status_code == 204
    done = await _poll(daemon, codes)
    assert done.status_code == 200, done.text
    token = done.json()
    assert token["kind"] == "runner" and token["access_token"].startswith("chs_")
    assert token["expires_in"] == 600, "a runner session lives 10 minutes"
    return {"Authorization": f"Bearer {token['access_token']}"}


def _coded(response: Any, code: str, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = dict(response.json())
    assert body.get("code") == code, body
    return body


# ───────────────────────── the whole flow ─────────────────────────


async def test_the_whole_flow_makes_an_active_instance(org: str, daemon: AsyncClient, people: Any) -> None:
    """The fingerprint is shown to the person, the session enrols one machine, approves it and is ended."""
    machine = Machine()
    codes = await _start(daemon, machine)
    ada = await people(ADA)
    seen = await ada.get(f"/api/v1/auth/device/requests/{codes['user_code']}")
    assert seen.status_code == 200, seen.text
    assert seen.json() | {"expires_at": None} == {
        "user_code": codes["user_code"],
        "client_kind": "runner",
        "client_name": "tranibor-outpost on ada-laptop",
        "org": ORG,
        "fingerprint": machine.fingerprint,
        "expires_at": None,
    }
    assert (await _approve(ada, codes)).status_code == 204
    done = await _poll(daemon, codes)
    assert done.status_code == 200, done.text
    bearer = {"Authorization": f"Bearer {done.json()['access_token']}"}

    issued = await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)
    assert issued.status_code == 201, issued.text
    enrolled = await kit.enrol(issued.json()["token"], signing_key=machine.signing_key)
    assert enrolled.instance.status == "pending"
    assert enrolled.instance.fingerprint == machine.fingerprint

    approved = await daemon.post(
        f"{ME}/instances/{enrolled.instance.id}/approval",
        json={"fingerprint": machine.fingerprint},
        headers=bearer,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "active"

    # Then ended: the session opens nothing more, the enrolment route included.
    assert (await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)).status_code == 401
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(UserSession).where(UserSession.kind == "runner"))).scalar_one()
    assert row.revoked_at is not None, "the approval ends the runner session"

    # Ada's own console sees her machine, active, in her runner.
    (runner,) = (await ada.get(ME)).json()["items"]
    assert [(i["id"], i["status"]) for i in runner["instances"]] == [(enrolled.instance.id, "active")]
    (entry,) = await kit.audit_rows("outpost.approve")
    assert entry.payload["fingerprint"] == machine.fingerprint
    assert entry.payload["via"] == "device_flow"
    (granted,) = await kit.audit_rows("session.surface.approve")
    assert (granted.payload["kind"], granted.payload["fingerprint"]) == ("runner", machine.fingerprint)


async def test_the_daemons_own_command_enrols_against_the_real_application(
    org: str, app: Any, people: Any, tmp_path: Any
) -> None:
    """`tranibor_outpost.personal.enrol`, the code the daemon runs, driven through ASGI onto this application
    (and its mounted door) instead of the outpost package's fake platform: the fake cannot drift unseen."""
    from tranibor_outpost import identity as identities
    from tranibor_outpost import personal as daemon_flow

    ada = await people(ADA)
    said: list[str] = []

    async def the_person_approves(_: float) -> None:
        """The daemon's wait: Ada compares what it printed with what `/device` shows, then approves."""
        async with session_scope(orgs="*") as session:
            await session.execute(
                update(DeviceAuthorization).values(last_polled_at=utcnow() - timedelta(minutes=1))
            )
        if not any("approved" in line for line in said):
            code = re.search(r"code (\S+) and", "\n".join(said))
            assert code, said
            seen = await ada.get(f"/api/v1/auth/device/requests/{code.group(1)}")
            assert seen.json()["fingerprint"] in "\n".join(said), "the page shows what the machine printed"
            assert (await _approve(ada, {"user_code": code.group(1)})).status_code == 204
            said.append("approved")

    origin = "https://tranibor.example.com"
    async with AsyncClient(transport=ASGITransport(app=app), base_url=origin) as http:
        enrolled = await daemon_flow.enrol(
            origin,
            ORG,
            identity_dir=tmp_path / "identity",
            wiring=daemon_flow.Wiring(
                http=http,
                door_http=lambda door: AsyncClient(transport=ASGITransport(app=app), base_url=door),
                say=said.append,
                sleep=the_person_approves,
            ),
            client_name="tranibor-outpost on ada-laptop",
            facts={"hostname": "ada-laptop", "platform": "linux/amd64"},
        )
    own = identities.load(tmp_path / "identity")
    assert enrolled.fingerprint == own.fingerprint
    (runner,) = (await ada.get(ME)).json()["items"]
    assert [(i["id"], i["status"], i["fingerprint"]) for i in runner["instances"]] == [
        (enrolled.instance_id, "active", own.fingerprint)
    ]
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(UserSession).where(UserSession.kind == "runner"))).scalar_one()
    assert row.revoked_at is not None, "the approval ended the session the daemon held"


# ───────────────────────── what the session opens ─────────────────────────


#: The method a socket route is walked under.
SOCKET = "WEBSOCKET"
#: A surface session's bearer that nobody issued: what a runner session's bearer must amount to on a route
#: that does not ask who calls.
NOBODY = {"Authorization": "Bearer chs_issued-by-nobody"}
#: The `software-delivery` plugin's webhooks (a sender's signature, never a session), served where the plugin
#: is installed: the nightly's core-without-plugins job leaves it out (ADR 0181, round D).
PLUGIN_WEBHOOKS = frozenset({"tektonWebhook", "jenkinsWebhook"})
SOFTWARE_DELIVERY = importlib.util.find_spec("tranibor_software_delivery") is not None
#: Every route of the application that does not ask who calls, by what it answers instead of a person: a
#: runner session's bearer is no credential there, and each must answer it as it answers a bearer nobody
#: issued. A route is named by its `operationId`, or by its method and path when it has none. A route added
#: without asking who calls is classified here, or `test_a_runner_session_opens_no_other_route` fails.
WHO_IS_NOT_ASKED: dict[str, frozenset[str]] = {
    # Signing in, before the caller is anyone (ADR 0154 §6, ADR 0242 §4).
    "sign-in": frozenset(
        {
            "authLogin",
            "authCallback",
            "authLogout",
            "getAuthMethods",
            "signInAsOwner",
            "startDeviceSignIn",
            "pollDeviceToken",
            "exchangeDevicePairing",
            "startPasskeySignIn",
            "signInWithPasskey",
            "samlMetadata",
            "samlLogin",
            "samlAcs",
            # The people of an app, by a link then a code (ADR 0392).
            "joinApp",
            "askAppSignInCode",
            "signInToApp",
        }
    ),
    # A sender's signature or secret, never a session.
    "webhooks": frozenset(
        {
            "githubWebhook",
            "alertmanagerWebhook",
            "jiraWebhook",
            "azureBoardsWebhook",
            "servicenowWebhook",
            "azureDevopsWebhook",
            "gitlabWebhook",
            "pluginWebhook",
            "trackerProfileWebhook",
            "triggerWebhook",
            "taskEventWebhook",
            "receiveChatEvent",
        }
    ),
    # A run's, a hosted agent session's or the relay's own token (ADR 0144), never a person's session.
    "internal": frozenset(
        {
            "getRelayOutboundProxy",
            "getAgentSessionInput",
            "nextAgentSessionTurn",
            "postAgentSessionTurnResult",
            "postAgentSessionTurnDeltas",
            "nextAgentSessionSocketFrames",
            "postAgentSessionSocketFrames",
            "listAgentSessionTools",
            "callAgentSessionTool",
            "getRunInput",
            "postRunEvents",
            "GET /api/v1/internal/runs/{id}/context-parts",
            "POST /api/v1/internal/runs/{id}/context-breakdown",
            "getRunNetwork",
            "postRunNetworkDecisions",
            "postRunEgressToken",
            "postRunCapability",
            "postAccountCheck",
            "getRenderCheckInput",
            "postRenderCheck",
            "postRunResult",
            "postRunFinding",
            "postScopeChange",
            "postRunQuestion",
            "getRunContext",
            "getRunSkills",
            "getRunInputs",
            "getRunInputContent",
            "putRunOutput",
            "getRunKnowledge",
            "searchRunKnowledge",
            "readRunKnowledge",
            "searchRunMemory",
            "getRunTicket",
            "postRunGitToken",
            "getRunCiLogs",
            "getRunAction",
            "getRunTools",
            "callRunTool",
        }
    ),
    # The MCP and A2A doors take an API token of their scope or an OAuth token, never a session (ADR 0030);
    # the outposts' door, a request signed by an instance's key (ADR 0148), served while outposts are on.
    "doors": frozenset(
        {
            "POST /outposts/v1/enrol",
            "POST /outposts/v1/poll",
            "POST /outposts/v1/calls/{id}/answer",
            "POST /outposts/v1/calls/{id}/refuse",
            "GET /.well-known/oauth-protected-resource/{path:path}",
            "GET /.well-known/oauth-protected-resource",
            "GET /mcp",
            "POST /mcp",
            "DELETE /mcp",
            "GET /mcp/assistants/{assistant}",
            "POST /mcp/assistants/{assistant}",
            "DELETE /mcp/assistants/{assistant}",
            "GET /mcp/projects/{project}",
            "POST /mcp/projects/{project}",
            "DELETE /mcp/projects/{project}",
            "GET /a2a/orgs/{org}/.well-known/agent-card.json",
            "POST /a2a/orgs/{org}",
        }
    ),
    # What anyone may read: documents, downloads, probes.
    "public": frozenset(
        {
            "theme",
            # What an app's sign-in screen and the phone's home screen show: a name, a colour, an icon.
            "readPublicApp",
            "readAppManifest",
            "readAppIcon",
            "getMcpGatewayJwks",
            "getAssistantEmbed",
            "edition",
            "GET /edition",
            "GET /downloads/cli/manifest.json",
            "GET /downloads/cli/{name}",
            "GET /downloads/outpost/manifest.json",
            "GET /downloads/outpost/{name}",
            "GET /cli/install.sh",
            "GET /cli/install.ps1",
            "metrics",
            "healthz",
            "readyz",
            "GET /openapi.json",
            "GET /docs",
            "GET /docs/oauth2-redirect",
            "GET /redoc",
        }
    ),
}


def _served_routes(app: Any) -> list[tuple[str, str, str, bool]]:
    """(method, path, name, asks who calls) of every route the application serves.

    The walk is the application's own route tree, its included routers entered (FastAPI keeps an included
    router as one entry of `app.routes`, its routes under `original_router`), so a plugin's routes and a
    socket are in it. A route asks who calls when `current_principal` is one of its dependencies, at any
    depth, or when its endpoint or one of its dependencies calls it itself (a socket, `githubAppSetup`)."""
    from fastapi.routing import APIWebSocketRoute
    from starlette.routing import Route
    from tranibor_api.deps import current_principal

    def calls(call: Any) -> bool:
        names = getattr(getattr(call, "__code__", None), "co_names", ())
        return call is current_principal or "current_principal" in names

    def asks(dependant: Any) -> bool:
        return calls(dependant.call) or any(asks(d) for d in dependant.dependencies)

    found: list[tuple[str, str, str, bool]] = []

    def walk(routes: Any, prefix: str, asked_above: bool) -> None:
        for route in routes:
            included = getattr(route, "original_router", None)
            if included is not None:
                context = route.include_context
                above = asked_above or any(calls(d.dependency) for d in context.dependencies)
                walk(included.routes, prefix + (context.prefix or ""), above)
            elif isinstance(route, APIRoute):
                for method in sorted(route.methods - {"HEAD"}):
                    path = prefix + route.path
                    name = route.operation_id or f"{method} {path}"
                    found.append((method, path, name, asked_above or asks(route.dependant)))
            elif isinstance(route, APIWebSocketRoute):
                path = prefix + route.path
                found.append((SOCKET, path, f"{SOCKET} {path}", asked_above or asks(route.dependant)))
            elif isinstance(route, Route):
                for method in sorted((route.methods or set()) - {"HEAD"}):
                    found.append((method, prefix + route.path, f"{method} {prefix + route.path}", False))
            else:
                raise AssertionError(f"a route this walk does not know: {route!r}")

    walk(app.routes, "", False)
    # Every operation of the contract the application serves is one the walk saw.
    walked = {name for _, _, name, _ in found}
    served = {
        operation["operationId"]
        for item in app.openapi()["paths"].values()
        for operation in item.values()
        if isinstance(operation, dict) and "operationId" in operation
    }
    assert served <= walked, sorted(served - walked)
    return sorted(found)


async def _socket_refusal(app: Any, path: str, bearer: dict[str, str]) -> str | None:
    """`None` when the socket is closed with 1008 at the runner session's refusal, else what happened."""
    from .ws_support import AsgiWebSocket, Closed

    headers = {name.lower(): value for name, value in bearer.items()}
    for query in (f"project={ORG}", f"project={ORG}&session={ORG}"):
        try:
            async with AsgiWebSocket(app, f"{path}?{query}", headers):
                return f"accepted with ?{query}"
        except Closed as closed:
            if closed.code != 1008 or "runner session" not in closed.reason:
                return f"closed {closed.code} with ?{query}: {closed.reason}"
    return None


async def test_a_runner_session_opens_no_other_route(
    app: Any, org: str, daemon: AsyncClient, people: Any
) -> None:
    """Every route that asks who calls answers a runner session 403, but the enrolment and the approval: the
    person's account, their sessions, their tokens, their runner's pause and revocation, a plugin's routes
    included, and a socket closes (1008). Every other route answers its bearer as it answers a bearer nobody
    issued."""
    bearer = await _runner_session(daemon, people, Machine())
    routes = _served_routes(app)
    asking = {name for _, _, name, asks in routes if asks}
    assert {"getMe", "endMySession", "createMyToken", "listMyRunners", "revokeMyRunner"} <= asking, (
        "the walk sees the routes that matter most"
    )
    assert "githubAppSetup" in asking, "a route asking itself who calls"
    # The `software-delivery` plugin's routes, where it is installed: the nightly's core-without-plugins job
    # leaves it out (ADR 0181, round D), and the core alone serves none of them.
    plugin_routes = {"getRunDiff", "getProjectDora"} | PLUGIN_WEBHOOKS
    if SOFTWARE_DELIVERY:
        assert plugin_routes - PLUGIN_WEBHOOKS <= asking, "a plugin's routes are walked too"
    else:
        assert not plugin_routes & {name for _, _, name, _ in routes}, (
            "the plugin's routes without the plugin"
        )
    assert any(method == SOCKET for method, _, _, asks in routes if asks), "and the socket"
    assert asking & OPENED == OPENED
    unclassified = {name for _, _, name, asks in routes if not asks}
    classified = frozenset().union(*WHO_IS_NOT_ASKED.values()) | (
        PLUGIN_WEBHOOKS if SOFTWARE_DELIVERY else frozenset()
    )
    assert unclassified == classified, (
        f"not classified: {sorted(unclassified - classified)}; gone: {sorted(classified - unclassified)}"
    )
    leaks: list[str] = []
    for method, path, name, asks in routes:
        if name in OPENED:
            continue
        concrete = re.sub(r"\{[^}]+\}", ORG, path)
        if method == SOCKET:
            if (refused := await _socket_refusal(app, concrete, bearer)) is not None:
                leaks.append(f"{name}: {refused}")
            continue
        body = {} if method in {"POST", "PUT", "PATCH"} else None
        answer = await daemon.request(method, concrete, headers=bearer, json=body)
        if not asks:
            nobody = await daemon.request(method, concrete, headers=NOBODY, json=body)
            if answer.status_code != nobody.status_code:
                leaks.append(
                    f"{name}: {answer.status_code}, but {nobody.status_code} to a bearer nobody issued"
                )
            continue
        if name in REFUSED_BEFORE_WHO:
            if answer.status_code != REFUSED_BEFORE_WHO[name]:
                leaks.append(f"{name}: {answer.status_code} {answer.text[:120]}")
            continue
        if answer.status_code != 403 or answer.json().get("code") != "runner_session":
            leaks.append(f"{name}: {answer.status_code} {answer.text[:120]}")
    assert not leaks, "a runner session opened another route:\n" + "\n".join(leaks)
    # None of those refusals spent the session: it still issues its one enrolment token.
    assert (await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)).status_code == 201


async def test_a_runner_session_issues_one_enrolment_token_for_its_organisation(
    org: str, daemon: AsyncClient, people: Any
) -> None:
    """One token, in the organisation the person approved: a second, or another organisation, is 403."""
    bearer = await _runner_session(daemon, people, Machine())
    elsewhere = await daemon.post(f"{ME}/elsewhere/enrolments", headers=bearer)
    _coded(elsewhere, "runner_session", 403)
    assert (await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)).status_code == 201
    _coded(await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer), "runner_session", 403)


async def test_a_fingerprint_other_than_the_approved_one_is_409(
    org: str, daemon: AsyncClient, people: Any
) -> None:
    """Ada approved machine A's fingerprint; what enrolled is machine B. The session approves neither B with
    B's fingerprint nor B with A's: 409 `fingerprint_mismatch`, and B stays pending."""
    approved, other = Machine(), Machine()
    bearer = await _runner_session(daemon, people, approved)
    issued = await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)
    assert issued.status_code == 201, issued.text
    enrolled = await kit.enrol(issued.json()["token"], signing_key=other.signing_key)
    approval = f"{ME}/instances/{enrolled.instance.id}/approval"
    for sent in (other.fingerprint, approved.fingerprint):
        refused = await daemon.post(approval, json={"fingerprint": sent}, headers=bearer)
        _coded(refused, "fingerprint_mismatch", 409)
    from tranibor_api.db.models import OutpostInstance

    (row,) = await kit.rows_of(enrolled.outpost.slug, OutpostInstance)
    assert row.status == "pending"


async def test_a_runner_session_approves_only_the_instance_its_token_enrolled(
    org: str, daemon: AsyncClient, people: Any
) -> None:
    """Before its token, a runner session approves nothing; an instance of Ada's runner enrolled with
    another token is not its own, even with the fingerprint Ada approved."""
    machine = Machine()
    ada = await people(ADA)
    # Ada enrolled this machine's key from her console earlier; it is still pending.
    console_token = (await ada.post(f"{ME}/{ORG}/enrolments")).json()["token"]
    earlier = await kit.enrol(console_token, signing_key=machine.signing_key)
    bearer = await _runner_session(daemon, people, machine)
    approval = f"{ME}/instances/{earlier.instance.id}/approval"
    sent = {"fingerprint": machine.fingerprint}
    _coded(await daemon.post(approval, json=sent, headers=bearer), "runner_session", 403)
    # Its token issued, but not the one that enrolled this instance: still not its own.
    assert (await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)).status_code == 201
    _coded(await daemon.post(approval, json=sent, headers=bearer), "runner_session", 403)
    from tranibor_api.db.models import OutpostInstance

    (row,) = await kit.rows_of(earlier.outpost.slug, OutpostInstance)
    assert row.status == "pending"


async def test_a_runner_session_is_never_renewed_by_use(org: str, daemon: AsyncClient, people: Any) -> None:
    """Used after its last touch is stale (the point where any other surface session is renewed), its
    end and its idle limit stay where the poll put them: what a person approved is 10 minutes, not more."""
    bearer = await _runner_session(daemon, people, Machine())

    async def row() -> UserSession:
        async with session_scope(orgs="*") as session:
            return (
                await session.execute(select(UserSession).where(UserSession.kind == "runner"))
            ).scalar_one()

    before = await row()
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(UserSession)
            .where(UserSession.id == before.id)
            .values(last_seen_at=utcnow() - timedelta(minutes=2))
        )
    assert (await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)).status_code == 201
    after = await row()
    assert after.last_seen_at is not None and utcnow() - _utc(after.last_seen_at) < timedelta(minutes=1), (
        "the use was seen (the stale branch ran)"
    )
    assert _utc(after.expires_at) == _utc(before.expires_at)
    assert _utc(after.idle_expires_at) == _utc(before.idle_expires_at)  # type: ignore[arg-type]


def _utc(moment: Any) -> Any:
    return moment if moment.tzinfo else moment.replace(tzinfo=utcnow().tzinfo)


async def test_the_session_ends_after_ten_minutes(org: str, daemon: AsyncClient, people: Any) -> None:
    bearer = await _runner_session(daemon, people, Machine())
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(UserSession).where(UserSession.kind == "runner"))).scalar_one()
        expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=utcnow().tzinfo)
        assert timedelta(minutes=9) < expires - utcnow() <= timedelta(minutes=10)
        row.expires_at = utcnow() - timedelta(seconds=1)
    assert (await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)).status_code == 401


# ───────────────────────── the grant ─────────────────────────


async def test_the_person_approves_a_runner_under_a_fresh_sign_in(
    org: str, daemon: AsyncClient, people: Any
) -> None:
    """A sign-in older than 5 minutes (20, then 6) is sent to authenticate again (401 `step_up_required`),
    and the daemon is still waiting; one 4 minutes old approves. Five minutes, not ten: the runner session
    approves its instance under that same sign-in, which `approveMyRunnerInstance` wants less than 10
    minutes old, so the daemon keeps five minutes at least to enrol."""
    codes = await _start(daemon, Machine())
    for minutes in (20, 6):
        stale = await people(ADA, auth_time=int(time.time()) - minutes * 60)
        refused = await _approve(stale, codes)
        assert refused.status_code == 401, (minutes, refused.text)
        assert refused.json()["errors"][0]["error"] == "step_up_required"
        assert (await _poll(daemon, codes)).json()["error"] == "authorization_pending"
    recent = await people(ADA, auth_time=int(time.time()) - 4 * 60)
    assert (await _approve(recent, codes)).status_code == 204
    assert (await _poll(daemon, codes)).status_code == 200


async def test_a_runner_grant_names_its_organisation_and_its_fingerprint(
    org: str, daemon: AsyncClient
) -> None:
    """Without either, or with a fingerprint on another kind, the request is malformed (422)."""
    machine = Machine()
    for changes in ({"fingerprint": None}, {"org": None}, {"fingerprint": "SHA256:short"}):
        body = {"client_kind": "runner", "org": ORG, "fingerprint": machine.fingerprint} | changes
        sent = {name: value for name, value in body.items() if value is not None}
        assert (await daemon.post("/api/v1/auth/device", json=sent)).status_code == 422, changes
    cli = {"client_kind": "cli", "fingerprint": machine.fingerprint}
    assert (await daemon.post("/api/v1/auth/device", json=cli)).status_code == 422


async def test_no_runner_grant_where_personal_runners_are_off(
    org: str, daemon: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    kit.configure(monkeypatch, personal_runners="off")
    machine = Machine()
    body = {"client_kind": "runner", "org": ORG, "fingerprint": machine.fingerprint}
    assert (await daemon.post("/api/v1/auth/device", json=body)).status_code == 404


@pytest.mark.usefixtures("owner", "personal")
@pytest.mark.parametrize("door", ["loopback", "relay"])
async def test_a_personal_installation_serves_no_runner_grant(daemon: AsyncClient, door: str) -> None:
    """A personal installation enrols its runner with an owner ticket on the loopback door (ADR 0248 §10,
    ADR 0242 §4), never with a code a client started elsewhere: a runner device request is a 404 on either
    door, though personal runners are on there, so a phished approval hands no client through the relay an
    enrolment token with its door's keys and origin. The terminal's sign-in is not refused: the 404 is the
    runner kind's."""
    assert get_settings().personal_runners_on, "personal runners are on in the personal posture"
    at_the_door = {wire.header("Door"): door}
    body = {"client_kind": "runner", "org": ORG, "fingerprint": Machine().fingerprint}
    refused = await daemon.post("/api/v1/auth/device", json=body, headers=at_the_door)
    assert refused.status_code == 404, refused.text
    cli = await daemon.post("/api/v1/auth/device", json={"client_kind": "cli"}, headers=at_the_door)
    assert cli.status_code == 200, cli.text
    async with session_scope(orgs="*") as session:
        kinds = (await session.execute(select(DeviceAuthorization.client_kind))).scalars().all()
    assert kinds == ["cli"], "no runner request was written"


@pytest.mark.parametrize("kind", ["cli", "editor"])
async def test_a_developer_surface_session_neither_enrols_nor_approves_a_runner(
    org: str, daemon: AsyncClient, people: Any, kind: str
) -> None:
    """A `cli` or `editor` sign-in, whose `/device` page shows no fingerprint and asks for no fresh sign-in,
    issues no enrolment token (403 `enrolment_requires_session`) and approves no machine (403
    `approval_requires_session`), though its sign-in is a moment old; an API token issues none either. The
    person's console session does both, and the device flow's runner session (ADR 0262 §2, ADR 0248 §10)."""
    from tranibor_api.db.models import OutpostInstance

    ada = await people(ADA)
    start = await daemon.post("/api/v1/auth/device", json={"client_kind": kind, "org": ORG})
    assert start.status_code == 200, start.text
    assert (await _approve(ada, start.json())).status_code == 204
    polled = await _poll(daemon, start.json())
    assert polled.status_code == 200, polled.text
    surface = {"Authorization": f"Bearer {polled.json()['access_token']}"}
    assert (await daemon.get("/api/v1/me", headers=surface)).status_code == 200, "a person's session"

    _coded(await daemon.post(f"{ME}/{ORG}/enrolments", headers=surface), "enrolment_requires_session", 403)
    token = (await ada.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    by_token = await daemon.post(f"{ME}/{ORG}/enrolments", headers={"Authorization": f"Bearer {token}"})
    _coded(by_token, "enrolment_requires_session", 403)
    assert await kit.audit_rows("outpost.enrol") == [], "neither issued a token"

    machine = Machine()
    issued = await ada.post(f"{ME}/{ORG}/enrolments")
    assert issued.status_code == 201, issued.text
    enrolled = await kit.enrol(issued.json()["token"], signing_key=machine.signing_key)
    approval = f"{ME}/instances/{enrolled.instance.id}/approval"
    sent = {"fingerprint": machine.fingerprint}
    _coded(await daemon.post(approval, json=sent, headers=surface), "approval_requires_session", 403)
    (row,) = await kit.rows_of(enrolled.outpost.slug, OutpostInstance)
    assert row.status == "pending"
    assert (await ada.post(approval, json=sent)).status_code == 200, "her console approves it"


async def test_a_runner_session_is_listed_and_never_renewed(
    org: str, daemon: AsyncClient, people: Any
) -> None:
    """As the contract says it: the runner session is listed under My account with its kind, and its use does
    not move its end, 10 minutes from the poll."""
    bearer = await _runner_session(daemon, people, Machine())
    listed = (await (await people(ADA)).get("/api/v1/me/sessions")).json()["items"]
    assert [entry["kind"] for entry in listed if entry["kind"] == "runner"] == ["runner"]

    async def end() -> Any:
        async with session_scope(orgs="*") as session:
            row = (
                await session.execute(select(UserSession).where(UserSession.kind == "runner"))
            ).scalar_one()
            return row.expires_at, row.idle_expires_at

    before = await end()
    assert before[0] == before[1], "its idle limit is its end"
    assert (await daemon.post(f"{ME}/{ORG}/enrolments", headers=bearer)).status_code == 201
    assert await end() == before, "a use does not renew it"


async def test_a_member_of_another_organisation_does_not_approve_it(
    org: str, daemon: AsyncClient, people: Any
) -> None:
    """The grant names northwind: only a member of northwind approves it, as for any device sign-in."""
    from tranibor_api.db.models import Membership, User

    codes = await _start(daemon, Machine())
    bob = await people(BOB)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == BOB))).scalar_one()
        for membership in (
            await session.execute(select(Membership).where(Membership.user_id == user.id))
        ).scalars():
            await session.delete(membership)
    assert (await _approve(bob, codes)).status_code == 403
    assert (await _poll(daemon, codes)).json()["error"] == "authorization_pending"


async def test_a_cli_session_is_not_limited_and_is_not_a_runner_session(
    org: str, daemon: AsyncClient, people: Any
) -> None:
    """The limit is the runner kind's: a `tranibor login` session still reads the person's account."""
    start = await daemon.post("/api/v1/auth/device", json={"client_kind": "cli"})
    codes = start.json()
    assert (await _approve(await people(ADA), codes)).status_code == 204
    token = (await _poll(daemon, codes)).json()
    me = await daemon.get("/api/v1/me", headers={"Authorization": f"Bearer {token['access_token']}"})
    assert me.status_code == 200, me.text
