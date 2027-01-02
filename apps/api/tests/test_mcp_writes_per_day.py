"""How many writes a person may make a day through the doors is their organisation's (ADR 0030, amended)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_core import utcnow

from .agent_scopes_kit import add_member
from .conftest import login
from .kits.mcp_admin_kit import audit_rows

ORG = "/api/v1/orgs/northwind"
LEA = "lea@northwind.dev"


@pytest.fixture
async def lea(app: Any, client: AsyncClient, project: dict[str, Any]) -> AsyncIterator[AsyncClient]:
    await add_member(client, LEA, "viewer")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as person:
        await login(person, LEA)
        yield person


async def _refusal(*written: datetime, own: int | None = None, org: str | None = None) -> str | None:
    """What the doors answer a person of northwind who wrote at these moments."""
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.mcp.limits import budget_refusal

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == LEA))).scalar_one()
        home = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        for ts in written:
            for write in (True, False):  # a read never counts
                session.add(
                    AuditLog(
                        actor_id=user.id,
                        org_id=home.id,
                        action="mcp.call",
                        target_type="mcp_tool",
                        target_id="x",
                        payload={"write": write},
                        ts=ts,
                    )
                )
        await session.flush()
        other = (await session.execute(select(Organization).where(Organization.slug == "other"))).scalar()
        if other is None:
            session.add(Organization(slug="other", name="Other", settings={"mcp_writes_per_day": 1}))
            await session.flush()
        caller: Any = SimpleNamespace(
            writes_per_day=own,
            principal=SimpleNamespace(
                user_id=user.id, org_roles={"northwind": "viewer"}, project_roles={"other/site": "viewer"}
            ),
        )
        answer = await budget_refusal(session, caller, org)
        await session.rollback()
        return answer


async def test_the_limit_is_the_organisation_s_and_its_administrator_changes_it(
    client: AsyncClient, lea: AsyncClient
) -> None:
    (seen,) = (await lea.get("/api/v1/orgs")).json()["items"]
    assert seen["mcp_writes_per_day"] == 500
    assert (await lea.patch(ORG, json={"mcp_writes_per_day": 900})).status_code == 403
    for refused in (0, 10_001):
        assert (await client.patch(ORG, json={"mcp_writes_per_day": refused})).status_code == 422
    changed = await client.patch(ORG, json={"mcp_writes_per_day": 2})
    assert changed.status_code == 200 and changed.json()["mcp_writes_per_day"] == 2
    (row,) = await audit_rows("org.update")
    assert [row.payload[side]["mcp_writes_per_day"] for side in ("before", "after")] == [500, 2]

    now = utcnow()
    first, second, third = now - timedelta(hours=9), now - timedelta(hours=5), now - timedelta(hours=1)
    long_ago = now - timedelta(hours=25)
    assert await _refusal(long_ago, third, org="northwind") is None
    spent = await _refusal(first, second, third, org="northwind")
    assert spent is not None and spent.startswith("budget_exhausted: 2 writes a day")
    # Three writes for two allowed: a place is free once the SECOND one is a day old, not the first.
    assert f"{second + timedelta(days=1):%Y-%m-%d %H:%M} UTC" in spent
    assert "administrator of the organisation" in spent

    back = await client.patch(ORG, json={"mcp_writes_per_day": None})
    assert back.json()["mcp_writes_per_day"] == 500


async def test_a_door_without_an_organisation_takes_the_lowest_limit(lea: AsyncClient) -> None:
    now = utcnow()
    assert await _refusal(now, org="northwind") is None
    spent = await _refusal(now)
    assert spent is not None and "1 writes a day" in spent, "the other organisation allows one"


async def test_a_machine_account_keeps_its_own_budget(lea: AsyncClient) -> None:
    now = utcnow()
    assert await _refusal(now, now, own=3) is None
    spent = await _refusal(now, now, now, own=3)
    assert spent is not None and "3 writes a day" in spent and "this account's budget" in spent
