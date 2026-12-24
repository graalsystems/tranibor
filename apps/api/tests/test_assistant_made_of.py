"""What an installed assistant shows of what it is made of (S63-88, issue #2677).

Each guard has its test:
- the person's Sources tab reads each need's bound connector (name, type), whether their conversations can
  reach it, and operation by operation whether a call can be made; an unbound need says so;
- the link to the connector's page follows the right to read the organisation's connectors;
- the card says whether the caller manages the installation;
- `made-of` gives the plugin, the agent with its version and model in the caller's own space, the caps and
  limits in force and the guardrails, to those who manage the installation only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import ASGITransport, AsyncClient

from .conftest import login
from .kits.assistant_install import (
    MARKET,
    NEWS,
    ORG,
    OWNERS,
    _bind,
    _connector,
    _install,
    _member,
    _plugin,
    offline,  # noqa: F401
)


async def _session_of(app: Any, email: str) -> AsyncClient:
    other = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await login(other, email)
    return other


async def _set_operation(name: str, **values: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (
            await session.execute(select(ConnectorOperation).where(ConnectorOperation.name == name))
        ).scalar_one()
        for key, value in values.items():
            setattr(row, key, value)


async def _set_connector(name: str, **values: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == name))).scalar_one()
        for key, value in values.items():
            setattr(row, key, value)


async def _needs(reader: AsyncClient) -> dict[str, dict[str, Any]]:
    mine = await reader.get("/api/v1/me/assistants")
    assert mine.status_code == 200, mine.text
    (item,) = mine.json()["items"]
    return {n["need"]: n for n in item["needs"]}


async def test_sources_name_the_bound_connector_and_what_a_conversation_can_call(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    await _member(client, "reader@northwind.dev", ["investors"])
    await _plugin(client)
    await _install(client, audience_groups=["investors"])
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    await _bind(client, "news", "news-feed")
    await _bind(client, "market_data", "markets")
    reader = await _session_of(app, "reader@northwind.dev")

    needs = await _needs(reader)
    news = needs["news"]
    assert news["bound"] is True
    assert news["connector"] == {
        "name": "news-feed",
        "type": "mcp",
        "enabled": True,
        "reachable": True,
        "link": True,
    }
    assert news["operations"] == [
        {"name": "search_news", "access": "read", "available": True, "disabled": False},
        {"name": "get_article", "access": "read", "available": True, "disabled": False},
    ]
    # An optional need the installation left unbound says so, with no connector.
    assert needs["bank_accounts"]["bound"] is False
    assert needs["bank_accounts"]["connector"] is None
    assert [o["name"] for o in needs["bank_accounts"]["operations"]] == ["list_accounts", "list_transactions"]

    # An operation the organisation keeps forbidden cannot be called: the tab says which.
    await _set_operation("get_article", policy="forbidden")
    ops = {o["name"]: o["available"] for o in (await _needs(reader))["news"]["operations"]}
    assert ops == {"search_news": True, "get_article": False}

    # A connector kept to selected projects after the need was bound is not reachable from a space it is not
    # turned on for: the binding was made while it was open, so it lifts nothing (S63-89, ADR 0133 amendment).
    await _set_connector("news-feed", availability="selected_projects")
    assert (await _needs(reader))["news"]["connector"]["reachable"] is False
    # Made available in spaces (ADR 0348 §6, S105-05), it reaches every member's space.
    await _set_connector("news-feed", available_in_spaces=True)
    assert (await _needs(reader))["news"]["connector"]["reachable"] is True
    await _set_connector("news-feed", available_in_spaces=False)
    # The administrator binds it again while it is restricted: the binding lifts the restriction.
    assert (await _bind(client, "news", "news-feed")).status_code == 200
    assert (await _needs(reader))["news"]["connector"]["reachable"] is True


async def test_the_link_to_the_connector_follows_the_right_to_read_connectors(
    client: AsyncClient,
    org: str,
    offline: Path,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AssistantInstallation, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.assistant_sources import needs_for
    from tranibor_api.services.assistants import manifest

    await _plugin(client)
    await _install(client)
    await _connector("news-feed", NEWS)
    await _bind(client, "news", "news-feed")
    async with session_scope() as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        row = (await session.execute(select(AssistantInstallation))).scalar_one()
        document = await manifest(session, row)
        assert document is not None
        member = Principal(user_id="u1", email="m@northwind.dev", org_roles={"northwind": "viewer"})
        stranger = Principal(user_id="u2", email="s@elsewhere.dev", org_roles={})
        seen = {n.need: n for n in await needs_for(session, member, organisation, row, document)}
        unseen = {n.need: n for n in await needs_for(session, stranger, organisation, row, document)}
    assert seen["news"].connector is not None and seen["news"].connector.link is True
    assert unseen["news"].connector is not None and unseen["news"].connector.link is False
    assert unseen["news"].connector.name == "news-feed"


async def test_the_card_says_who_manages_the_installation(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    await _member(client, "owner@northwind.dev", [OWNERS, "investors"])
    await _member(client, "reader@northwind.dev", ["investors"])
    await _plugin(client)
    await _install(client, owner_groups=[OWNERS], audience_groups=["investors"])
    owner = await _session_of(app, "owner@northwind.dev")
    reader = await _session_of(app, "reader@northwind.dev")
    assert (await owner.get("/api/v1/me/assistants")).json()["items"][0]["can_manage"] is True
    assert (await reader.get("/api/v1/me/assistants")).json()["items"][0]["can_manage"] is False


async def test_made_of_tells_the_agent_caps_limits_and_guardrails_to_its_managers(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    await _member(client, "owner@northwind.dev", [OWNERS])
    await _member(client, "other@northwind.dev", ["somebody-else"])
    await _plugin(client)
    await _install(client, owner_groups=[OWNERS])
    url = f"{ORG}/assistants/investment-assistant/made-of"

    owner = await _session_of(app, "owner@northwind.dev")
    before = await owner.get(url)
    assert before.status_code == 200, before.text
    body = before.json()
    assert (body["plugin"], body["plugin_version"]) == ("investment-assistant", "0.1.0")
    assert body["caps"] == {
        "per_user_month_usd": 20.0,
        "per_conversation_usd": 2.0,
        "per_installation_month_usd": 500.0,
    }
    assert body["conversation"] == {"max_turns": 60, "retention_days": 30, "idle_close_minutes": 240}
    # Every member has their space (S105-03): the agent is resolved in the owner's, as it is below.
    assert body["space"] is not None and body["space"].startswith("personal-")
    assert body["agent"]["slug"] == "investment-analyst"

    async with session_scope() as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        user = (await session.execute(select(User).where(User.email == "owner@northwind.dev"))).scalar_one()
        space = await space_of(session, organisation, user)
        space_slug = space.slug
    after = (await owner.get(url)).json()
    assert after["space"] == space_slug
    agent = after["agent"]
    assert agent["refused"] is None, agent
    assert isinstance(agent["version"], int)
    assert agent["model"]["requested"]
    assert {s["name"] for s in after["guardrails"]["content"]} >= {"injection", "secrets"}

    other = await _session_of(app, "other@northwind.dev")
    assert (await other.get(url)).status_code == 403
    assert (await client.get(f"{ORG}/assistants/nothing/made-of")).status_code == 404


async def test_made_of_lists_only_the_checks_a_discussion_goes_through(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    """A denied topic written at the ceiling holds a workflow's runs, never a discussion (ADR 0257): the card
    of an assistant does not promise it (S91-40)."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import CEILING_KEY

    await _member(client, "owner@northwind.dev", [OWNERS])
    await _plugin(client)
    await _install(client, owner_groups=[OWNERS])
    content = {
        "pii": {"mode": "mask", "types": ["email"]},
        "denied_topics": {"mode": "block", "topics": ["Our pricing"]},
        "moderation": {"mode": "warn", "categories": ["hate"]},
        "grounding": {"mode": "warn", "min_score": 0.5},
    }
    async with session_scope() as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        organisation.settings = {
            **(organisation.settings or {}),
            CEILING_KEY: {"ceiling": {"content": content}},
        }
    owner = await _session_of(app, "owner@northwind.dev")
    card = (await owner.get(f"{ORG}/assistants/investment-assistant/made-of")).json()
    assert {s["name"] for s in card["guardrails"]["content"]} == {"injection", "secrets", "pii"}


async def test_the_catalogue_says_what_a_need_reads_and_its_operations() -> None:
    from tranibor_api.services.assistant_catalogue import needs_of

    (need,) = needs_of(
        {
            "tools": [
                {
                    "need": "finance",
                    "description": "The finance figures the person may read.",
                    "operations": ["get_unpaid_invoices"],
                    "access": "read",
                    "identity": "user_exchange",
                    "required": True,
                }
            ]
        }
    )
    assert need.description == "The finance figures the person may read."
    assert [(o.name, o.access, o.available) for o in need.operations] == [
        ("get_unpaid_invoices", "read", None)
    ]
    assert need.bound is None and need.connector is None
