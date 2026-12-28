"""A person's API tokens go with their last membership of an organisation (OR-1224-leaver-tokens).

A token without a role behind it opened nothing, and was kept: the day the person was added back, it worked
again without anybody knowing. Every ending passes by `services.memberships.after_membership_ended`, so the
tests take the three that the product has: an administrator's removal, a project's, the identity provider's.
"""

from __future__ import annotations

from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from .conftest import login
from .kits.idp_sign_in import EMAIL, idp, sign_in

__all__ = ["idp"]

DEV = "dev@northwind.dev"


async def _member(client: AsyncClient, email: str, role: str, project: str | None = None) -> str:
    answer = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": email, "role": role, "project_slug": project}
    )
    assert answer.status_code in {200, 201}, answer.text
    return str(answer.json()["user_id"])


async def _token(app: Any, email: str, **body: Any) -> str:
    """A token the person makes from their own browser."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as browser:
        await login(browser, email)
        made = await browser.post("/api/v1/me/tokens", json={"name": "laptop", **body})
        assert made.status_code == 201, made.text
        return str(made.json()["token"])


async def _answer(app: Any, token: str) -> int:
    """What the REST API answers to the token alone, no cookie beside it."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as script:
        return (await script.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})).status_code


async def _names(email: str) -> set[str]:
    from tranibor_api.db.models import ApiToken, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = select(ApiToken.name).join(User, User.id == ApiToken.user_id).where(User.email == email)
        return set((await session.execute(rows)).scalars())


async def _revocations(client: AsyncClient) -> list[dict[str, Any]]:
    rows = (await client.get("/api/v1/audit", params={"action": "user.tokens.revoke"})).json()["items"]
    return [dict(row) for row in rows]


async def test_the_tokens_of_a_person_who_leaves_go_and_do_not_come_back_with_them(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    dev = await _member(client, DEV, "contributor")
    await _member(client, DEV, "project_owner", project="billing-api")
    await _member(client, "other@northwind.dev", "contributor")
    theirs, colleague = await _token(app, DEV), await _token(app, "other@northwind.dev")
    await _token(app, DEV, name="editor", scopes=["mcp:read"], project="northwind:billing-api")
    assert await _answer(app, theirs) == 200

    gone = await client.delete(f"/api/v1/orgs/northwind/members/{dev}", params={"everywhere": "true"})
    assert gone.status_code == 204, gone.text
    assert await _names(DEV) == set()
    assert await _answer(app, theirs) == 401
    assert await _answer(app, colleague) == 200
    [entry] = await _revocations(client)
    assert (entry["target_type"], entry["target_id"], entry["payload"]["revoked"]) == ("user", dev, 2)

    assert await _member(client, DEV, "contributor") == dev  # the same account, back in the organisation
    assert await _answer(app, theirs) == 401


async def test_the_tokens_stay_while_a_membership_of_the_organisation_does(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    dev = await _member(client, DEV, "contributor")
    await _member(client, DEV, "project_owner", project="billing-api")
    token = await _token(app, DEV)
    path = f"/api/v1/orgs/northwind/members/{dev}"

    assert (await client.delete(path)).status_code == 204  # the organisation's role; the project's stays
    assert await _answer(app, token) == 200
    assert await _revocations(client) == []
    assert (await client.delete(path, params={"project": "billing-api"})).status_code == 204  # the last one
    assert await _answer(app, token) == 401
    assert len(await _revocations(client)) == 1


async def test_a_person_still_in_another_organisation_loses_what_is_tied_to_this_one(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Agent, AgentCredential, ApiToken, Membership, Organization
    from tranibor_api.db.session import session_scope

    dev = await _member(client, DEV, "contributor")
    await _token(app, DEV, name="bound", scopes=["mcp:read"], project="northwind:billing-api")
    await _token(app, DEV, name="agent", scopes=["mcp:read"])
    free = await _token(app, DEV, name="free")
    async with session_scope(orgs="*") as session:
        northwind = select(Organization).where(Organization.slug == "northwind")
        here = (await session.execute(northwind)).scalar_one()
        elsewhere = Organization(slug="elsewhere", name="Elsewhere")
        agent = Agent(org_id=here.id, slug="desk", display_name="Desk", kind="external")
        session.add_all([elsewhere, agent])
        await session.flush()
        session.add(Membership(user_id=dev, org_id=elsewhere.id, role="contributor"))
        credential = (await session.execute(select(ApiToken).where(ApiToken.name == "agent"))).scalar_one()
        session.add(
            AgentCredential(org_id=here.id, agent_id=agent.id, kind="token", api_token_id=credential.id)
        )

    gone = await client.delete(f"/api/v1/orgs/northwind/members/{dev}", params={"everywhere": "true"})
    assert gone.status_code == 204, gone.text
    assert await _names(DEV) == {"free"}
    assert await _answer(app, free) == 200


async def test_the_tokens_follow_what_the_identity_provider_says(
    app: Any, client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Organization(slug="elsewhere", name="Elsewhere"))
    await sign_in(client, idp, ["tranibor:northwind:contributors"])
    made = await client.post("/api/v1/me/tokens", json={"name": "laptop"})
    assert made.status_code == 201, made.text
    # Moved to another organisation in one sign-in: never without a membership, the token stays.
    await sign_in(client, idp, ["tranibor:elsewhere:contributors"])
    assert await _answer(app, made.json()["token"]) == 200
    # No group maps to anything any more.
    await sign_in(client, idp, [])
    assert await _names(EMAIL) == set()
    assert await _answer(app, made.json()["token"]) == 401
