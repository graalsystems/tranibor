"""A person's declared Git identity (TRANIBOR-3): theirs alone, validated, audited, never the account's."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from .conftest import login


@pytest.fixture(autouse=True)
def _not_the_platform_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # The platform's own `TRANIBOR_ENV=prod` would refuse the test settings (dev sign-in in prod).
    monkeypatch.delenv("TRANIBOR_ENV", raising=False)


ANA = {"git_name": "Ana B", "git_email": "ana@git.example"}


async def test_the_person_declares_clears_and_reads_their_identity(client: AsyncClient, admin: str) -> None:
    me = (await client.get("/api/v1/me")).json()
    assert me["git_name"] is None and me["git_email"] is None, "nothing is declared by default"

    put = await client.put("/api/v1/me/git-identity", json=ANA)
    assert put.status_code == 200, put.text
    assert put.json()["git_email"] == "ana@git.example" and put.json()["git_identity_declared_at"]
    me = (await client.get("/api/v1/me")).json()
    assert (me["git_name"], me["git_email"]) == ("Ana B", "ana@git.example")
    assert me["email"] != me["git_email"], "the account's address is never a stand-in"

    cleared = await client.put("/api/v1/me/git-identity", json={"git_name": None, "git_email": None})
    assert cleared.status_code == 200 and cleared.json()["git_email"] is None
    assert (await client.get("/api/v1/me")).json()["git_name"] is None


@pytest.mark.parametrize(
    "name,email",
    [
        ("Ana\nSigned-off-by: Eve <eve@x.test>", "ana@git.example"),
        ("Ana <b>", "ana@git.example"),
        ("Ana B", "ana@git.example>\nCo-Authored-By: x"),
        ("Ana B", "not-an-address"),
        ("Ana B", "ana@git.example"),
        ("Ana\x00B", "ana@git.example"),
        ("", "ana@git.example"),
        ("A" * 201, "ana@git.example"),
        ("Ana B", None),
    ],
)
async def test_a_value_that_could_forge_a_trailer_is_refused(
    client: AsyncClient, admin: str, name: str, email: str | None
) -> None:
    response = await client.put("/api/v1/me/git-identity", json={"git_name": name, "git_email": email})
    assert response.status_code == 400, response.text
    assert (await client.get("/api/v1/me")).json()["git_name"] is None, "nothing was stored"


async def test_the_declaration_is_audited_with_its_author(client: AsyncClient, admin: str) -> None:
    await client.put("/api/v1/me/git-identity", json=ANA)
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "user.git_identity.set")))
            .scalars()
            .all()
        )
    assert len(rows) == 1 and rows[0].payload["git_email"] == "ana@git.example"


async def test_there_is_no_route_to_set_another_persons_identity(client: AsyncClient, admin: str) -> None:
    added = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "bob@northwind.test", "role": "contributor"}
    )
    bob = str(added.json()["user_id"])
    for path in (f"/api/v1/users/{bob}/git-identity", f"/api/v1/orgs/northwind/members/{bob}/git-identity"):
        assert (await client.put(path, json=ANA)).status_code in {404, 405}
    await login(client, "bob@northwind.test")
    assert (await client.get("/api/v1/me")).json()["git_name"] is None, "set nothing for Bob"
