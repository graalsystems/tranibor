"""Passkeys sign the owner in, and re-authenticate them, on the relay door (ADR 0242 §4, S89-14).

A personal installation reached through its relay has no identity provider: a phone paired from the computer
(S89-13) registers a passkey (WebAuthn, the relay's hostname as RP ID, user verification required, a challenge
issued to that session, taken once, valid 5 minutes), and from then on the passkey opens a session on the
relay door whose authentication time is now, or re-authenticates the current one. Either is fresh for ADR 0170
and for the sole member's decisions (ADR 0242 §3): on the relay door a `step_up_required` names the passkey. A
foreign origin, a missing user verification and a signature counter that did not go up are refused; deleting a
passkey ends the sessions it opened. Outside the personal posture, none of the six routes exists.

The authenticator is software (`kits/webauthn_authenticator.py`): a P-256 key per credential, its CBOR written
by hand, so that nothing it sends is encoded by the library the API verifies with.
"""

from __future__ import annotations

import asyncio
import pathlib
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import tranibor_contracts as contracts
from httpx import ASGITransport, AsyncClient, Response
from jsonschema import Draft202012Validator
from sqlalchemy import select, update
from tranibor_core import utcnow
from tranibor_core.owner_ticket import generate_owner_key_pair, sign_owner_ticket

from .conftest import login
from .kits import webauthn_authenticator as authenticator
from .kits.webauthn_authenticator import Credential

LOOPBACK = {"X-Tranibor-Door": "loopback"}
RELAY = {"X-Tranibor-Door": "relay"}
OWNER = "me@home.test"
RELAY_HOST = "me.relay.example"
RELAY_URL = f"https://{RELAY_HOST}"
RELAY_COOKIE = "__Host-tranibor_session"
PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
PASSKEYS = "/api/v1/me/passkeys"
REGISTRATION_OPTIONS = "/api/v1/me/passkeys/options"
SIGN_IN_OPTIONS = "/api/v1/auth/passkey/options"
SIGN_IN = "/api/v1/auth/passkey"
PASSKEY_REAUTH = "POST /api/v1/auth/passkey"
# A real P-256 point and a 16-octet secret: the keys a browser would hand over.
PUSH_P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
PUSH_AUTH = "BTBZMqHH6r4Tts7J_aSIgg"


# ───────────────────────── the installation, its computer and its phones ─────────────────────────


@pytest.fixture
def owner_key(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> bytes:
    private, public = generate_owner_key_pair()
    path = tmp_path / "owner.pub"
    path.write_bytes(public)
    monkeypatch.setenv("TRANIBOR_OWNER_PUBLIC_KEY_FILE", str(path))
    return private


@pytest.fixture
async def owner(app: Any, org: str) -> str:
    """The installation's one person, as the bootstrap writes it, in a posture recorded `personal`."""
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.personal_installation import record_posture

    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id).where(Organization.slug == org))).scalar_one()
        user = User(email=OWNER, display_name="me")
        session.add(user)
        await session.flush()
        session.add(Membership(user_id=user.id, org_id=org_id, role="org_admin"))
        assert await record_posture(session, "personal", environment="personal") == "personal"
        return str(user.id)


@pytest.fixture
def personal(app: Any, owner_key: bytes, monkeypatch: pytest.MonkeyPatch) -> Iterator[bytes]:
    """The personal posture, reachable through a relay: its public URL is the relay's https host."""
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_ENV", "personal")
    monkeypatch.setenv("TRANIBOR_DEV_LOGIN_ENABLED", "false")
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", RELAY_URL)
    monkeypatch.setenv("TRANIBOR_LOOPBACK_URL", "http://127.0.0.1:7878")
    reset_settings_cache()
    yield owner_key
    monkeypatch.undo()
    reset_settings_cache()


@pytest.fixture
async def computer(app: Any, owner: str, personal: bytes) -> AsyncIterator[AsyncClient]:
    """The owner's browser on the computer, signed in with the owner key a moment ago."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:7878") as http:
        signed_in = await http.post(
            "/api/v1/auth/owner", json={"ticket": sign_owner_ticket(personal)}, headers=LOOPBACK
        )
        assert signed_in.status_code == 204, signed_in.text
        yield http


@pytest.fixture
async def phones(app: Any) -> AsyncIterator[Any]:
    """Browsers reaching the installation through the relay: https, so that a `Secure` cookie is sent back."""
    opened: list[AsyncClient] = []

    def open_one() -> AsyncClient:
        http = AsyncClient(
            transport=ASGITransport(app=app, client=("203.0.113.7", 50000)),
            base_url=RELAY_URL,
            headers={"User-Agent": PHONE, "Origin": RELAY_URL},
        )
        opened.append(http)
        return http

    yield open_one
    for http in opened:
        await http.aclose()


@pytest.fixture
async def phone(computer: AsyncClient, phones: Any) -> AsyncClient:
    """A phone paired from the computer (S89-13): a session of the owner on the relay door."""
    http: AsyncClient = phones()
    await _pair(computer, http)
    return http


async def _pair(computer: AsyncClient, http: AsyncClient) -> None:
    created = await computer.post("/api/v1/me/device-pairings", headers=LOOPBACK)
    assert created.status_code == 201, created.text
    code = str(created.json()["url"]).split("#", 1)[1]
    paired = await http.post("/api/v1/auth/device/session", json={"code": code}, headers=RELAY)
    assert paired.status_code == 204, paired.text


async def _registration_options(http: AsyncClient) -> dict[str, Any]:
    options = await http.post(REGISTRATION_OPTIONS, headers=RELAY)
    assert options.status_code == 200, options.text
    public_key: dict[str, Any] = options.json()["public_key"]
    return public_key


async def _register(
    http: AsyncClient, name: str = "my phone", *, origin: str = RELAY_URL, **forge: Any
) -> tuple[Credential, Response]:
    """The person's browser registers a passkey: the options, `navigator.credentials.create`, its answer."""
    public_key = await _registration_options(http)
    credential, response = authenticator.create(public_key, origin=origin, **forge)
    return credential, await http.post(PASSKEYS, json={"name": name, "credential": response}, headers=RELAY)


async def _registered(http: AsyncClient, name: str = "my phone") -> Credential:
    credential, registered = await _register(http, name)
    assert registered.status_code == 201, registered.text
    return credential


async def _assertion_options(http: AsyncClient) -> dict[str, Any]:
    options = await http.post(SIGN_IN_OPTIONS, headers=RELAY)
    assert options.status_code == 200, options.text
    public_key: dict[str, Any] = options.json()["public_key"]
    return public_key


async def _sign_in(
    http: AsyncClient, credential: Credential, *, origin: str = RELAY_URL, **forge: Any
) -> Response:
    """`navigator.credentials.get` answered by `credential`, posted to the sign-in route."""
    assertion = authenticator.get(credential, await _assertion_options(http), origin=origin, **forge)
    return await http.post(SIGN_IN, json={"credential": assertion}, headers=RELAY)


def _payload(http: AsyncClient, cookie: str = RELAY_COOKIE) -> dict[str, Any]:
    from tranibor_api.config import get_settings
    from tranibor_api.security import read_session

    payload = read_session(http.cookies[cookie], get_settings())
    assert payload is not None
    return payload


def _make_stale(http: AsyncClient, minutes: int, cookie: str = RELAY_COOKIE) -> None:
    """The same recorded session, as if its authentication were `minutes` old."""
    from tranibor_api.config import get_settings
    from tranibor_api.security import sign_session

    stale = {**_payload(http, cookie), "auth_time": int(time.time()) - minutes * 60}
    (held,) = [jar for jar in http.cookies.jar if jar.name == cookie]
    http.cookies.set(cookie, sign_session(stale, get_settings()), domain=held.domain, path=held.path)


async def _record_stale(sid: str, minutes: int) -> None:
    """The session's record, as My account lists it, with an authentication `minutes` old too."""
    from tranibor_api.db.models import UserSession
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(UserSession)
            .where(UserSession.id == sid)
            .values(auth_time=utcnow() - timedelta(minutes=minutes))
        )


async def _rows(model: str) -> list[Any]:
    from tranibor_api.db import models
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(getattr(models, model)))).scalars().all())


async def _audit(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars().all()
        )


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _schema(name: str) -> Draft202012Validator:
    return Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": contracts.load_openapi()["components"]}
    )


# ───────────────────────── registration, from a session of the one person, on the relay door ───────────────


async def test_a_paired_phone_registers_a_passkey_for_the_relay_hostname(
    phone: AsyncClient, owner: str
) -> None:
    options = await phone.post(REGISTRATION_OPTIONS, headers=RELAY)
    assert options.status_code == 200, options.text
    assert options.headers["cache-control"] == "no-store"
    _schema("PasskeyRegistrationOptions").validate(options.json())
    public_key = options.json()["public_key"]
    assert public_key["rp"]["id"] == RELAY_HOST
    assert public_key["authenticatorSelection"]["userVerification"] == "required"
    assert public_key["authenticatorSelection"]["residentKey"] == "required"
    assert len(authenticator.unb64url(public_key["challenge"])) >= 16
    assert public_key["user"]["name"] == OWNER
    assert public_key["excludeCredentials"] == []

    credential, response = authenticator.create(public_key, origin=RELAY_URL)
    registered = await phone.post(PASSKEYS, json={"name": "my phone", "credential": response}, headers=RELAY)
    assert registered.status_code == 201, registered.text
    _schema("Passkey").validate(registered.json())
    assert (registered.json()["name"], registered.json()["last_used_at"]) == ("my phone", None)

    listed = await phone.get(PASSKEYS, headers=RELAY)
    assert listed.status_code == 200, listed.text
    _schema("PasskeyList").validate(listed.json())
    assert [item["id"] for item in listed.json()["items"]] == [registered.json()["id"]]
    (row,) = await _rows("Passkey")
    assert (row.user_id, row.rp_id, row.sign_count) == (owner, RELAY_HOST, 0)
    assert row.credential_id == authenticator.b64url(credential.id)
    (audited,) = await _audit("passkey.register")
    assert audited.target_id == row.id
    # A second registration excludes the passkey the person already holds.
    again = await _registration_options(phone)
    assert [item["id"] for item in again["excludeCredentials"]] == [authenticator.b64url(credential.id)]


@pytest.mark.parametrize(
    ("forge", "why"),
    [
        pytest.param({"origin": "https://evil.example"}, "origin", id="a-foreign-origin"),
        pytest.param({"origin": "http://127.0.0.1:7878"}, "origin", id="the-loopback-origin"),
        pytest.param({"rp_id": "evil.example"}, "rp", id="another-rp-id"),
        pytest.param({"user_verified": False}, "uv", id="no-user-verification"),
    ],
)
async def test_a_registration_that_does_not_verify_is_refused(
    phone: AsyncClient, forge: dict[str, Any], why: str
) -> None:
    _, refused = await _register(phone, **forge)
    assert refused.status_code == 422, (why, refused.text)
    assert await _rows("Passkey") == []


async def test_a_registration_challenge_is_taken_once_and_is_its_session_s(
    phone: AsyncClient, computer: AsyncClient, phones: Any
) -> None:
    public_key = await _registration_options(phone)
    _, response = authenticator.create(public_key, origin=RELAY_URL)
    # Another session of the same person does not register with this session's challenge.
    other: AsyncClient = phones()
    await _pair(computer, other)
    stolen = await other.post(PASSKEYS, json={"name": "x", "credential": response}, headers=RELAY)
    assert stolen.status_code == 422, stolen.text
    assert await _rows("Passkey") == []
    # Its own session registers with it, once.
    first = await phone.post(PASSKEYS, json={"name": "x", "credential": response}, headers=RELAY)
    assert first.status_code == 201, first.text
    _, second_response = authenticator.create(public_key, origin=RELAY_URL)
    replayed = await phone.post(PASSKEYS, json={"name": "y", "credential": second_response}, headers=RELAY)
    assert replayed.status_code == 422, replayed.text
    assert len(await _rows("Passkey")) == 1


async def test_a_registration_challenge_lives_five_minutes(phone: AsyncClient) -> None:
    from tranibor_api.db.models import PasskeyChallenge
    from tranibor_api.db.session import session_scope

    public_key = await _registration_options(phone)
    (challenge,) = await _rows("PasskeyChallenge")
    lifetime = _aware(challenge.expires_at) - _aware(challenge.created_at)
    assert abs(lifetime - timedelta(minutes=5)) < timedelta(seconds=2)
    async with session_scope(orgs="*") as session:
        await session.execute(update(PasskeyChallenge).values(expires_at=utcnow() - timedelta(seconds=1)))
    _, response = authenticator.create(public_key, origin=RELAY_URL)
    late = await phone.post(PASSKEYS, json={"name": "x", "credential": response}, headers=RELAY)
    assert late.status_code == 422, late.text
    assert await _rows("Passkey") == []


async def test_a_refused_registration_spends_its_challenge(phone: AsyncClient) -> None:
    """A registration that does not verify takes its challenge all the same: the same options, answered again
    from the right origin, register nothing."""
    public_key = await _registration_options(phone)
    _, forged = authenticator.create(public_key, origin="https://evil.example")
    refused = await phone.post(PASSKEYS, json={"name": "x", "credential": forged}, headers=RELAY)
    assert refused.status_code == 422, refused.text
    assert await _rows("PasskeyChallenge") == []
    _, honest = authenticator.create(public_key, origin=RELAY_URL)
    again = await phone.post(PASSKEYS, json={"name": "x", "credential": honest}, headers=RELAY)
    assert again.status_code == 422, again.text
    assert await _rows("Passkey") == []
    assert len(await _audit("passkey.registration_refused")) == 2


async def test_the_credential_named_must_be_the_one_attested(phone: AsyncClient) -> None:
    public_key = await _registration_options(phone)
    _, response = authenticator.create(public_key, origin=RELAY_URL)
    response["id"] = response["rawId"] = authenticator.b64url(b"another credential id")
    refused = await phone.post(PASSKEYS, json={"name": "x", "credential": response}, headers=RELAY)
    assert refused.status_code == 422, refused.text
    assert await _rows("Passkey") == []


async def test_the_same_credential_is_not_registered_twice(phone: AsyncClient) -> None:
    credential = await _registered(phone)
    public_key = await _registration_options(phone)
    # The authenticator answers with the credential it already holds (an `excludeCredentials` ignored).
    _, response = authenticator.create(public_key, origin=RELAY_URL, credential=credential)
    again = await phone.post(PASSKEYS, json={"name": "again", "credential": response}, headers=RELAY)
    assert again.status_code == 409, again.text
    assert len(await _rows("Passkey")) == 1


async def test_registration_is_refused_on_the_loopback_door(computer: AsyncClient) -> None:
    for path in (REGISTRATION_OPTIONS, PASSKEYS):
        refused = await computer.post(path, json={"name": "x", "credential": {}}, headers=LOOPBACK)
        assert refused.status_code == 404, (path, refused.text)
    assert await _rows("PasskeyChallenge") == []


async def _surface_bearer(owner: str) -> str:
    """A developer surface's bearer for the owner (`tranibor login`, ADR 0154 §6), signed in a moment ago."""
    from tranibor_api.browser_sessions import surface_credential
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import UserSession
    from tranibor_api.db.session import session_scope

    now = utcnow()
    async with session_scope(orgs="*") as session:
        row = UserSession(
            user_id=owner,
            channel="device",
            kind="cli",
            client_name="a terminal",
            auth_time=now,
            expires_at=now + timedelta(hours=1),
            idle_expires_at=now + timedelta(hours=1),
        )
        session.add(row)
        await session.flush()
        return surface_credential(row, get_settings())


async def test_registration_needs_the_person_s_console_session(
    app: Any, phone: AsyncClient, owner: str
) -> None:
    """An API token and a developer surface's bearer manage no passkey: neither registers, lists nor deletes
    one (a deletion would end every session the passkey opened)."""
    await _registered(phone)
    (passkey,) = (await phone.get(PASSKEYS, headers=RELAY)).json()["items"]
    token = await phone.post("/api/v1/me/tokens", json={"name": "script"}, headers=RELAY)
    assert token.status_code == 201, token.text
    bearers = {
        "an API token": token.json()["token"],
        "a developer surface's bearer": await _surface_bearer(owner),
    }
    # A body of the right shape, so that the route itself answers.
    shaped = {"id": "AAAA", "rawId": "AAAA", "type": "public-key", "response": {}}
    async with AsyncClient(transport=ASGITransport(app=app), base_url=RELAY_URL) as script:
        for what, value in bearers.items():
            bearer = {**RELAY, "Authorization": f"Bearer {value}"}
            assert (await script.get("/api/v1/me", headers=bearer)).status_code == 200, what
            for refused in (
                await script.post(REGISTRATION_OPTIONS, headers=bearer),
                await script.post(PASSKEYS, json={"name": "x", "credential": shaped}, headers=bearer),
                await script.get(PASSKEYS, headers=bearer),
                await script.delete(f"{PASSKEYS}/{passkey['id']}", headers=bearer),
            ):
                assert refused.status_code == 401, (what, refused.request.method, refused.text)
                assert "in the console" in refused.json()["detail"], (what, refused.text)
        signed_out = await script.post(REGISTRATION_OPTIONS, headers=RELAY)
        assert signed_out.status_code == 401, signed_out.text
    assert len(await _rows("Passkey")) == 1
    assert await _rows("PasskeyChallenge") == []


async def test_a_stale_sign_in_registers_no_passkey(phone: AsyncClient) -> None:
    """ADR 0242 §3, never without a fresh authentication: a session whose sign-in is older than 10 minutes (a
    phone left unlocked, a cookie taken) registers no passkey, which would then sign in afresh from anywhere
    and outlive the session. Checked at both steps, since the sign-in may go stale during the ceremony; the
    step-up names the relay door's way, and a passkey re-authentication then registers."""
    credential = await _registered(phone, "the first")
    public_key = await _registration_options(phone)  # issued while the sign-in is fresh
    _, answer = authenticator.create(public_key, origin=RELAY_URL)
    _make_stale(phone, 30)
    for refused in (
        await phone.post(PASSKEYS, json={"name": "a second", "credential": answer}, headers=RELAY),
        await phone.post(REGISTRATION_OPTIONS, headers=RELAY),
    ):
        assert refused.status_code == 401, refused.text
        assert refused.json()["errors"] == [{"error": "step_up_required", "reauth": PASSKEY_REAUTH}]
        assert "registering a passkey" in refused.json()["detail"]
    assert [row.name for row in await _rows("Passkey")] == ["the first"]
    assert len(await _rows("PasskeyChallenge")) == 1, "the stale session was issued no challenge"
    assert len(await _audit("passkey.register")) == 1

    assert (await _sign_in(phone, credential)).status_code == 204
    await _registered(phone, "a second")
    assert sorted(row.name for row in await _rows("Passkey")) == ["a second", "the first"]


async def test_a_stale_sign_in_removes_no_passkey(computer: AsyncClient, phone: AsyncClient) -> None:
    """Removing a passkey ends the sessions it opened: a stale session does it on neither door, and the
    step-up names each door's way to authenticate again."""
    credential = await _registered(phone)
    (passkey,) = (await phone.get(PASSKEYS, headers=RELAY)).json()["items"]
    _make_stale(phone, 30)
    _make_stale(computer, 30, "tranibor_session")
    for http, headers, again in ((phone, RELAY, PASSKEY_REAUTH), (computer, LOOPBACK, "tranibor local open")):
        refused = await http.delete(f"{PASSKEYS}/{passkey['id']}", headers=headers)
        assert refused.status_code == 401, refused.text
        assert refused.json()["errors"] == [{"error": "step_up_required", "reauth": again}]
        assert "removing a passkey" in refused.json()["detail"]
    assert len(await _rows("Passkey")) == 1
    assert await _audit("passkey.delete") == []
    assert (await _sign_in(phone, credential)).status_code == 204
    assert (await phone.delete(f"{PASSKEYS}/{passkey['id']}", headers=RELAY)).status_code == 204
    assert await _rows("Passkey") == []


async def test_registration_needs_the_installation_s_one_person(phone: AsyncClient, phones: Any) -> None:
    """A relay session of anyone but the one person (none can be opened in the posture: one is forged here)
    registers nothing, even with a challenge the owner's own session was issued."""
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import User, UserSession
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import sign_session

    owner_options = await _registration_options(phone)
    async with session_scope(orgs="*") as session:
        someone = User(email="someone@home.test", display_name="someone")
        session.add(someone)
        await session.flush()
        opened = UserSession(user_id=someone.id, channel="pairing", expires_at=utcnow() + timedelta(hours=1))
        session.add(opened)
        await session.flush()
        claims = {
            "sub": someone.id,
            "iat": int(time.time()),
            "exp": int(time.time()) + 3600,
            "sid": opened.id,
        }
    other: AsyncClient = phones()
    other.cookies.set(
        RELAY_COOKIE, sign_session({**claims, "door": "relay"}, get_settings()), domain=RELAY_HOST
    )
    assert (await other.get("/api/v1/me", headers=RELAY)).json()["email"] == "someone@home.test"
    refused = await other.post(REGISTRATION_OPTIONS, headers=RELAY)
    assert refused.status_code == 401, refused.text
    assert "one person" in refused.json()["detail"]
    _, response = authenticator.create(owner_options, origin=RELAY_URL)
    posted = await other.post(PASSKEYS, json={"name": "x", "credential": response}, headers=RELAY)
    assert posted.status_code == 401, posted.text
    assert await _rows("Passkey") == []
    assert len(await _rows("PasskeyChallenge")) == 1  # the owner's, untouched


async def test_without_a_relay_hostname_no_passkey_is_offered(
    phone: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    # Without a relay hostname the relay's origin is no console origin any more: a client that names none.
    del phone.headers["Origin"]
    # An https address that names an IP is no RP ID either (WebAuthn §5.1.3), IPv4 or IPv6.
    for public in (
        "http://localhost:3000",
        "http://127.0.0.1:7878",
        "https://",
        "https://203.0.113.5",
        "https://[2001:db8::1]",
    ):
        monkeypatch.setenv("TRANIBOR_PUBLIC_URL", public)
        reset_settings_cache()
        assert (await phone.post(REGISTRATION_OPTIONS, headers=RELAY)).status_code == 404, public
        assert (await phone.post(SIGN_IN_OPTIONS, headers=RELAY)).status_code == 404, public
        methods = (await phone.get("/api/v1/auth/methods", headers=RELAY)).json()
        assert "passkey" not in methods["methods"], public
    assert await _rows("PasskeyChallenge") == []


# ───────────────────────── a passkey signs in on the relay door ─────────────────────────


async def test_a_passkey_opens_a_relay_session_whose_authentication_is_now(
    app: Any, phone: AsyncClient, phones: Any, owner: str
) -> None:
    credential = await _registered(phone)
    browser: AsyncClient = phones()
    before = int(time.time())
    signed_in = await _sign_in(browser, credential)
    assert signed_in.status_code == 204, signed_in.text
    assert signed_in.headers["cache-control"] == "no-store"
    (cookie,) = signed_in.headers.get_list("set-cookie")
    assert cookie.startswith(f"{RELAY_COOKIE}=") and "; Secure" in cookie and "Domain" not in cookie
    me = await browser.get("/api/v1/me", headers=RELAY)
    assert me.status_code == 200, me.text
    assert me.json()["email"] == OWNER
    payload = _payload(browser)
    assert payload["door"] == "relay" and payload["auth_time"] >= before
    listed = (await browser.get("/api/v1/me/sessions", headers=RELAY)).json()["items"]
    (mine,) = [row for row in listed if row["current"]]
    assert (mine["channel"], mine["kind"]) == ("passkey", "browser")
    assert mine["auth_time"] is not None
    (row,) = await _rows("Passkey")
    assert row.sign_count == 1 and row.last_used_at is not None
    assert (await phone.get(PASSKEYS, headers=RELAY)).json()["items"][0]["last_used_at"] is not None
    logins = [
        entry for entry in await _audit("auth.login") if (entry.payload or {}).get("canal") == "passkey"
    ]
    assert len(logins) == 1
    # The relay door's cookie opens nothing on the loopback door.
    value = browser.cookies[RELAY_COOKIE]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:7878") as other:
        for name in ("tranibor_session", RELAY_COOKIE):
            assert (
                await other.get("/api/v1/me", headers={**LOOPBACK, "Cookie": f"{name}={value}"})
            ).status_code == 401


async def test_the_assertion_options_ask_for_user_verification_on_the_relay_host(
    phone: AsyncClient, phones: Any
) -> None:
    await _registered(phone)
    answer = await phones().post(SIGN_IN_OPTIONS, headers=RELAY)
    assert answer.status_code == 200, answer.text
    assert answer.headers["cache-control"] == "no-store"
    _schema("PasskeyAssertionOptions").validate(answer.json())
    public_key = answer.json()["public_key"]
    assert (public_key["rpId"], public_key["userVerification"]) == (RELAY_HOST, "required")
    assert len(authenticator.unb64url(public_key["challenge"])) >= 16


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param({"origin": "https://evil.example"}, id="a-foreign-origin"),
        pytest.param({"origin": f"https://{RELAY_HOST}:8443"}, id="another-port"),
        pytest.param({"origin": "http://127.0.0.1:7878"}, id="the-loopback-origin"),
        pytest.param({"user_verified": False}, id="no-user-verification"),
        pytest.param({"cross_origin": True}, id="a-cross-origin-frame"),
        pytest.param({"user_handle": b"someone-else"}, id="another-user-handle"),
        # A discoverable sign-in names no account: the authenticator's user handle is what names the person
        # (WebAuthn §7.2 step 6), so an assertion without one is refused, as the console would send it.
        pytest.param({"without_user_handle": True}, id="no-user-handle"),
        pytest.param({"user_handle": b""}, id="an-empty-user-handle"),
    ],
)
async def test_an_assertion_that_does_not_verify_opens_nothing(
    phone: AsyncClient, phones: Any, forge: dict[str, Any]
) -> None:
    credential = await _registered(phone)
    browser: AsyncClient = phones()
    refused = await _sign_in(browser, credential, **forge)
    assert refused.status_code == 401, refused.text
    assert not refused.headers.get_list("set-cookie")
    assert (await browser.get("/api/v1/me", headers=RELAY)).status_code == 401
    (row,) = await _rows("Passkey")
    assert (row.sign_count, row.last_used_at) == (0, None)


async def test_a_cloned_authenticator_s_counter_is_refused(phone: AsyncClient, phones: Any) -> None:
    credential = await _registered(phone)
    copy = credential.clone()
    assert (await _sign_in(phones(), credential)).status_code == 204  # counter 1
    assert (await _sign_in(phones(), credential)).status_code == 204  # counter 2
    # The copy, made when the counter was 0, sends 1, then 2: neither goes past what the platform saw.
    for _ in range(2):
        cloned = await _sign_in(phones(), copy)
        assert cloned.status_code == 401, cloned.text
        assert not cloned.headers.get_list("set-cookie")
    regressed = await _sign_in(phones(), credential, sign_count=0)
    assert regressed.status_code == 401, regressed.text
    (row,) = await _rows("Passkey")
    assert row.sign_count == 2
    # The authenticator itself goes on.
    assert (await _sign_in(phones(), credential, sign_count=3)).status_code == 204


async def test_an_assertion_challenge_is_taken_once(phone: AsyncClient, phones: Any) -> None:
    """An authenticator without a counter (always 0, as WebAuthn allows): the challenge alone refuses a
    replay."""
    credential = await _registered(phone)
    public_key = await _assertion_options(phones())
    assertion = authenticator.get(credential, public_key, origin=RELAY_URL, sign_count=0)
    assert (await phones().post(SIGN_IN, json={"credential": assertion}, headers=RELAY)).status_code == 204
    replayed = await phones().post(SIGN_IN, json={"credential": assertion}, headers=RELAY)
    assert replayed.status_code == 401, replayed.text
    assert not replayed.headers.get_list("set-cookie")


async def test_two_assertions_on_one_challenge_at_once_open_one_session(
    phone: AsyncClient, phones: Any
) -> None:
    credential = await _registered(phone)
    public_key = await _assertion_options(phones())
    assertion = authenticator.get(credential, public_key, origin=RELAY_URL, sign_count=0)
    answers = await asyncio.gather(
        *(phones().post(SIGN_IN, json={"credential": assertion}, headers=RELAY) for _ in range(2))
    )
    assert sorted(answer.status_code for answer in answers) == [204, 401]
    opened = [row for row in await _rows("UserSession") if row.channel == "passkey"]
    assert len(opened) == 1


async def test_a_counter_that_moved_since_it_was_read_is_refused(
    phone: AsyncClient, phones: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two assertions racing on one counter value: the loser read the stored counter before the winner wrote
    it. The verification then passes on what it read, and only the conditional UPDATE, which compares with
    the counter as it is when written, refuses. The race is staged deterministically, on SQLite as on
    PostgreSQL: the winner's 5 is stored, and the library is handed the 0 that was read before it."""
    import tranibor_api.passkeys as module
    from tranibor_api.db.models import Passkey
    from tranibor_api.db.session import session_scope

    credential = await _registered(phone)
    real = module.verify_authentication_response
    read: list[int] = []

    def read_before_the_winner_wrote(**arguments: Any) -> Any:
        read.append(arguments["credential_current_sign_count"])
        return real(**{**arguments, "credential_current_sign_count": 0})

    monkeypatch.setattr(module, "verify_authentication_response", read_before_the_winner_wrote)
    async with session_scope(orgs="*") as session:
        await session.execute(update(Passkey).values(sign_count=5))
    browser: AsyncClient = phones()
    raced = await _sign_in(browser, credential, sign_count=5)
    assert read == [5], "the stored counter was read"
    assert raced.status_code == 401, raced.text
    assert not raced.headers.get_list("set-cookie")
    assert (await browser.get("/api/v1/me", headers=RELAY)).status_code == 401
    assert [row for row in await _rows("UserSession") if row.channel == "passkey"] == []
    (refusal,) = await _audit("passkey.refused")
    assert "raced" in refusal.payload["reason"]
    (row,) = await _rows("Passkey")
    assert (row.sign_count, row.last_used_at) == (5, None)


async def test_two_assertions_with_one_counter_value_at_once_open_one_session(
    phone: AsyncClient, phones: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A credential and its copy, each answering its own challenge with counter 1, posted together: one opens
    a session. On PostgreSQL (`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`) the two requests are made to meet once each
    has taken its challenge, so that both read counter 0 before either writes: the second's conditional
    UPDATE waits for the first's row lock, then finds 1 and writes nothing. On SQLite, which serialises
    writers, the second cannot take its challenge before the first commits, reads the first's 1, and the
    library refuses it: there the test passes without the UPDATE's condition
    (`test_a_counter_that_moved_since_it_was_read_is_refused` holds that on both)."""
    import tranibor_api.passkeys as module

    from .conftest import SUITE_ON_POSTGRES

    credential = await _registered(phone)
    copy = credential.clone()
    if SUITE_ON_POSTGRES:
        real_take = module.take_challenge
        arrived: list[None] = []
        both = asyncio.Event()

        async def take_then_meet(*arguments: Any, **named: Any) -> None:
            await real_take(*arguments, **named)
            arrived.append(None)
            if len(arrived) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 10)

        monkeypatch.setattr(module, "take_challenge", take_then_meet)
    first, second = phones(), phones()
    assertions = [
        authenticator.get(credential, await _assertion_options(first), origin=RELAY_URL),
        authenticator.get(copy, await _assertion_options(second), origin=RELAY_URL),
    ]
    answers = await asyncio.gather(
        *(
            http.post(SIGN_IN, json={"credential": assertion}, headers=RELAY)
            for http, assertion in zip((first, second), assertions, strict=True)
        )
    )
    assert sorted(answer.status_code for answer in answers) == [204, 401]
    assert len([row for row in await _rows("UserSession") if row.channel == "passkey"]) == 1
    (row,) = await _rows("Passkey")
    assert row.sign_count == 1


async def test_a_refused_assertion_spends_its_challenge(phone: AsyncClient, phones: Any) -> None:
    """An assertion that does not verify takes its challenge all the same, and is audited: the same options,
    answered again from the right origin, open nothing. The counter is 0 both times (an authenticator without
    one), so only the spent challenge refuses the second."""
    credential = await _registered(phone)
    browser: AsyncClient = phones()
    public_key = await _assertion_options(browser)
    forged = authenticator.get(credential, public_key, origin="https://evil.example", sign_count=0)
    refused = await browser.post(SIGN_IN, json={"credential": forged}, headers=RELAY)
    assert refused.status_code == 401, refused.text
    (audited,) = await _audit("passkey.refused")
    assert audited.payload["reason"]
    honest = authenticator.get(credential, public_key, origin=RELAY_URL, sign_count=0)
    again = await browser.post(SIGN_IN, json={"credential": honest}, headers=RELAY)
    assert again.status_code == 401, again.text
    assert not again.headers.get_list("set-cookie")
    assert len(await _audit("passkey.refused")) == 2
    assert [row for row in await _rows("UserSession") if row.channel == "passkey"] == []


async def test_a_registration_challenge_signs_nobody_in(phone: AsyncClient, phones: Any) -> None:
    """A challenge is taken for the ceremony it was issued for: an assertion naming a registration's challenge
    is refused and leaves it to the registration."""
    from tranibor_api.passkeys import REGISTER

    credential = await _registered(phone)
    public_key = await _registration_options(phone)
    browser: AsyncClient = phones()
    borrowed = {"challenge": public_key["challenge"], "rpId": RELAY_HOST}
    assertion = authenticator.get(credential, borrowed, origin=RELAY_URL, sign_count=0)
    refused = await browser.post(SIGN_IN, json={"credential": assertion}, headers=RELAY)
    assert refused.status_code == 401, refused.text
    assert (await browser.get("/api/v1/me", headers=RELAY)).status_code == 401
    assert [row.purpose for row in await _rows("PasskeyChallenge")] == [REGISTER]


async def test_an_assertion_challenge_lives_five_minutes(phone: AsyncClient, phones: Any) -> None:
    from tranibor_api.db.models import PasskeyChallenge
    from tranibor_api.db.session import session_scope

    credential = await _registered(phone)
    browser: AsyncClient = phones()
    public_key = await _assertion_options(browser)
    async with session_scope(orgs="*") as session:
        await session.execute(update(PasskeyChallenge).values(expires_at=utcnow() - timedelta(seconds=1)))
    late = authenticator.get(credential, public_key, origin=RELAY_URL)
    refused = await browser.post(SIGN_IN, json={"credential": late}, headers=RELAY)
    assert refused.status_code == 401, refused.text


async def test_a_passkey_registered_for_another_relay_does_not_sign_in(
    phone: AsyncClient, phones: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A person who changes relays registers their passkeys again: the old one names the old RP ID."""
    from tranibor_api.config import reset_settings_cache

    credential = await _registered(phone)
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", "https://me.other-relay.example")
    reset_settings_cache()
    browser: AsyncClient = phones()
    browser.headers["Origin"] = "https://me.other-relay.example"
    # The authenticator follows the options' RP ID: only the platform's record of the passkey refuses it.
    refused = await _sign_in(browser, credential, origin="https://me.other-relay.example")
    assert refused.status_code == 401, refused.text


async def test_a_passkey_of_someone_but_the_installation_s_person_opens_nothing(
    phone: AsyncClient, phones: Any
) -> None:
    from tranibor_api.db.models import Passkey, User
    from tranibor_api.db.session import session_scope

    stranger, _ = authenticator.create(await _registration_options(phone), origin=RELAY_URL)
    async with session_scope(orgs="*") as session:
        machine = User(email="machine@home.test", display_name="machine", is_service=True)
        session.add(machine)
        await session.flush()
        stranger.user_handle = machine.id.encode()
        session.add(
            Passkey(
                user_id=machine.id,
                name="a machine's",
                credential_id=authenticator.b64url(stranger.id),
                public_key=stranger.cose_public_key(),
                rp_id=RELAY_HOST,
            )
        )
    browser: AsyncClient = phones()
    refused = await _sign_in(browser, stranger)
    assert refused.status_code == 401, refused.text
    assert (await browser.get("/api/v1/me", headers=RELAY)).status_code == 401


async def test_an_unknown_passkey_is_refused_without_saying_why(phone: AsyncClient, phones: Any) -> None:
    await _registered(phone)
    stranger, _ = authenticator.create(await _registration_options(phone), origin=RELAY_URL)
    refused = await _sign_in(phones(), stranger)
    assert refused.status_code == 401, refused.text
    origin = await _sign_in(phones(), stranger, origin="https://evil.example")
    assert refused.json()["detail"] == origin.json()["detail"]


async def test_the_sign_in_is_refused_on_the_loopback_door(computer: AsyncClient, phone: AsyncClient) -> None:
    credential = await _registered(phone)
    assert (await computer.post(SIGN_IN_OPTIONS, headers=LOOPBACK)).status_code == 404
    assertion = authenticator.get(credential, await _assertion_options(phone), origin=RELAY_URL)
    refused = await computer.post(SIGN_IN, json={"credential": assertion}, headers=LOOPBACK)
    assert refused.status_code == 404, refused.text


async def test_the_relay_door_names_passkey(computer: AsyncClient) -> None:
    relay = (await computer.get("/api/v1/auth/methods", headers=RELAY)).json()
    assert relay == {"posture": "personal", "door": "relay", "methods": ["device_pairing", "passkey"]}
    _schema("AuthMethods").validate(relay)
    loopback = (await computer.get("/api/v1/auth/methods", headers=LOOPBACK)).json()
    assert loopback["methods"] == ["owner"]


# ───────────────────────── a passkey re-authenticates, and that is fresh for an approval ───────────────────


async def _project(computer: AsyncClient) -> str:
    created = await computer.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "notes", "name": "Notes", "config": {"slug": "notes", "org": "northwind"}},
        headers=LOOPBACK,
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _action_of_my_agent(owner: str, project_id: str) -> str:
    """A governed action the person's own agent proposed: they approve it alone, freshly (ADR 0242 §3)."""
    from tranibor_api.db.models import Action, Agent, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(Agent(org_id=org_id, slug="helper", display_name="helper", owner_id=owner))
        row = Action(
            org_id=org_id,
            project_id=project_id,
            origin="tool",
            kind="net.firewall_rule",
            title="Open port 443",
            effects=[],
            proposed_by={"kind": "agent", "id": "agent:helper"},
            approval={"approvers": [{"role": "project_owner", "min": 1}], "separation_of_duties": True},
            status="pending_approval",
        )
        session.add(row)
        await session.flush()
        return str(row.id)


async def test_a_passkey_re_authentication_makes_a_stale_approval_pass(
    computer: AsyncClient, phone: AsyncClient, owner: str
) -> None:
    credential = await _registered(phone)
    project_id = await _project(computer)
    action_id = await _action_of_my_agent(owner, project_id)
    decision = f"/api/v1/projects/{project_id}/actions/{action_id}/decision"
    sid = _payload(phone)["sid"]
    _make_stale(phone, 30)
    await _record_stale(sid, 30)

    refused = await phone.post(decision, json={"decision": "approve"}, headers=RELAY)
    assert refused.status_code == 401, refused.text
    (asked,) = refused.json()["errors"]
    # On the relay door the step-up names the passkey, never an identity provider: this installation has none.
    assert asked == {"error": "step_up_required", "reauth": PASSKEY_REAUTH}

    before = int(time.time())
    reauthenticated = await _sign_in(phone, credential)
    assert reauthenticated.status_code == 204, reauthenticated.text
    payload = _payload(phone)
    # The same session, re-authenticated: not a second one. Its record says when, as My account lists it.
    assert payload["sid"] == sid and payload["auth_time"] >= before
    assert [row.id for row in await _rows("UserSession") if row.channel == "passkey"] == []
    (recorded,) = [row for row in await _rows("UserSession") if row.id == sid]
    assert _aware(recorded.auth_time).timestamp() >= before

    approved = await phone.post(decision, json={"decision": "approve"}, headers=RELAY)
    assert approved.status_code == 200, approved.text
    (entry,) = approved.json()["decisions"]
    assert entry["sole_member"] is True and entry["auth_age_seconds"] < 60
    assert await _audit("auth.reauthenticate")


@pytest.mark.parametrize("how", ["ended", "expired"])
async def test_a_passkey_opens_a_new_session_beside_one_that_no_longer_holds(
    phone: AsyncClient, phones: Any, how: str
) -> None:
    """The cookie of a session ended from My account, or past its expiry, is re-authenticated by nothing: the
    passkey opens a new session instead, and the old one stays ended."""
    from tranibor_api.db.models import UserSession
    from tranibor_api.db.session import session_scope

    credential = await _registered(phone)
    browser: AsyncClient = phones()
    assert (await _sign_in(browser, credential)).status_code == 204
    old = _payload(browser)["sid"]
    if how == "ended":
        ended = await phone.delete(f"/api/v1/me/sessions/{old}", headers=RELAY)
        assert ended.status_code == 204, ended.text
    else:
        async with session_scope(orgs="*") as session:
            await session.execute(
                update(UserSession)
                .where(UserSession.id == old)
                .values(expires_at=utcnow() - timedelta(seconds=1))
            )
    assert (await browser.get("/api/v1/me", headers=RELAY)).status_code == 401
    assert _payload(browser)["sid"] == old, "the browser still sends the old session's cookie"

    signed_in = await _sign_in(browser, credential)
    assert signed_in.status_code == 204, signed_in.text
    assert _payload(browser)["sid"] != old
    assert (await browser.get("/api/v1/me", headers=RELAY)).status_code == 200
    assert await _audit("auth.reauthenticate") == []
    assert len([row for row in await _rows("UserSession") if row.channel == "passkey"]) == 2


async def _waiting_step(computer: AsyncClient, project_id: str) -> tuple[str, str]:
    """A work item waiting for its product owners' approval (`default-request`'s `t-approve-brief`)."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    created = await computer.post(
        f"/api/v1/projects/{project_id}/work-items", json={"title": "A brief to approve"}, headers=LOOPBACK
    )
    assert created.status_code == 201, created.text
    item_id = str(created.json()["id"])
    async with session_scope(orgs="*") as session:
        row = HumanRequest(
            work_item_id=item_id,
            project_id=project_id,
            transition_id="t-approve-brief",
            kind="approval",
            payload={"summary": "Approve the brief?"},
            requested_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        return item_id, str(row.id)


async def test_a_passkey_re_authentication_is_fresh_for_the_organisation_s_approval_freshness(
    computer: AsyncClient, phone: AsyncClient
) -> None:
    """ADR 0170, through the relay door: an organisation asking for an authentication less than 5 minutes old
    to approve. A sign-in 7 minutes old meets the sole member's 10 (ADR 0242 §3) but not the organisation's
    5: the refusal is the organisation's, names the relay door's way to authenticate again (the door of the
    principal the API builds from the phone's cookie), and the passkey's re-authentication meets it."""
    from tranibor_api.db.models import HumanRequest, Organization
    from tranibor_api.db.session import session_scope

    credential = await _registered(phone)
    project_id = await _project(computer)
    item_id, request_id = await _waiting_step(computer, project_id)
    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        organisation.settings = {**(organisation.settings or {}), "approval_freshness_s": 300}
    decision = f"/api/v1/work-items/{item_id}/decisions"
    _make_stale(phone, 7)

    refused = await phone.post(decision, json={"kind": "approve"}, headers=RELAY)
    assert refused.status_code == 401, refused.text
    detail = refused.json()["detail"]
    assert detail.startswith("approval_freshness: northwind requires an authentication less than 5 min")
    assert detail.endswith(f"sign in again ({PASSKEY_REAUTH})"), detail
    async with session_scope(orgs="*") as session:
        waiting = await session.get(HumanRequest, request_id)
        assert waiting is not None and waiting.decided_at is None

    assert (await _sign_in(phone, credential)).status_code == 204
    approved = await phone.post(decision, json={"kind": "approve"}, headers=RELAY)
    assert approved.status_code == 202, approved.text


@pytest.mark.parametrize(
    ("door", "again"),
    [
        pytest.param("relay", PASSKEY_REAUTH, id="the-relay-door"),
        pytest.param("loopback", "tranibor local open", id="the-loopback-door"),
        pytest.param(None, "GET /api/v1/auth/login?reauth=1", id="no-door"),
    ],
)
async def test_an_extension_s_reauth_refusal_names_the_door_s_way(
    app: Any, door: str | None, again: str
) -> None:
    """An extension's gesture check that asks for a new sign-in (`GestureRefused(..., "reauth")`, ADR 0170):
    the 401 names the way of the door the session's cookie came through; without a door, the identity
    provider's."""
    from types import SimpleNamespace

    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.extensions import (
        GestureRefused,
        GestureRequest,
        check_gesture,
        declare_gesture_check,
        reset_gesture_checks,
    )

    def stale(session: Any, request: GestureRequest) -> None:
        raise GestureRefused("approving takes a recent sign-in", "reauth")

    declare_gesture_check("workitem.decision", "freshness", stale)
    principal = SimpleNamespace(authenticated_at=int(time.time()), door=door)
    try:
        async with session_scope(orgs="*") as session:
            with pytest.raises(ApiError) as refused:
                await check_gesture(session, GestureRequest("workitem.decision", "northwind", principal, {}))
    finally:
        reset_gesture_checks()
    assert refused.value.status_code == 401
    assert refused.value.detail == f"freshness: approving takes a recent sign-in — sign in again ({again})"


async def test_the_loopback_door_s_step_up_names_the_owner_ticket(computer: AsyncClient, owner: str) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.security import read_session, sign_session

    project_id = await _project(computer)
    action_id = await _action_of_my_agent(owner, project_id)
    payload = read_session(computer.cookies["tranibor_session"], get_settings())
    assert payload is not None
    (held,) = [cookie for cookie in computer.cookies.jar if cookie.name == "tranibor_session"]
    computer.cookies.set(
        "tranibor_session",
        sign_session({**payload, "auth_time": int(time.time()) - 1800}, get_settings()),
        domain=held.domain,
        path=held.path,
    )
    refused = await computer.post(
        f"/api/v1/projects/{project_id}/actions/{action_id}/decision",
        json={"decision": "approve"},
        headers=LOOPBACK,
    )
    assert refused.status_code == 401, refused.text
    assert refused.json()["errors"] == [{"error": "step_up_required", "reauth": "tranibor local open"}]


# ───────────────────────── deleting a passkey ends the sessions it opened ─────────────────────────


async def test_deleting_a_passkey_ends_the_sessions_it_opened(
    computer: AsyncClient, phone: AsyncClient, phones: Any
) -> None:
    credential = await _registered(phone)
    (passkey,) = (await phone.get(PASSKEYS, headers=RELAY)).json()["items"]
    first: AsyncClient = phones()
    second: AsyncClient = phones()
    assert (await _sign_in(first, credential)).status_code == 204
    assert (await _sign_in(second, credential)).status_code == 204
    # Another paired phone, whose stale sign-in the passkey re-authenticated: its freshness is the passkey's.
    confirmed: AsyncClient = phones()
    await _pair(computer, confirmed)
    _make_stale(confirmed, 30)
    assert (await _sign_in(confirmed, credential)).status_code == 204

    # From a session the passkey opened: that session ends too, and its cookie is cleared.
    deleted = await first.delete(f"{PASSKEYS}/{passkey['id']}", headers=RELAY)
    assert deleted.status_code == 204, deleted.text
    assert any(cookie.startswith(f"{RELAY_COOKIE}=") for cookie in deleted.headers.get_list("set-cookie"))
    assert (await second.get("/api/v1/me", headers=RELAY)).status_code == 401
    assert (await confirmed.get("/api/v1/me", headers=RELAY)).status_code == 401
    (audited,) = await _audit("passkey.delete")
    assert (audited.target_id, audited.payload["ended"]) == (passkey["id"], 3)
    # The paired session did not come from the passkey, nor did it vouch for it: it holds.
    assert (await phone.get("/api/v1/me", headers=RELAY)).status_code == 200
    assert (await phone.get(PASSKEYS, headers=RELAY)).json()["items"] == []
    # And the passkey opens nothing any more.
    assert (await _sign_in(phones(), credential)).status_code == 401


async def test_deleting_a_passkey_ends_the_push_subscriptions_of_the_sessions_it_ends(
    computer: AsyncClient, phone: AsyncClient, phones: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0194 §6: the devices of a session that ends are told nothing; the paired session's device stays."""
    from tranibor_adapters.notify.web_push import generate_vapid_private_key
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services import web_fetch

    monkeypatch.setenv("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY", generate_vapid_private_key())
    reset_settings_cache()

    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]

    web_fetch.set_resolver(public)
    try:
        credential = await _registered(phone)
        (passkey,) = (await phone.get(PASSKEYS, headers=RELAY)).json()["items"]
        opened: AsyncClient = phones()
        assert (await _sign_in(opened, credential)).status_code == 204
        keys = {"p256dh": PUSH_P256DH, "auth": PUSH_AUTH}
        for http, name in ((phone, "paired"), (opened, "from the passkey")):
            body = {"endpoint": f"https://push.example/send/{name[:3]}", "keys": keys, "device_name": name}
            created = await http.post("/api/v1/me/push-subscriptions", json=body, headers=RELAY)
            assert created.status_code == 201, created.text
        assert len(await _rows("PushSubscription")) == 2
        assert (await opened.delete(f"{PASSKEYS}/{passkey['id']}", headers=RELAY)).status_code == 204
        left = await _rows("PushSubscription")
        assert [row.device_name for row in left] == ["paired"], "the ended session's device is gone"
    finally:
        web_fetch.set_resolver(None)
        monkeypatch.delenv("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY")
        reset_settings_cache()


async def test_the_list_and_the_deletion_are_served_on_either_door(
    computer: AsyncClient, phone: AsyncClient
) -> None:
    await _registered(phone, "the phone")
    listed = await computer.get(PASSKEYS, headers=LOOPBACK)
    assert listed.status_code == 200, listed.text
    (item,) = listed.json()["items"]
    assert item["name"] == "the phone" and set(item) == {"id", "name", "created_at", "last_used_at"}
    assert (await computer.delete(f"{PASSKEYS}/{item['id']}", headers=LOOPBACK)).status_code == 204
    assert await _rows("Passkey") == []


async def test_another_person_s_or_an_unknown_passkey_is_not_found(phone: AsyncClient) -> None:
    from tranibor_api.db.models import Passkey, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        stranger = User(email="machine@home.test", display_name="machine", is_service=True)
        session.add(stranger)
        await session.flush()
        theirs = Passkey(
            user_id=stranger.id, name="theirs", credential_id="AAAA", public_key=b"\x00", rp_id=RELAY_HOST
        )
        session.add(theirs)
        await session.flush()
        theirs_id = str(theirs.id)
    assert (await phone.get(PASSKEYS, headers=RELAY)).json()["items"] == []
    for key in (theirs_id, "0" * 36):
        assert (await phone.delete(f"{PASSKEYS}/{key}", headers=RELAY)).status_code == 404, key
    assert len(await _rows("Passkey")) == 1


# ───────────────────────── outside the personal posture, none of the six exists ─────────────────────────


async def test_outside_the_personal_posture_no_route_exists(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db.models import Passkey, User
    from tranibor_api.db.session import session_scope

    monkeypatch.setenv("TRANIBOR_DEV_LOGIN_ENABLED", "true")
    reset_settings_cache()
    await login(client, "admin@northwind.dev")
    # A passkey row of the signed-in person (none can be registered outside the posture: one is written
    # here), so that a deletion answering 404 is the posture's answer, not an unknown id's.
    async with session_scope(orgs="*") as session:
        admin = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        theirs = Passkey(
            user_id=admin.id, name="theirs", credential_id="AAAA", public_key=b"\x00", rp_id=RELAY_HOST
        )
        session.add(theirs)
        await session.flush()
        theirs_id = str(theirs.id)
    # Even with an https public URL that could name a relying party: the posture decides, not the address.
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", RELAY_URL)
    reset_settings_cache()
    for headers in ({}, LOOPBACK, RELAY):
        assert (await client.get(PASSKEYS, headers=headers)).status_code == 404
        assert (
            await client.post(PASSKEYS, json={"name": "x", "credential": {}}, headers=headers)
        ).status_code == 404
        assert (await client.post(REGISTRATION_OPTIONS, headers=headers)).status_code == 404
        assert (await client.delete(f"{PASSKEYS}/{theirs_id}", headers=headers)).status_code == 404
        assert (await client.post(SIGN_IN_OPTIONS, headers=headers)).status_code == 404
        assert (await client.post(SIGN_IN, json={"credential": {}}, headers=headers)).status_code == 404
    assert [row.id for row in await _rows("Passkey")] == [theirs_id]
    assert await _audit("passkey.delete") == []
    methods = (await client.get("/api/v1/auth/methods")).json()
    assert methods["methods"] == ["identity_provider"]
