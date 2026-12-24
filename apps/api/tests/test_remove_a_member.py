"""Remove a member (S17-02): the administration could only invite or change a role.

The last administrator of an organisation is not removed: it could then be managed only through
the database.
"""

from __future__ import annotations

from typing import Any

from httpx import ASGITransport, AsyncClient

from .conftest import login


async def _member(client: AsyncClient, email: str, role: str, project: str | None = None) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": email, "role": role, "project_slug": project}
    )
    assert response.status_code in {200, 201}, response.text
    return dict(response.json())


async def _members_of(client: AsyncClient) -> set[tuple[str | None, str | None, str]]:
    rows = (await client.get("/api/v1/orgs/northwind/members")).json()["items"]
    return {(m["email"], m.get("project_slug"), m["role"]) for m in rows}


async def test_a_member_is_removed_and_the_audit_says_so(client: AsyncClient, admin: str) -> None:
    dev = await _member(client, "dev@northwind.dev", "contributor")
    removed = await client.delete(f"/api/v1/orgs/northwind/members/{dev['user_id']}")
    assert removed.status_code == 204, removed.text
    assert ("dev@northwind.dev", None, "contributor") not in await _members_of(client)
    audit = (await client.get("/api/v1/audit")).json()["items"]
    assert any(a["action"] == "member.remove" and a["target_id"] == dev["user_id"] for a in audit)


async def test_the_last_administrator_is_not_removed(client: AsyncClient, admin: str) -> None:
    me = next(
        m for m in (await client.get("/api/v1/orgs/northwind/members")).json()["items"] if m["email"] == admin
    )
    alone = await client.delete(f"/api/v1/orgs/northwind/members/{me['user_id']}")
    assert alone.status_code == 409 and "last administrator" in alone.text
    await _member(client, "second@northwind.dev", "org_admin")
    assert (await client.delete(f"/api/v1/orgs/northwind/members/{me['user_id']}")).status_code == 204


async def test_removing_from_a_project_leaves_the_organisation(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    dev = await _member(client, "dev@northwind.dev", "contributor")
    await _member(client, "dev@northwind.dev", "project_owner", project="billing-api")
    removed = await client.delete(
        f"/api/v1/orgs/northwind/members/{dev['user_id']}", params={"project": "billing-api"}
    )
    assert removed.status_code == 204, removed.text
    remaining = await _members_of(client)
    assert ("dev@northwind.dev", None, "contributor") in remaining
    assert ("dev@northwind.dev", "billing-api", "project_owner") not in remaining


async def test_a_developer_removes_nobody(client: AsyncClient, admin: str) -> None:
    other = await _member(client, "other@northwind.dev", "viewer")
    await _member(client, "dev@northwind.dev", "contributor")
    await login(client, "dev@northwind.dev")
    assert (await client.delete(f"/api/v1/orgs/northwind/members/{other['user_id']}")).status_code == 403


# ───────────────────────── a person leaves: everywhere, in one gesture ─────────────────────────


async def _browser(app: Any, email: str) -> AsyncClient:
    http = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await login(http, email)
    return http


async def _audit(client: AsyncClient, action: str) -> list[dict[str, Any]]:
    rows = (await client.get("/api/v1/audit", params={"action": action})).json()["items"]
    return [dict(row) for row in rows if row["action"] == action]


async def test_a_person_leaves_the_organisation_its_projects_and_their_sessions(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    dev = await _member(client, "dev@northwind.dev", "contributor")
    await _member(client, "dev@northwind.dev", "project_owner", project="billing-api")
    other = await _member(client, "other@northwind.dev", "viewer", project="billing-api")
    laptop, colleague = await _browser(app, "dev@northwind.dev"), await _browser(app, "other@northwind.dev")
    try:
        gone = await client.delete(
            f"/api/v1/orgs/northwind/members/{dev['user_id']}", params={"everywhere": "true"}
        )
        assert gone.status_code == 204, gone.text
        remaining = await _members_of(client)
        assert not [row for row in remaining if row[0] == "dev@northwind.dev"]
        assert ("other@northwind.dev", "billing-api", "viewer") in remaining
        assert (await laptop.get("/api/v1/me")).status_code == 401
        assert (await colleague.get("/api/v1/me")).status_code == 200
    finally:
        await laptop.aclose()
        await colleague.aclose()
    removals = await _audit(client, "member.remove")
    assert {(r["target_id"], r["payload"].get("project")) for r in removals} == {
        (dev["user_id"], None),
        (dev["user_id"], "billing-api"),
    }
    [ended] = await _audit(client, "user.sessions.revoke")
    assert ended["target_id"] == dev["user_id"] and ended["payload"]["ended"] == 1
    # The log of one person: what they did and what was done to them, nobody else's.
    log = (await client.get("/api/v1/audit", params={"person": dev["user_id"]})).json()["items"]
    assert {"member.remove", "user.sessions.revoke"} <= {row["action"] for row in log}
    assert all(dev["user_id"] in (row["actor_id"], row["target_id"]) for row in log)
    assert other["user_id"] not in {row["target_id"] for row in log}


async def test_a_person_with_project_roles_only_leaves_too(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    dev = await _member(client, "dev@northwind.dev", "contributor", project="billing-api")
    path = f"/api/v1/orgs/northwind/members/{dev['user_id']}"
    assert (await client.delete(path)).status_code == 404  # no role in the organisation itself
    assert (await client.delete(path, params={"everywhere": "true"})).status_code == 204
    assert not [row for row in await _members_of(client) if row[0] == "dev@northwind.dev"]
    assert (await client.delete(path, params={"everywhere": "true"})).status_code == 404


async def test_the_last_administrator_does_not_leave_and_keeps_their_projects(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    me = await _member(client, admin, "project_owner", project="billing-api")
    refused = await client.delete(
        f"/api/v1/orgs/northwind/members/{me['user_id']}", params={"everywhere": "true"}
    )
    assert refused.status_code == 409 and "last administrator" in refused.text
    remaining = await _members_of(client)
    assert {(admin, None, "org_admin"), (admin, "billing-api", "project_owner")} <= remaining
    assert (await client.get("/api/v1/me")).status_code == 200  # still signed in


async def test_leaving_everywhere_takes_an_administrator_and_no_project(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    dev = await _member(client, "dev@northwind.dev", "contributor")
    path = f"/api/v1/orgs/northwind/members/{dev['user_id']}"
    both = await client.delete(path, params={"everywhere": "true", "project": "billing-api"})
    assert both.status_code == 422
    # An owner across the organisation manages its members, and does not end their sessions.
    await _member(client, "owner@northwind.dev", "project_owner")
    owner = await _browser(app, "owner@northwind.dev")
    try:
        assert (await owner.delete(path, params={"everywhere": "true"})).status_code == 403
    finally:
        await owner.aclose()
    assert ("dev@northwind.dev", None, "contributor") in await _members_of(client)
