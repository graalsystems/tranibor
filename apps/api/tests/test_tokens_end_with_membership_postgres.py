"""Under PostgreSQL's row-level security, the tokens of a person who leaves are really deleted
(OR-1224-leaver-tokens).

`api_tokens` is readable by its owner, or by who sees the owner through a membership. When the last one goes,
the administrator's transaction sees neither: a DELETE in its scope matches no row and says nothing. Runs only
against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`).
"""

from __future__ import annotations

from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from .conftest import login, without_postgres

pytestmark = without_postgres


async def test_an_administrator_s_removal_deletes_the_leaver_s_tokens(pg_app: Any) -> None:
    from tranibor_api.db.models import ApiToken, AuditLog, Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        ada = User(email="ada@a.test", display_name="Ada", groups=[])
        bob = User(email="bob@a.test", display_name="Bob", groups=[])
        session.add_all([org, ada, bob])
        await session.flush()
        for person in (ada, bob):
            session.add(Membership(user_id=person.id, org_id=org.id, role="viewer"))
            session.add(ApiToken(user_id=person.id, name=person.display_name, hash=person.id, scopes=["*"]))
        leaver = ada.id
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        gone = await client.delete(f"/api/v1/orgs/a/members/{leaver}", params={"everywhere": "true"})
        assert gone.status_code == 204, gone.text
    async with session_scope(orgs="*") as session:
        assert set((await session.execute(select(ApiToken.name))).scalars()) == {"Bob"}
        entries = select(AuditLog.target_id).where(AuditLog.action == "user.tokens.revoke")
        assert list((await session.execute(entries)).scalars()) == [leaver]
