"""One audit entry, and the log's filters by action, actor e-mail and date (ADR 0276).

The entry has the list's scope: what the list does not show, the page cannot open, and it says 404, not
403, so that another organisation's trace is not revealed."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from .conftest import SUITE_ON_POSTGRES, login
from .kits.mcp_two_organisations import two_organisations  # noqa: F401  (a fixture)

ADMIN = "admin@northwind.dev"


async def _write(
    org: str | None,
    action: str,
    *,
    actor_id: str | None = None,
    payload: dict[str, Any] | None = None,
    age: timedelta = timedelta(0),
) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        org_id = (
            None
            if org is None
            else (await session.execute(select(Organization.id).where(Organization.slug == org))).scalar_one()
        )
        row = AuditLog(
            actor_id=actor_id,
            actor_kind="user",
            org_id=org_id,
            action=action,
            target_type="org_connector",
            target_id="c-1",
            payload=payload or {},
            ts=utcnow() - age,
        )
        session.add(row)
        await session.flush()
        return row.id


async def _user_id(email: str) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (await session.execute(select(User.id).where(User.email == email))).scalar_one()


async def test_an_admin_reads_one_entry_of_their_organisation(client: AsyncClient, admin: str) -> None:
    me = await _user_id(ADMIN)
    entry_id = await _write(
        "northwind", "org.connector.availability", actor_id=me, payload={"name": "jira", "previous": "all"}
    )
    response = await client.get(f"/api/v1/audit/{entry_id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == entry_id and body["org"] == "northwind"
    assert body["actor_email"] == ADMIN and body["actor_name"]
    assert body["payload"] == {"name": "jira", "previous": "all"}
    if SUITE_ON_POSTGRES:
        # The chain is the trigger's on PostgreSQL: the entry is chained, intact, and the first of its chain.
        integrity = body["integrity"]
        assert integrity["content_matches"] is True and integrity["links_to_previous"] is True
        assert integrity["hash"] and integrity["prev_hash"]
    else:
        assert body["integrity"] is None, "SQLite does not chain the log"


async def test_an_unknown_id_is_a_404(client: AsyncClient, admin: str) -> None:
    assert (await client.get("/api/v1/audit/no-such-entry")).status_code == 404


async def test_the_list_carries_the_organisation_and_the_actor(client: AsyncClient, admin: str) -> None:
    await _write("northwind", "member.add", actor_id=await _user_id(ADMIN))
    items = (await client.get("/api/v1/audit")).json()["items"]
    mine = next(i for i in items if i["action"] == "member.add")
    assert mine["org"] == "northwind" and mine["actor_email"] == ADMIN


async def _only_northwind(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, role: str) -> AsyncClient:
    from httpx import ASGITransport
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_DEV_ADMIN_EMAILS", ADMIN)
    reset_settings_cache()
    email = f"{role}@northwind.dev"
    added = await client.post("/api/v1/orgs/northwind/members", json={"email": email, "role": role})
    assert added.status_code in {200, 201}, added.text
    other = AsyncClient(transport=ASGITransport(app=client._transport.app), base_url="http://test")  # type: ignore[attr-defined]
    await login(other, email)
    return other


async def test_another_organisations_entry_is_a_404_not_a_403(
    client: AsyncClient,
    two_organisations: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hidden = await _write("subsidiary", "org.update")
    platform = await _write(None, "auth.login")
    own = await _write("northwind", "org.update")
    reader = await _only_northwind(client, monkeypatch, "org_admin")
    try:
        assert (await reader.get(f"/api/v1/audit/{own}")).status_code == 200
        assert (await reader.get(f"/api/v1/audit/{hidden}")).status_code == 404
        # not the whole instance: a platform entry is not theirs either
        assert (await reader.get(f"/api/v1/audit/{platform}")).status_code == 404
        listed = {i["id"] for i in (await reader.get("/api/v1/audit")).json()["items"]}
        assert own in listed and hidden not in listed and platform not in listed
    finally:
        await reader.aclose()
    # the administrator of both reads it
    assert (await client.get(f"/api/v1/audit/{hidden}")).json()["org"] == "subsidiary"


async def test_a_member_without_audit_read_is_refused(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry_id = await _write("northwind", "org.update")
    reader = await _only_northwind(client, monkeypatch, "viewer")
    try:
        refused = await reader.get(f"/api/v1/audit/{entry_id}")
        assert refused.status_code == 403
        listed = await reader.get("/api/v1/audit")
        assert listed.status_code == 403 and listed.json()["detail"] == refused.json()["detail"]
    finally:
        await reader.aclose()


async def test_the_action_filter_takes_a_family_and_not_a_lookalike(client: AsyncClient, admin: str) -> None:
    for action in ("org.connector", "org.connector.availability", "org.connectorx", "org.connector_y"):
        await _write("northwind", action)

    async def found(**params: str) -> set[str]:
        page = await client.get("/api/v1/audit", params=params)
        assert page.status_code == 200, page.text
        return {i["action"] for i in page.json()["items"]}

    assert await found(action="org.connector") == {"org.connector", "org.connector.availability"}
    assert await found(action="org.connector.availability") == {"org.connector.availability"}
    assert await found(action="org.connector_y") == {"org.connector_y"}
    assert await found(action="org.%") == set()


async def test_the_date_filters_bound_the_timestamp(client: AsyncClient, admin: str) -> None:
    await _write("northwind", "old.thing", age=timedelta(days=10))
    await _write("northwind", "new.thing", age=timedelta(minutes=1))
    from tranibor_core import utcnow

    cut = (utcnow() - timedelta(days=5)).isoformat()

    async def found(**params: str) -> set[str]:
        page = await client.get("/api/v1/audit", params={"target_type": "org_connector", **params})
        assert page.status_code == 200, page.text
        return {i["action"] for i in page.json()["items"]}

    assert await found(since=cut) == {"new.thing"}
    assert await found(until=cut) == {"old.thing"}


async def test_the_actor_filter_takes_an_email_as_well_as_an_id(client: AsyncClient, admin: str) -> None:
    me = await _user_id(ADMIN)
    await _write("northwind", "by.me", actor_id=me)
    await _write("northwind", "by.someone", actor_id="u-someone")

    async def found(actor: str) -> set[str]:
        page = await client.get("/api/v1/audit", params={"actor": actor})
        return {i["action"] for i in page.json()["items"]}

    assert "by.me" in await found(me) and "by.someone" not in await found(me)
    assert await found(ADMIN.upper()) == await found(me), "an e-mail is matched without regard to case"
    assert await found("nobody@northwind.dev") == set()
