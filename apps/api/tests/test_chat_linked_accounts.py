"""A member proves their Slack, Entra or Notion account by the vendor's sign-in (S89-60, S89-61, ADR 0245).

An organisation administrator configures the Slack OAuth client as a `chat_account` connector of type
`slack-oidc`, naming the teams whose accounts may be linked. A member starts the link and signs in at Slack
(the fake plays it); the callback records the Slack user id within the team as a VERIFIED link. A team nobody
named is refused and nothing is recorded; a chat account is never declared by an administrator; no token is
kept.

Entra (`entra-oidc`) is proven by OIDC with PKCE and keyed by the `oid` within its `tid` (an `oid` is only
unique in its directory); Notion (`notion-oidc`) by OAuth with `owner=user`, the token response naming the
person, and the token dropped (S89-61).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.chat_accounts import FakeEntra, FakeNotion, FakeSlack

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


@pytest.fixture
def entra() -> Iterator[FakeEntra]:
    from tranibor_api.services.linked_accounts import set_chat_transport

    fake = FakeEntra()
    set_chat_transport(fake.transport(), "entra")
    yield fake
    set_chat_transport(None, "entra")


@pytest.fixture
def notion() -> Iterator[FakeNotion]:
    from tranibor_api.services.linked_accounts import set_chat_transport

    fake = FakeNotion()
    set_chat_transport(fake.transport(), "notion")
    yield fake
    set_chat_transport(None, "notion")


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


TENANT = "1a2b3c4d-2222-3333-4444-5555abcdef55"
OTHER_TENANT = "9a9b9c9d-8888-7777-6666-5555abcdef99"
OID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
WORKSPACE = "6a7b8c9d-0000-1111-2222-333344445555"
PERSON = "d1d1d1d1-2222-3333-4444-555566667777"


async def _declare_chat(
    client: AsyncClient, type_name: str, fake: FakeEntra | FakeNotion, tenants: list[str], name: str
) -> None:
    created = await client.post(
        f"{ORG}/connectors",
        json={
            "name": name,
            "kind": "chat_account",
            "type": type_name,
            "config": {"client_id": fake.client_id, "allowed_tenants": tenants},
            "secret_values": {"client_secret": fake.client_secret},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text


async def _start_of(client: AsyncClient, provider: str, instance: str) -> str:
    started = await client.post(
        f"/api/v1/me/linked-accounts/{provider}/start", params={"org": "northwind", "instance": instance}
    )
    assert started.status_code == 200, started.text
    return str(started.json()["authorization_url"])


async def test_an_entra_account_is_linked_by_oidc_with_pkce_keyed_by_oid_in_its_tenant(
    client: AsyncClient, admin: str, entra: FakeEntra
) -> None:
    await _member(client, "dev@northwind.dev")
    await _declare_chat(client, "entra-oidc", entra, [TENANT, OTHER_TENANT.upper()], "entra")
    await login(client, "dev@northwind.dev")
    [offered] = (await _mine(client))["instances"]
    assert offered == {
        "org": "northwind",
        "instance": "entra",
        "provider": "entra",
        "base_url": "https://login.microsoftonline.com",
    }

    url = await _start_of(client, "entra", "entra")
    query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert url.startswith("https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize?")
    assert query["scope"] == "openid profile" and query["code_challenge_method"] == "S256"
    assert query["code_challenge"] and query["nonce"]

    assert await _callback(client, entra.authorize(url, OID, TENANT)) == {"linked": ["entra"]}
    [link] = (await _mine(client))["items"]
    assert link["provider"] == "entra" and link["external_id"] == OID
    assert link["base_url"] == f"https://login.microsoftonline.com/{TENANT}", "the instance is the directory"
    assert link["verified"] is True and link["connector"] == "entra"
    token_form = parse_qs(entra.requests[0].content.decode())
    assert token_form["client_secret"] == [entra.client_secret], (
        "the sealed secret reached the token endpoint"
    )
    assert token_form["code_verifier"], "the PKCE verifier went with the code"

    # The same oid in another directory is another account; the allowed list is compared in lower case.
    assert await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID, OTHER_TENANT)
    )
    assert {i["base_url"] for i in (await _mine(client))["items"]} == {
        f"https://login.microsoftonline.com/{TENANT}",
        f"https://login.microsoftonline.com/{OTHER_TENANT}",
    }
    # A directory spelling its id in capitals is the same directory, not a second instance.
    assert await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID.upper(), TENANT.upper())
    )
    assert len((await _mine(client))["items"]) == 2, "no second instance by case"
    # No token is kept: neither the access token nor the ID token is in what is stored or said.
    assert len(entra.tokens) == 6
    stored, said = await _everything_stored(), str(await _mine(client))
    assert all(token not in stored and token not in said for token in entra.tokens)


async def test_an_entra_account_of_another_directory_or_a_replayed_sign_in_is_refused(
    client: AsyncClient, admin: str, entra: FakeEntra
) -> None:
    await _member(client, "dev@northwind.dev")
    await _member(client, "eve@northwind.dev")
    await _declare_chat(client, "entra-oidc", entra, [TENANT], "entra")
    await login(client, "dev@northwind.dev")

    foreign = await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID, OTHER_TENANT)
    )
    entra.echo_nonce = False
    unasked = await _callback(client, entra.authorize(await _start_of(client, "entra", "entra"), OID, TENANT))
    entra.echo_nonce, entra.audience = True, "another-application"
    wrong_audience = await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID, TENANT)
    )
    entra.audience, entra.omit_nonce = None, True
    no_nonce = await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID, TENANT)
    )
    entra.omit_nonce, entra.issuer_tenant = False, OTHER_TENANT
    wrong_issuer = await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID, TENANT)
    )
    entra.issuer_tenant = None

    assert foreign == {"link_error": ["foreign_workspace"]}
    assert unasked == {"link_error": ["forge_refused"]}, "an ID token answering another nonce proves nothing"
    assert wrong_audience == {"link_error": ["forge_refused"]}
    assert no_nonce == {"link_error": ["forge_refused"]}, "a nonce claim is required"
    assert wrong_issuer == {"link_error": ["forge_refused"]}, "iss must name the directory of tid"
    assert (await _mine(client))["items"] == [], "nothing was recorded"

    assert await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID, TENANT)
    ) == {"linked": ["entra"]}
    await login(client, "eve@northwind.dev")
    assert await _callback(
        client, entra.authorize(await _start_of(client, "entra", "entra"), OID, TENANT)
    ) == {"link_error": ["taken"]}


async def test_a_notion_account_is_linked_by_oauth_as_the_user_and_the_token_is_dropped(
    client: AsyncClient, admin: str, notion: FakeNotion
) -> None:
    await _member(client, "dev@northwind.dev")
    await _declare_chat(client, "notion-oidc", notion, [WORKSPACE], "notion")
    await login(client, "dev@northwind.dev")

    url = await _start_of(client, "notion", "notion")
    query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert url.startswith("https://api.notion.com/v1/oauth/authorize?")
    assert query["owner"] == "user" and query["response_type"] == "code" and "scope" not in query

    assert await _callback(client, notion.authorize(url, PERSON, WORKSPACE)) == {"linked": ["notion"]}
    [link] = (await _mine(client))["items"]
    assert link["provider"] == "notion" and link["external_id"] == PERSON
    assert link["base_url"] == f"https://www.notion.so/{WORKSPACE}"
    assert link["verified"] is True and link["avatar_url"] and link["connector"] == "notion"
    [token] = notion.tokens
    assert token not in await _everything_stored() and token not in str(await _mine(client))
    assert "never-read@example.test" not in await _everything_stored(), "the e-mail is not kept either"


async def test_a_notion_workspace_token_or_a_foreign_workspace_is_refused(
    client: AsyncClient, admin: str, notion: FakeNotion
) -> None:
    await _member(client, "dev@northwind.dev")
    await _declare_chat(client, "notion-oidc", notion, [WORKSPACE], "notion")
    await login(client, "dev@northwind.dev")

    foreign = await _callback(
        client, notion.authorize(await _start_of(client, "notion", "notion"), PERSON, OTHER_TENANT)
    )
    bot = await _callback(
        client,
        notion.authorize(await _start_of(client, "notion", "notion"), PERSON, WORKSPACE, owner="workspace"),
    )

    assert foreign == {"link_error": ["foreign_workspace"]}
    assert bot == {"link_error": ["forge_refused"]}, "a token that is not a person's proves nobody"
    assert (await _mine(client))["items"] == []
    stored = await _everything_stored()
    assert notion.tokens and all(token not in stored for token in notion.tokens)


async def test_an_entra_or_notion_account_is_never_declared_and_the_connector_needs_its_tenants(
    client: AsyncClient, admin: str
) -> None:
    dev = await _member(client, "dev@northwind.dev")
    for provider in ("entra", "notion"):
        refused = await client.post(
            f"{ORG}/members/{dev}/linked-accounts",
            json={"provider": provider, "external_id": OID, "login": "d"},
        )
        assert refused.status_code == 422, refused.text
    assert (await client.get(f"{ORG}/members/{dev}/linked-accounts")).json()["items"] == []

    for type_name in ("entra-oidc", "notion-oidc"):
        for config in (
            {"client_id": "c"},
            {"client_id": "c", "allowed_tenants": []},
            {"client_id": "c", "allowed_tenants": ["not-a-guid"]},
            {"allowed_tenants": [TENANT]},
        ):
            refused = await client.post(
                f"{ORG}/connectors",
                json={
                    "name": "chat",
                    "kind": "chat_account",
                    "type": type_name,
                    "config": config,
                    "secret_values": {"client_secret": "s"},
                },
            )
            assert refused.status_code == 422, (type_name, config, refused.text)
