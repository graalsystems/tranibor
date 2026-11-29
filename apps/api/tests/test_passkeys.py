"""Passkeys sign the owner in, and re-authenticate them, on the relay door (ADR 0228 §4, S87-14).

A personal installation reached through its relay has no identity provider: a phone paired from the computer
(S87-13) registers a passkey (WebAuthn, the relay's hostname as RP ID, user verification required, a challenge
issued to that session, taken once, valid 5 minutes), and from then on the passkey opens a session on the
relay door whose authentication time is now, or re-authenticates the current one. Either is fresh for ADR 0170
and for the sole member's decisions (ADR 0228 §3): on the relay door a `step_up_required` names the passkey. A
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

LOOPBACK = {"X-Choregos-Door": "loopback"}
RELAY = {"X-Choregos-Door": "relay"}
OWNER = "me@home.test"
RELAY_HOST = "me.relay.example"
RELAY_URL = f"https://{RELAY_HOST}"
RELAY_COOKIE = "__Host-choregos_session"
PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
PASSKEYS = "/api/v1/me/passkeys"
REGISTRATION_OPTIONS = "/api/v1/me/passkeys/options"
SIGN_IN_OPTIONS = "/api/v1/auth/passkey/options"
SIGN_IN = "/api/v1/auth/passkey"
PASSKEY_REAUTH = "POST /api/v1/auth/passkey"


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
    """A phone paired from the computer (S87-13): a session of the owner on the relay door."""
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


def _payload(http: AsyncClient) -> dict[str, Any]:
    from tranibor_api.config import get_settings
    from tranibor_api.security import read_session

    payload = read_session(http.cookies[RELAY_COOKIE], get_settings())
    assert payload is not None
    return payload


def _make_stale(http: AsyncClient, minutes: int) -> None:
    """The same recorded session, as if its authentication were `minutes` old."""
    from tranibor_api.config import get_settings
    from tranibor_api.security import sign_session

    stale = {**_payload(http), "auth_time": int(time.time()) - minutes * 60}
    (held,) = [cookie for cookie in http.cookies.jar if cookie.name == RELAY_COOKIE]
    http.cookies.set(RELAY_COOKIE, sign_session(stale, get_settings()), domain=held.domain, path=held.path)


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


async def test_registration_needs_the_person_s_console_session(app: Any, phone: AsyncClient) -> None:
    token = await phone.post("/api/v1/me/tokens", json={"name": "script"}, headers=RELAY)
    assert token.status_code == 201, token.text
    bearer = {**RELAY, "Authorization": f"Bearer {token.json()['token']}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url=RELAY_URL) as script:
        assert (await script.get("/api/v1/me", headers=bearer)).status_code == 200
        refused = await script.post(REGISTRATION_OPTIONS, headers=bearer)
        assert refused.status_code == 401, refused.text
        signed_out = await script.post(REGISTRATION_OPTIONS, headers=RELAY)
        assert signed_out.status_code == 401, signed_out.text
    assert await _rows("PasskeyChallenge") == []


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
    for public in ("http://localhost:3000", "http://127.0.0.1:7878", "https://"):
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
        for name in ("choregos_session", RELAY_COOKIE):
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
    """A governed action the person's own agent proposed: they approve it alone, freshly (ADR 0228 §3)."""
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

    refused = await phone.post(decision, json={"decision": "approve"}, headers=RELAY)
    assert refused.status_code == 401, refused.text
    (asked,) = refused.json()["errors"]
    # On the relay door the step-up names the passkey, never an identity provider: this installation has none.
    assert asked == {"error": "step_up_required", "reauth": PASSKEY_REAUTH}

    before = int(time.time())
    reauthenticated = await _sign_in(phone, credential)
    assert reauthenticated.status_code == 204, reauthenticated.text
    payload = _payload(phone)
    # The same session, re-authenticated: not a second one.
    assert payload["sid"] == sid and payload["auth_time"] >= before
    assert [row.id for row in await _rows("UserSession") if row.channel == "passkey"] == []

    approved = await phone.post(decision, json={"decision": "approve"}, headers=RELAY)
    assert approved.status_code == 200, approved.text
    (entry,) = approved.json()["decisions"]
    assert entry["sole_member"] is True and entry["auth_age_seconds"] < 60
    assert await _audit("auth.reauthenticate")


async def test_a_passkey_re_authentication_is_fresh_for_the_organisation_s_approval_freshness(
    phone: AsyncClient,
) -> None:
    """ADR 0170: an organisation asking for an authentication less than 5 minutes old to approve. The refusal
    names the relay door's way to authenticate again, and the passkey's re-authentication meets it."""
    from types import SimpleNamespace

    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.extensions import GestureRequest, check_gesture

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        organisation.settings = {**(organisation.settings or {}), "approval_freshness_s": 300}

    async def approve() -> None:
        # The principal `deps.current_principal` builds from the phone's cookie: its door, its authentication.
        payload = _payload(phone)
        principal = SimpleNamespace(authenticated_at=payload["auth_time"], door=payload["door"])
        async with session_scope(orgs="*") as session:
            await check_gesture(
                session, GestureRequest("workitem.decision", "northwind", principal, {"decision": "approve"})
            )

    credential = await _registered(phone)
    _make_stale(phone, 30)
    with pytest.raises(ApiError) as refused:
        await approve()
    assert refused.value.status_code == 401
    assert PASSKEY_REAUTH in refused.value.detail and "auth/login" not in refused.value.detail
    assert (await _sign_in(phone, credential)).status_code == 204
    await approve()


@pytest.mark.parametrize(
    ("door", "again"),
    [
        pytest.param("relay", PASSKEY_REAUTH, id="the-relay-door"),
        pytest.param("loopback", "choregos local open", id="the-loopback-door"),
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
    payload = read_session(computer.cookies["choregos_session"], get_settings())
    assert payload is not None
    (held,) = [cookie for cookie in computer.cookies.jar if cookie.name == "choregos_session"]
    computer.cookies.set(
        "choregos_session",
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
    assert refused.json()["errors"] == [{"error": "step_up_required", "reauth": "choregos local open"}]


# ───────────────────────── deleting a passkey ends the sessions it opened ─────────────────────────


async def test_deleting_a_passkey_ends_the_sessions_it_opened(phone: AsyncClient, phones: Any) -> None:
    credential = await _registered(phone)
    (passkey,) = (await phone.get(PASSKEYS, headers=RELAY)).json()["items"]
    first: AsyncClient = phones()
    second: AsyncClient = phones()
    assert (await _sign_in(first, credential)).status_code == 204
    assert (await _sign_in(second, credential)).status_code == 204

    # From a session the passkey opened: that session ends too, and its cookie is cleared.
    deleted = await first.delete(f"{PASSKEYS}/{passkey['id']}", headers=RELAY)
    assert deleted.status_code == 204, deleted.text
    assert any(cookie.startswith(f"{RELAY_COOKIE}=") for cookie in deleted.headers.get_list("set-cookie"))
    assert (await second.get("/api/v1/me", headers=RELAY)).status_code == 401
    (audited,) = await _audit("passkey.delete")
    assert audited.target_id == passkey["id"]
    # The paired session did not come from the passkey: it holds.
    assert (await phone.get("/api/v1/me", headers=RELAY)).status_code == 200
    assert (await phone.get(PASSKEYS, headers=RELAY)).json()["items"] == []
    # And the passkey opens nothing any more.
    assert (await _sign_in(phones(), credential)).status_code == 401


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

    monkeypatch.setenv("TRANIBOR_DEV_LOGIN_ENABLED", "true")
    reset_settings_cache()
    await login(client, "admin@northwind.dev")
    # Even with an https public URL that could name a relying party: the posture decides, not the address.
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", RELAY_URL)
    reset_settings_cache()
    for headers in ({}, LOOPBACK, RELAY):
        assert (await client.get(PASSKEYS, headers=headers)).status_code == 404
        assert (
            await client.post(PASSKEYS, json={"name": "x", "credential": {}}, headers=headers)
        ).status_code == 404
        assert (await client.post(REGISTRATION_OPTIONS, headers=headers)).status_code == 404
        assert (await client.delete(f"{PASSKEYS}/x", headers=headers)).status_code == 404
        assert (await client.post(SIGN_IN_OPTIONS, headers=headers)).status_code == 404
        assert (await client.post(SIGN_IN, json={"credential": {}}, headers=headers)).status_code == 404
    methods = (await client.get("/api/v1/auth/methods")).json()
    assert methods["methods"] == ["identity_provider"]
