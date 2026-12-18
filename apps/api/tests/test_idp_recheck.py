"""A person's sessions and personal tokens hold only while the identity provider's word on them is recent
(finding #1146, ADR 0321).

Proven here: a sign-in through a protocol stamps `users.idp_checked_at`; a personal API token is refused (401,
`code` `idp_sign_in_required`) on the REST API and at the MCP door once its owner's stamp is older than
`TRANIBOR_API_TOKEN_IDP_MAX_AGE_DAYS`, a console session and a CLI session once it is older than
`TRANIBOR_SESSION_IDP_MAX_AGE_S`, and the same token and session hold again after a new sign-in; a limit of 0
is off; a machine account and a person never signed in through a protocol are not concerned; the migration
takes a bound person's last sign-in as their stamp and leaves the others null. NOT proven: a real identity
provider (the development sign-in stands for it, through the same `_map_groups_to_roles`)."""

from __future__ import annotations

import pathlib
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from alembic import command
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text, update
from tranibor_api.config import get_settings, reset_settings_cache
from tranibor_api.db.models import DeviceAuthorization, User
from tranibor_api.db.session import session_scope
from tranibor_core import utcnow

from .conftest import login
from .kits.knowledge_external import alembic_config

ADMIN = "admin@northwind.dev"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


@pytest.fixture(autouse=True)
def _dev_login(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TRANIBOR_DEV_LOGIN_ENABLED", "true")
    reset_settings_cache()
    yield
    reset_settings_cache()


async def _stamp(email: str, *, days_ago: float | None) -> None:
    """Moves the person's last check by the identity provider back in time (or clears it)."""
    when = None if days_ago is None else utcnow() - timedelta(days=days_ago)
    async with session_scope(orgs="*") as session:
        await session.execute(update(User).where(User.email == email).values(idp_checked_at=when))


async def _token(client: AsyncClient, *scopes: str) -> str:
    created = await client.post("/api/v1/me/tokens", json={"name": "ci", "scopes": list(scopes or ("*",))})
    assert created.status_code == 201, created.text
    return str(created.json()["token"])


async def _me(app: Any, bearer: str) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        return await other.get("/api/v1/me", headers={"Authorization": f"Bearer {bearer}"})


def _refused(response: Any) -> None:
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "idp_sign_in_required", response.text


async def test_a_sign_in_through_a_protocol_stamps_the_person(client: AsyncClient, admin: str) -> None:
    async with session_scope(orgs="*") as session:
        [user] = (
            await session.execute(text("SELECT idp_checked_at FROM users WHERE email = :e"), {"e": admin})
        ).all()
    assert user[0] is not None, "the sign-in re-read the person: it is stamped"


async def test_a_personal_token_holds_only_while_its_owner_signs_in(
    app: Any, client: AsyncClient, admin: str
) -> None:
    token = await _token(client)
    assert (await _me(app, token)).status_code == 200
    await _stamp(admin, days_ago=29)
    assert (await _me(app, token)).status_code == 200, "30 days by default: 29 still hold"
    await _stamp(admin, days_ago=31)
    _refused(await _me(app, token))
    await login(client, admin)  # the IdP re-reads the person and their groups
    assert (await _me(app, token)).status_code == 200, "the same token holds again after a sign-in"


async def test_the_mcp_door_refuses_the_token_of_a_person_not_seen_by_the_idp(
    app: Any, client: AsyncClient, admin: str
) -> None:
    token = await _token(client, "mcp:read")

    async def ping() -> Any:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
            return await other.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
            )

    assert (await ping()).status_code == 200
    await _stamp(admin, days_ago=31)
    refused = await ping()
    assert refused.status_code == 401, refused.text
    assert "idp_sign_in_required" in refused.text
    assert "invalid_token" in refused.headers.get("www-authenticate", "")


async def test_a_console_session_holds_only_while_its_person_signs_in(
    client: AsyncClient, admin: str
) -> None:
    assert (await client.get("/api/v1/me")).status_code == 200
    await _stamp(admin, days_ago=6)
    assert (await client.get("/api/v1/me")).status_code == 200, "7 days by default: 6 still hold"
    await _stamp(admin, days_ago=8)
    _refused(await client.get("/api/v1/me"))
    await login(client, admin)
    assert (await client.get("/api/v1/me")).status_code == 200


async def test_a_cli_session_holds_only_while_its_person_signs_in(
    app: Any, client: AsyncClient, admin: str
) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as surface:
        codes = (await surface.post("/api/v1/auth/device", json={"client_kind": "cli"})).json()
        approved = await client.post(
            f"/api/v1/auth/device/requests/{codes['user_code']}/decision", json={"decision": "approve"}
        )
        assert approved.status_code == 204, approved.text
        async with session_scope(orgs="*") as session:
            await session.execute(
                update(DeviceAuthorization).values(last_polled_at=utcnow() - timedelta(seconds=60))
            )
        done = await surface.post(
            "/api/v1/auth/device/token",
            json={"grant_type": DEVICE_GRANT, "device_code": codes["device_code"]},
        )
        assert done.status_code == 200, done.text
    bearer = done.json()["access_token"]
    assert (await _me(app, bearer)).status_code == 200
    await _stamp(admin, days_ago=8)
    _refused(await _me(app, bearer))


async def test_a_limit_of_zero_is_off(
    app: Any, client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await _token(client)
    monkeypatch.setenv("TRANIBOR_API_TOKEN_IDP_MAX_AGE_DAYS", "0")
    monkeypatch.setenv("TRANIBOR_SESSION_IDP_MAX_AGE_S", "0")
    reset_settings_cache()
    await _stamp(admin, days_ago=400)
    assert (await _me(app, token)).status_code == 200
    assert (await client.get("/api/v1/me")).status_code == 200


async def test_a_person_never_seen_by_an_idp_and_a_machine_account_are_not_concerned(
    app: Any, client: AsyncClient, admin: str
) -> None:
    from tranibor_api import idp_recheck

    token = await _token(client)
    await _stamp(admin, days_ago=None)  # a personal installation's owner: no protocol ever signed them in
    assert (await _me(app, token)).status_code == 200
    assert (await client.get("/api/v1/me")).status_code == 200
    machine = User(email="bot@northwind.dev", is_service=True, idp_checked_at=utcnow() - timedelta(days=400))
    assert idp_recheck.token_too_old(machine, get_settings()) is None
    assert idp_recheck.session_too_old(machine, get_settings()) is None


#: The revision that records the stamp, and the one before it.
STAMPED, BEFORE = "7b179d117f17", "f73e5c0d252f"


def test_the_migration_takes_a_bound_person_s_last_sign_in_as_their_stamp(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "stamp.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    engine = create_engine(url)
    people = (
        ("u1", "ada@example.org", "oidc|ada", 0, "2026-12-01 10:00:00"),  # bound to a provider
        ("u2", "owner@example.org", None, 0, "2026-12-01 10:00:00"),  # never bound: the owner
        ("u3", "bot@example.org", "oidc|bot", 1, "2026-12-01 10:00:00"),  # a machine account
        ("u4", "new@example.org", "oidc|new", 0, None),  # never signed in
    )
    try:
        command.upgrade(alembic_config(url), BEFORE)
        with engine.begin() as connection:
            for uid, email, sub, service, last in people:
                connection.execute(
                    text(
                        "INSERT INTO users (id, email, display_name, oidc_sub, is_service, last_login_at, "
                        "groups, created_at, updated_at) VALUES (:id, :email, '', :sub, :service, :last, "
                        "'[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"id": uid, "email": email, "sub": sub, "service": service, "last": last},
                )
        command.upgrade(alembic_config(url), STAMPED)
        with engine.begin() as connection:
            stamps = dict(connection.execute(text("SELECT id, idp_checked_at FROM users")).all())
        assert stamps["u1"] is not None and str(stamps["u1"]).startswith("2026-12-01 10:00:00")
        assert stamps["u2"] is None and stamps["u3"] is None and stamps["u4"] is None
        command.downgrade(alembic_config(url), BEFORE)
        with engine.begin() as connection:
            columns = [row[1] for row in connection.execute(text("PRAGMA table_info(users)")).all()]
        assert "idp_checked_at" not in columns
    finally:
        engine.dispose()
        get_settings.cache_clear()


async def test_the_platform_s_identity_page_shows_both_limits(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRANIBOR_API_TOKEN_IDP_MAX_AGE_DAYS", "0")
    reset_settings_cache()
    rows = {row["key"]: row for row in (await client.get("/api/v1/platform/identity")).json()["items"]}
    assert rows["session.idp_max_age"]["value"] == "604800 s"
    assert rows["api_token.idp_max_age"]["value"] == "no limit"
    assert rows["api_token.idp_max_age"]["source"] == "settings"
