"""A member proves their Slack account by signing in with Slack (S89-60, ADR 0245 §1, §2, §4).

An organisation administrator configures the Slack OAuth client as a `chat_account` connector of type
`slack-oidc`, naming the teams whose accounts may be linked. A member starts the link and signs in at Slack
(the fake plays it); the callback records the Slack user id within the team as a VERIFIED link. A team nobody
named is refused and nothing is recorded; a chat account is never declared by an administrator; no token is
kept.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.chat_accounts import FakeSlack

from .conftest import login

ORG = "/api/v1/orgs/northwind"
TEAM = "T0NORTH"


@pytest.fixture
def slack() -> Iterator[FakeSlack]:
    from tranibor_api.services.linked_accounts import set_chat_transport

    fake = FakeSlack()
    set_chat_transport(fake.transport())
    yield fake
    set_chat_transport(None)


async def _member(client: AsyncClient, email: str) -> str:
    added = await client.post(f"{ORG}/members", json={"email": email, "role": "contributor"})
    assert added.status_code == 201, added.text
    return str(added.json()["user_id"])


async def _configure(client: AsyncClient, slack: FakeSlack, tenants: list[str] | None = None) -> None:
    """The administrator's gesture: the Slack OAuth client, its secret sealed, its hosts opened."""
    created = await client.post(
        f"{ORG}/connectors",
        json={
            "name": "slack",
            "kind": "chat_account",
            "type": "slack-oidc",
            "config": {"client_id": slack.client_id, "allowed_tenants": tenants or [TEAM]},
            "secret_values": {"client_secret": slack.client_secret},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text


async def _start(client: AsyncClient) -> str:
    started = await client.post(
        "/api/v1/me/linked-accounts/slack/start", params={"org": "northwind", "instance": "slack"}
    )
    assert started.status_code == 200, started.text
    return str(started.json()["authorization_url"])


async def _callback(client: AsyncClient, redirect: str) -> dict[str, list[str]]:
    parsed = urlparse(redirect)
    done = await client.get(f"{parsed.path}?{parsed.query}")
    assert done.status_code == 303, done.text
    return parse_qs(urlparse(done.headers["location"]).query)


async def _mine(client: AsyncClient) -> dict[str, Any]:
    listed = await client.get("/api/v1/me/linked-accounts")
    assert listed.status_code == 200, listed.text
    return dict(listed.json())


async def _everything_stored() -> str:
    """Every row of the tables a token could land in, as text."""
    from tranibor_api.db.models import AuditLog, LinkedAccount, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows: list[Any] = []
        for model in (LinkedAccount, AuditLog, OrgConnector):
            rows += list((await session.execute(select(model))).scalars())
        return " ".join(str(vars(row)) for row in rows)


async def test_a_slack_account_is_linked_by_signing_in(
    client: AsyncClient, admin: str, slack: FakeSlack
) -> None:
    await _member(client, "dev@northwind.dev")
    await _configure(client, slack)

    await login(client, "dev@northwind.dev")
    offered = await _mine(client)
    assert offered["items"] == []
    assert offered["instances"] == [
        {"org": "northwind", "instance": "slack", "provider": "slack", "base_url": "https://slack.com"}
    ]
    url = await _start(client)
    query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert url.startswith("https://slack.com/openid/connect/authorize?")
    assert query["scope"] == "openid profile" and query["response_type"] == "code"
    assert query["redirect_uri"].endswith("/api/v1/auth/linked-accounts/callback")

    landed = await _callback(client, slack.authorize(url, "U0DEV1", TEAM))

    assert landed == {"linked": ["slack"]}
    [link] = (await _mine(client))["items"]
    assert link["provider"] == "slack" and link["external_id"] == "U0DEV1"
    assert link["base_url"] == f"https://slack.com/{TEAM}", "the instance is the team the sign-in names"
    assert link["verified"] is True and link["verified_at"] and link["connector"] == "slack"
    assert link["created_by"] == "dev@northwind.dev"
    exchange = parse_qs(slack.requests[0].content.decode())
    assert exchange["client_secret"] == [slack.client_secret], "the sealed secret reached the token endpoint"

    # No token is kept: the one Slack issued is nowhere in what is stored, nor in what the API says.
    [token] = slack.tokens
    assert token not in await _everything_stored()
    assert token not in str(await _mine(client))


async def test_an_account_of_another_workspace_is_refused(
    client: AsyncClient, admin: str, slack: FakeSlack
) -> None:
    await _member(client, "dev@northwind.dev")
    await _configure(client, slack)
    await login(client, "dev@northwind.dev")

    foreign = await _callback(client, slack.authorize(await _start(client), "U0DEV1", "T0OTHER"))
    grid = await _callback(client, slack.authorize(await _start(client), "W0DEV1", TEAM, enterprise="E0GRID"))

    assert foreign == {"link_error": ["foreign_workspace"]}
    assert grid == {"link_error": ["foreign_workspace"]}, "an Enterprise Grid account is refused"
    assert (await _mine(client))["items"] == [], "nothing was recorded"
    assert slack.tokens, "the sign-in happened; the refusal is the platform's"
    stored = await _everything_stored()
    assert all(token not in stored for token in slack.tokens)


async def test_a_chat_account_is_never_declared(client: AsyncClient, admin: str, slack: FakeSlack) -> None:
    dev = await _member(client, "dev@northwind.dev")

    for body in (
        {"provider": "slack", "external_id": "U0DEV1", "login": "dev"},
        {"provider": "slack", "base_url": f"https://slack.com/{TEAM}", "external_id": "5", "login": "d"},
    ):
        refused = await client.post(f"{ORG}/members/{dev}/linked-accounts", json=body)
        assert refused.status_code == 422, refused.text

    listed = await client.get(f"{ORG}/members/{dev}/linked-accounts")
    assert listed.status_code == 200 and listed.json()["items"] == []
    # The service itself refuses it too, whoever calls it.
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.services import linked_accounts as service

    async with session_scope() as session:
        with pytest.raises(ApiError):
            await service.declare(
                session,
                Principal(user_id="u", email="admin@northwind.dev"),
                "org",
                dev,
                service.Declared("slack", f"https://slack.com/{TEAM}", "U0DEV1", "dev"),
            )


async def test_a_chat_connector_needs_the_teams_it_allows(client: AsyncClient, admin: str) -> None:
    for config in (
        {"client_id": "c"},
        {"client_id": "c", "allowed_tenants": []},
        {"client_id": "c", "allowed_tenants": [""]},
        {"allowed_tenants": [TEAM]},
    ):
        refused = await client.post(
            f"{ORG}/connectors",
            json={
                "name": "slack",
                "kind": "chat_account",
                "type": "slack-oidc",
                "config": config,
                "secret_values": {"client_secret": "s"},
            },
        )
        assert refused.status_code == 422, (config, refused.text)


async def test_one_slack_account_belongs_to_one_member_and_a_team_is_its_own_instance(
    client: AsyncClient, admin: str, slack: FakeSlack
) -> None:
    await _member(client, "dev@northwind.dev")
    await _member(client, "eve@northwind.dev")
    await _configure(client, slack, ["T0NORTH", "T0SOUTH"])

    await login(client, "dev@northwind.dev")
    assert await _callback(client, slack.authorize(await _start(client), "U0SAME", "T0NORTH")) == {
        "linked": ["slack"]
    }
    await login(client, "eve@northwind.dev")
    assert await _callback(client, slack.authorize(await _start(client), "U0SAME", "T0NORTH")) == {
        "link_error": ["taken"]
    }
    # The same user id in another team is another account.
    assert await _callback(client, slack.authorize(await _start(client), "U0SAME", "T0SOUTH")) == {
        "linked": ["slack"]
    }
    [mine] = (await _mine(client))["items"]
    assert mine["base_url"] == "https://slack.com/T0SOUTH"
