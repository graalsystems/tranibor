"""What the console shows of an installed connector beyond its row (OR-1204-22).

The installed list is a table (ADR 0265) whose rows open a connector's own page: each connector says
what it is for (the organisation's description, else its plugin's, else its server's), its version, its
address, how the platform signs in to it, when and by whom it was installed, and how many tools it has,
even when the list leaves its tools out.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import add_member
from .catalogue_kit import project_only

ORG = "/api/v1/orgs/northwind"
TOOLS: list[dict[str, Any]] = [
    {"name": "lookup", "description": "read", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
    {"name": "order", "description": "write", "inputSchema": {"type": "object"}},
    {"name": "stock", "description": "read", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
]  # fmt: skip


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(
        tools=[dict(o) for o in TOOLS],
        token="vendor-key",
        server_info={"name": "vendor-mcp", "version": "2.3.1", "description": "Tracks the vendor's orders."},
    )
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_VIEW_TEST", "vendor-key")
    yield server


async def _declare(client: AsyncClient, **extra: Any) -> dict[str, Any]:
    body = {
        "name": "vendor",
        "type": "mcp",
        "config": {"url": "https://vendor.test/mcp"},
        "secret_refs": {"token": "env:CONNECTOR_VIEW_TEST"},
        **extra,
    }
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text
    return dict(created.json())


async def test_a_declared_server_says_its_address_its_sign_in_and_who_installed_it(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    created = await _declare(client)
    assert created["url"] == "https://vendor.test/mcp"
    assert created["auth_mode"] == "token"
    assert created["created_by"] == "admin@northwind.dev"
    assert created["created_at"]
    assert created["operation_count"] == 0
    assert created["description"] is None and created["description_source"] is None
    assert created["version"] is None


async def test_a_discovery_keeps_the_servers_version_and_description(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    assert (await client.post(f"{ORG}/connectors/vendor/discover")).status_code == 200
    shown = (await client.get(f"{ORG}/connectors/vendor")).json()
    assert shown["version"] == "2.3.1"
    assert shown["description"] == "Tracks the vendor's orders."
    assert shown["description_source"] == "server"
    assert shown["operation_count"] == 3


async def test_the_organisations_description_wins_and_an_empty_one_gives_the_servers_back(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _declare(client)
    await client.post(f"{ORG}/connectors/vendor/discover")
    described = await client.patch(
        f"{ORG}/connectors/vendor", json={"description": "  Orders laptops from the vendor.  "}
    )
    assert described.status_code == 200, described.text
    assert described.json()["description"] == "Orders laptops from the vendor."
    assert described.json()["description_source"] == "organisation"
    # Only its words changed: the discovered state is kept, not reset to `unknown` as a new config would.
    assert described.json()["status"] == "ok"
    cleared = (await client.patch(f"{ORG}/connectors/vendor", json={"description": ""})).json()
    assert cleared["description"] == "Tracks the vendor's orders."
    assert cleared["description_source"] == "server"
    async with session_scope() as session:
        actions = [r.action for r in (await session.execute(select(AuditLog))).scalars()]
    assert actions.count("org.connector.describe") == 2


async def test_a_description_is_given_at_the_declaration_and_bounded(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    created = await _declare(client, description="The vendor's order desk.")
    assert created["description"] == "The vendor's order desk."
    too_long = await client.patch(f"{ORG}/connectors/vendor", json={"description": "x" * 501})
    assert too_long.status_code == 422


async def test_only_the_administrator_describes_a_connector(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    await add_member(client, "owner@northwind.dev", "project_owner", "billing-api")
    await project_only(client, "owner@northwind.dev")
    refused = await client.patch(f"{ORG}/connectors/vendor", json={"description": "mine"})
    assert refused.status_code == 403


async def test_the_list_summary_counts_the_tools_without_listing_them(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    await client.post(f"{ORG}/connectors/vendor/discover")
    summary = (await client.get(f"{ORG}/connectors", params={"summary": "true"})).json()["items"]
    row = next(item for item in summary if item["name"] == "vendor")
    assert row["operations"] == [] and row["operation_count"] == 3
    full = (await client.get(f"{ORG}/connectors")).json()["items"]
    assert len(next(item for item in full if item["name"] == "vendor")["operations"]) == 3


async def test_a_plugin_server_reads_its_plugins_description_and_version(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, OrgConnector, OrgPlugin
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            OrgPlugin(
                org_id=org_id,
                name="dns-ovh",
                source="catalogue",
                version="0.1.2",
                digest="sha256:0",
                manifest={
                    "metadata": {"name": "dns-ovh", "description": "Serve DNS zones hosted at OVHcloud."}
                },
            )
        )
        session.add(
            OrgConnector(
                org_id=org_id,
                name="dns-ovh",
                kind="mcp",
                type="mcp",
                config={},
                plugin_server={"plugin": "dns-ovh", "version": "0.1.2", "url": "http://dns-ovh.svc:8080/mcp"},
                created_by="plugin:dns-ovh",
            )
        )
    shown = next(
        item
        for item in (await client.get(f"{ORG}/connectors", params={"summary": "true"})).json()["items"]
        if item["name"] == "dns-ovh"
    )
    assert shown["description"] == "Serve DNS zones hosted at OVHcloud."
    assert shown["description_source"] == "plugin"
    assert shown["version"] == "0.1.2"
    assert shown["url"] == "http://dns-ovh.svc:8080/mcp"
    assert shown["auth_mode"] == "platform"


def _connector(**fields: Any) -> Any:
    base: dict[str, Any] = {"type": "mcp", "config": {}, "secret_refs": None, "plugin_server": None}
    return SimpleNamespace(**{**base, **fields})


@pytest.mark.parametrize(
    ("fields", "mode"),
    [
        ({}, "none"),
        ({"secret_refs": {"token": "store:x"}}, "token"),
        ({"secret_refs": {"token": "store:x"}, "config": {"auth_scheme": "basic"}}, "basic"),
        ({"config": {"auth_scheme": "oauth_client_credentials"}}, "oauth_client_credentials"),
        ({"config": {"identity_modes": ["user_consent"]}}, "oauth_per_person"),
        (
            {"config": {"identity_modes": ["user_exchange"], "token_exchange": {"audience": "ada"}}},
            "identity_exchange",
        ),
        ({"type": "mcp-gateway", "config": {"server": "github"}}, "gateway"),
        ({"type": "mcp-outpost"}, "outpost"),
        ({"plugin_server": {"plugin": "dns-ovh"}}, "platform"),
        (
            {"type": "teams", "kind": "chat", "secret_refs": {"client_secret": "store:x"}},
            "oauth_client_credentials",
        ),
        ({"kind": "runtime", "secret_refs": {"client_secret": "store:x", "token": "store:y"}}, "token"),
        ({"kind": "chat_account", "secret_refs": {"client_secret": "store:x"}}, "oauth_per_person"),
        ({"kind": "forge_account", "secret_refs": {"client_secret": "store:x"}}, "oauth_per_person"),
    ],
)
def test_the_sign_in_is_read_from_the_declaration(fields: dict[str, Any], mode: str) -> None:
    from tranibor_api.services.connector_view import auth_mode_of

    assert auth_mode_of(_connector(**fields)) == mode


def test_only_the_useful_part_of_server_info_is_kept() -> None:
    from tranibor_api.services.connector_view import server_info_of

    told = {
        "serverInfo": {"name": "x", "version": "1.0", "icons": [{}], "description": " "},
        "instructions": "…",
    }
    assert server_info_of(told) == {"name": "x", "version": "1.0"}
    assert server_info_of({"serverInfo": "x"}) is None
    assert server_info_of(None) is None


async def test_installing_from_the_catalogue_copies_the_entrys_description(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    installed = await client.post(
        f"{ORG}/mcp-catalogue/github/install", json={"secret_refs": {"token": "env:CONNECTOR_VIEW_TEST"}}
    )
    assert installed.status_code == 201, installed.text
    entries = (await client.get(f"{ORG}/mcp-catalogue")).json()["entries"]
    entry = next(e for e in entries if e["id"] == "github")
    assert installed.json()["description"] == entry["description"]
    assert installed.json()["description_source"] == "organisation"


# ---- the name people read and the link to the application (ADR 0292) ----


async def test_the_organisations_name_and_link_win_and_the_technical_name_stays(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    created = await _declare(client)
    assert (created["title"], created["title_source"]) == ("vendor", "name")
    assert created["website_url"] is None and created["website_url_source"] is None
    await client.post(f"{ORG}/connectors/vendor/discover")
    renamed = await client.patch(
        f"{ORG}/connectors/vendor", json={"title": "  Keystone ", "website_url": "https://keystone.test/app"}
    )
    assert renamed.status_code == 200, renamed.text
    shown = renamed.json()
    assert (shown["name"], shown["title"], shown["title_source"]) == ("vendor", "Keystone", "organisation")
    assert (shown["website_url"], shown["website_url_source"]) == (
        "https://keystone.test/app",
        "organisation",
    )
    assert shown["status"] == "ok", "a name resets neither the state nor the discovery"
    cleared = (await client.patch(f"{ORG}/connectors/vendor", json={"title": "", "website_url": ""})).json()
    assert cleared["title_source"] != "organisation" and cleared["website_url_source"] != "organisation"
    async with session_scope() as session:
        actions = [r.action for r in (await session.execute(select(AuditLog))).scalars()]
    assert actions.count("org.connector.rename") == 2


@pytest.mark.parametrize(
    "address", ["javascript:alert(1)", "keystone.test", "https://", "https://me:pw@keystone.test"]
)
async def test_a_link_a_browser_would_run_or_that_holds_a_credential_is_refused(
    client: AsyncClient, project: dict[str, Any], vendor: Any, address: str
) -> None:
    await _declare(client)
    refused = await client.patch(f"{ORG}/connectors/vendor", json={"website_url": address})
    assert refused.status_code == 422, refused.text


async def test_only_the_administrator_renames_a_connector(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    await add_member(client, "owner@northwind.dev", "project_owner", "billing-api")
    await project_only(client, "owner@northwind.dev")
    refused = await client.patch(f"{ORG}/connectors/vendor", json={"title": "Mine"})
    assert refused.status_code == 403


def test_a_servers_own_title_and_https_link_show_without_the_organisations() -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.services.broker import announced_name
    from tranibor_api.services.connector_view import title_of, website_of

    told = OrgConnector(
        name="pharos-bi", server_info={"title": "Pharos", "websiteUrl": "https://pharos.test"}
    )
    assert title_of(told) == ("Pharos", "server")
    assert website_of(told) == ("https://pharos.test", "server")
    # What the model reads of a connector is the administrator's word, never an unreviewed announcement.
    assert announced_name(told) == "pharos-bi"
    told.title = "Group figures"
    assert title_of(told) == ("Group figures", "organisation")
    assert announced_name(told) == "Group figures, pharos-bi"
    unsafe = OrgConnector(name="x", server_info={"websiteUrl": "javascript:alert(1)"})
    assert website_of(unsafe) == (None, None)
