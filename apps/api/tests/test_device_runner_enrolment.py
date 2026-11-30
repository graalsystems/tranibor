"""A person enrols their runner with the device flow (S89-85, ADR 0248 §10, ADR 0240 §2).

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
from tranibor_contracts.outpost import fingerprint_of
from tranibor_core import utcnow

from .kits import outposts as kit
from .kits.outposts import ORG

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
        "client_name": "choregos-outpost on ada-laptop",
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
        "client_name": "choregos-outpost on ada-laptop",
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


# ───────────────────────── what the session opens ─────────────────────────


def _routes_that_ask_who_calls(app: Any) -> list[tuple[str, str, str]]:
    """(method, path, operation) of every route of the core whose dependencies resolve the caller."""
    import importlib
    import pkgutil

    import tranibor_api.routers as package
    from fastapi import APIRouter
    from tranibor_api.deps import current_principal

    def asks(dependant: Any) -> bool:
        return dependant.call is current_principal or any(asks(d) for d in dependant.dependencies)

    found: dict[tuple[str, str], str] = {}
    for module_info in pkgutil.iter_modules(package.__path__):
        module = importlib.import_module(f"{package.__name__}.{module_info.name}")
        for value in vars(module).values():
            if not isinstance(value, APIRouter):
                continue
            for route in value.routes:
                if isinstance(route, APIRoute) and asks(route.dependant):
                    for method in sorted(route.methods - {"HEAD"}):
                        found[(method, "/api/v1" + route.path)] = route.operation_id or route.name
    # Every operation of the application is one the walk saw, or none could slip past this test.
    served = {
        operation["operationId"]
        for item in app.openapi()["paths"].values()
        for operation in item.values()
        if isinstance(operation, dict) and "operationId" in operation
    }
    assert set(found.values()) <= served
    return sorted((method, path, operation) for (method, path), operation in found.items())


async def test_a_runner_session_opens_no_other_route(
    app: Any, org: str, daemon: AsyncClient, people: Any
) -> None:
    """Every route that asks who calls answers a runner session 403, but the enrolment and the approval:
    the person's account, their sessions, their tokens, their runner's pause and revocation included."""
    bearer = await _runner_session(daemon, people, Machine())
    routes = _routes_that_ask_who_calls(app)
    assert {"getMe", "endMySession", "createMyToken", "listMyRunners", "revokeMyRunner"} <= {
        operation for _, _, operation in routes
    }, "the walk sees the routes that matter most"
    opened = {operation for _, _, operation in routes} & OPENED
    assert opened == OPENED
    leaks: list[str] = []
    for method, path, operation in routes:
        if operation in OPENED:
            continue
        concrete = re.sub(r"\{[^}]+\}", ORG, path)
        body = {} if method in {"POST", "PUT", "PATCH"} else None
        answer = await daemon.request(method, concrete, headers=bearer, json=body)
        if operation in REFUSED_BEFORE_WHO:
            if answer.status_code != REFUSED_BEFORE_WHO[operation]:
                leaks.append(f"{method} {path} ({operation}): {answer.status_code} {answer.text[:120]}")
            continue
        if answer.status_code != 403 or answer.json().get("code") != "runner_session":
            leaks.append(f"{method} {path} ({operation}): {answer.status_code} {answer.text[:120]}")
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
    """A sign-in 20 minutes old is sent to authenticate again (401 `step_up_required`), and the daemon is
    still waiting; a fresh one approves."""
    codes = await _start(daemon, Machine())
    stale = await people(ADA, auth_time=int(time.time()) - 1200)
    refused = await _approve(stale, codes)
    assert refused.status_code == 401, refused.text
    assert refused.json()["errors"][0]["error"] == "step_up_required"
    assert (await _poll(daemon, codes)).json()["error"] == "authorization_pending"
    assert (await _approve(await people(ADA), codes)).status_code == 204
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
    """The limit is the runner kind's: a `choregos login` session still reads the person's account."""
    start = await daemon.post("/api/v1/auth/device", json={"client_kind": "cli"})
    codes = start.json()
    assert (await _approve(await people(ADA), codes)).status_code == 204
    token = (await _poll(daemon, codes)).json()
    me = await daemon.get("/api/v1/me", headers={"Authorization": f"Bearer {token['access_token']}"})
    assert me.status_code == 200, me.text
