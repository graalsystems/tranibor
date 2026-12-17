"""The MCP catalogue: browse it, install an entry as a governed connector (ADR 0065, S39-10c).

An entry is an offer. Installing declares an ordinary `mcp` connector through the one door
connectors already use: the administrator only, the secret by reference, the tools born closed on
the first discovery.
"""

from __future__ import annotations

import pathlib
from collections.abc import Iterator
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from tranibor_core import mcp_catalogue

from .conftest import login

BASE = "/api/v1/orgs/northwind/mcp-catalogue"
TOOLS: list[dict[str, Any]] = [
    {"name": "search", "description": "search", "inputSchema": {"type": "object"},
     "annotations": {"readOnlyHint": True}},
    {"name": "create_issue", "description": "write", "inputSchema": {"type": "object"}},
]  # fmt: skip


@pytest.fixture(autouse=True)
def _fresh_catalogue_cache() -> Iterator[None]:
    mcp_catalogue.load_with_site.cache_clear()
    yield
    mcp_catalogue.load_with_site.cache_clear()


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The server behind the catalogue's entries, faked: it demands the connector's key."""
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(t) for t in TOOLS], token="vendor-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_CATALOGUE_TEST", "vendor-key")
    return server


def _by_id(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["id"]: e for e in body["entries"]}


async def test_a_member_lists_the_catalogue_and_nothing_is_installed(client: AsyncClient, admin: str) -> None:
    listed = await client.get(BASE)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    shipped = mcp_catalogue.load()
    assert body["meta"]["catalogue_version"] == shipped.meta.catalogue_version
    assert len(body["entries"]) == len(shipped.entries) >= 90
    assert {e["state"] for e in body["entries"]} == {"available"}
    assert all(e["installed_as"] == [] for e in body["entries"])
    assert (await client.get("/api/v1/orgs/northwind/connectors")).json()["items"] == [], (
        "listing enables nothing"
    )
    github = _by_id(body)["github"]
    assert github["install"] == "installable" and github["official"] is True
    assert github["remote"]["url"] == "https://api.githubcopilot.com/mcp/"
    assert _by_id(body)["notion"]["install"] == "needs_oauth"
    assert _by_id(body)["playwright"]["install"] == "needs_hosting"


async def test_a_hosted_entry_says_when_it_last_answered_and_a_stdio_one_does_not(
    client: AsyncClient, admin: str
) -> None:
    entries = _by_id((await client.get(BASE)).json())
    shipped = mcp_catalogue.load()
    assert any(e.probed_at for e in shipped.entries)
    # Each entry says the day the recorder saw it answer, and none where it never did: no invented
    # day. Compared with the shipped file, not a named entry, so a weekly refresh keeps it true.
    for entry in shipped.entries:
        day = entry.probed_at.isoformat() if entry.probed_at else None
        assert entries[entry.id]["probed_at"] == day, entry.id
    assert entries["playwright"]["probed_at"] is None


async def test_the_filters_narrow_the_list(client: AsyncClient, admin: str) -> None:
    everything = (await client.get(BASE)).json()["entries"]
    only_official = (await client.get(BASE, params={"official": "true"})).json()["entries"]
    assert 0 < len(only_official) < len(everything) and all(e["official"] for e in only_official)
    installable = (await client.get(BASE, params={"install": "installable"})).json()["entries"]
    assert installable and all(e["install"] == "installable" for e in installable)
    by_text = (await client.get(BASE, params={"q": "GITHUB"})).json()["entries"]
    assert "github" in {e["id"] for e in by_text} and len(by_text) < len(everything)
    by_category = (await client.get(BASE, params={"category": "databases"})).json()["entries"]
    assert by_category and all("databases" in e["categories"] for e in by_category)
    assert (await client.get(BASE, params={"install": "nonsense"})).status_code == 422


async def test_a_stranger_cannot_read_it(client: AsyncClient, admin: str) -> None:
    await client.get("/api/v1/auth/logout")
    client.cookies.clear()
    assert (await client.get(BASE)).status_code in {401, 403}


async def test_install_declares_a_closed_connector_with_a_reference(
    client: AsyncClient, admin: str, vendor: Any
) -> None:
    installed = await client.post(
        f"{BASE}/github/install", json={"secret_refs": {"token": "env:CONNECTOR_CATALOGUE_TEST"}}
    )
    assert installed.status_code == 201, installed.text
    connector = installed.json()
    version = mcp_catalogue.load().meta.catalogue_version
    assert connector["name"] == "github" and connector["type"] == "mcp" and connector["kind"] == "mcp"
    assert connector["config"] == {"url": "https://api.githubcopilot.com/mcp/"}
    assert connector["secret_refs"] == {"token": "env:CONNECTOR_CATALOGUE_TEST"}
    assert connector["catalogue_entry"] == f"github@{version}"
    assert connector["operations"] == [], "no operation is declared: they are discovered"

    discovered = await client.post("/api/v1/orgs/northwind/connectors/github/discover")
    assert discovered.status_code == 200, discovered.text
    operations = (await client.get("/api/v1/orgs/northwind/connectors/github")).json()["operations"]
    assert {o["name"]: o["policy"] for o in operations} == {
        "search": "forbidden",
        "create_issue": "forbidden",
    }
    for _, headers, _ in vendor.received:
        assert headers["authorization"] == "Bearer vendor-key", "the connector's key, resolved in the API"

    state = _by_id((await client.get(BASE)).json())["github"]
    assert state["state"] == "installed" and state["installed_as"] == ["github"]


async def test_install_leaves_an_audit_row_naming_the_entry(client: AsyncClient, admin: str) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await client.post(f"{BASE}/exa/install", json={"name": "web-search"})
    async with session_scope() as session:
        rows = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "org.connector.create")))
            .scalars()
            .all()
        )
    (row,) = rows
    assert row.payload["name"] == "web-search"
    assert row.payload["catalogue"] == f"exa@{mcp_catalogue.load().meta.catalogue_version}"


async def test_only_the_administrator_installs(client: AsyncClient, admin: str) -> None:
    member = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "po@northwind.dev", "role": "project_owner"}
    )
    assert member.status_code in {200, 201}
    await login(client, "po@northwind.dev")
    assert (await client.get(BASE)).status_code == 200, "a member browses"
    refused = await client.post(f"{BASE}/exa/install", json={})
    assert refused.status_code == 403
    assert (await client.get("/api/v1/orgs/northwind/connectors")).json()["items"] == []


async def test_an_oauth_entry_and_a_hosted_process_are_refused_with_the_reason(
    client: AsyncClient, admin: str
) -> None:
    oauth = await client.post(f"{BASE}/notion/install", json={})
    assert oauth.status_code == 422 and "OAuth" in oauth.text
    hosting = await client.post(f"{BASE}/playwright/install", json={})
    assert hosting.status_code == 422 and "local process" in hosting.text
    assert (await client.post(f"{BASE}/no-such-server/install", json={})).status_code == 404
    assert (await client.get("/api/v1/orgs/northwind/connectors")).json()["items"] == []


async def test_a_taken_name_is_a_conflict_and_the_name_defaults_to_the_id(
    client: AsyncClient, admin: str
) -> None:
    assert (await client.post(f"{BASE}/exa/install", json={})).status_code == 201
    again = await client.post(f"{BASE}/exa/install", json={})
    assert again.status_code == 409
    other = await client.post(f"{BASE}/exa/install", json={"name": "exa-two"})
    assert other.status_code == 201
    entry = _by_id((await client.get(BASE)).json())["exa"]
    assert sorted(entry["installed_as"]) == ["exa", "exa-two"]


async def test_a_secret_in_clear_or_a_missing_one_is_refused(client: AsyncClient, admin: str) -> None:
    clear = await client.post(
        f"{BASE}/github/install", json={"secret_refs": {"token": "ghp_not_a_reference"}}
    )
    assert clear.status_code == 422, clear.text
    missing = await client.post(f"{BASE}/github/install", json={})
    assert missing.status_code == 422 and "secret_refs.token" in missing.text
    unwanted = await client.post(f"{BASE}/exa/install", json={"secret_refs": {"token": "env:CONNECTOR_X"}})
    assert unwanted.status_code == 422 and "no credential" in unwanted.text
    assert (await client.get("/api/v1/orgs/northwind/connectors")).json()["items"] == []


async def test_atlassian_rovo_installs_with_a_service_account_key(
    client: AsyncClient, admin: str, vendor: Any
) -> None:
    """Rovo takes an API token since 2026 (Atlassian's API token page, read 2026-10-28): a service
    account key as Bearer on `/v2/mcp`. The catalogue listed it as OAuth only, so it could not be
    installed although the `mcp` connector carries exactly that."""
    entry = _by_id((await client.get(BASE)).json())["atlassian"]
    assert entry["install"] == "installable" and entry["auth"] == "bearer"
    installed = await client.post(
        f"{BASE}/atlassian/install", json={"secret_refs": {"token": "env:CONNECTOR_CATALOGUE_TEST"}}
    )
    assert installed.status_code == 201, installed.text
    assert installed.json()["config"] == {"url": "https://mcp.atlassian.com/v2/mcp"}
    discovered = await client.post("/api/v1/orgs/northwind/connectors/atlassian/discover")
    assert discovered.status_code == 200, discovered.text
    for _, headers, _ in vendor.received:
        assert headers["authorization"] == "Bearer vendor-key"


async def test_a_credential_typed_at_install_is_sealed_and_never_returned(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sealed secrets (ADR 0058) and the catalogue meet: the value is typed once, a reference still works."""
    import base64
    import os

    from tranibor_core.redaction import forget_secrets

    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", "k1:" + base64.b64encode(os.urandom(32)).decode())
    forget_secrets()
    typed = "vendor-key-" + "AAAA-1111"
    created = await client.post(f"{BASE}/github/install", json={"secret_values": {"token": typed}})
    assert created.status_code == 201, created.text
    assert typed not in created.text
    assert created.json()["catalogue_entry"].startswith("github@")
    assert [s["field"] for s in created.json()["secrets"]] == ["token"]
    both = await client.post(
        f"{BASE}/github/install",
        json={"name": "github-two", "secret_refs": {"token": "env:CONNECTOR_X"}},
    )
    assert both.status_code == 201, both.text


async def test_a_new_catalogue_version_shows_as_an_update(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await client.post(f"{BASE}/exa/install", json={})).status_code == 201
    shipped = mcp_catalogue.load()
    newer = shipped.model_copy(
        update={"meta": shipped.meta.model_copy(update={"catalogue_version": "2099.1.0"})}
    )
    monkeypatch.setattr(mcp_catalogue, "load", lambda: newer)
    mcp_catalogue.load_with_site.cache_clear()
    state = _by_id((await client.get(BASE)).json())["exa"]
    assert state["state"] == "update"


async def test_egress_is_declared_open_undeclared_or_unknown(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    unknown = _by_id((await client.get(BASE)).json())
    assert unknown["github"]["egress"] == "unknown", "the deployment declares nothing"

    monkeypatch.setenv("TRANIBOR_API_EGRESS_HOSTS", '["api.githubcopilot.com", "*.exa.ai"]')
    reset_settings_cache()
    declared = _by_id((await client.get(BASE)).json())
    assert declared["github"]["egress"] == "open"
    assert declared["exa"]["egress"] == "open", "a wildcard covers the subdomain"
    assert declared["context7"]["egress"] == "undeclared", "mcp.context7.com is not declared"
    assert declared["playwright"]["egress"] == "unknown", "a local process has no host to reach"


async def test_a_site_catalogue_adds_entries_after_the_shipped_one(
    client: AsyncClient, admin: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    site = tmp_path / "site.yaml"
    site.write_text(
        yaml.safe_dump(
            {"entries": [{
                "id": "insights", "title": "Insights", "description": "Our analytics MCP server.",
                "publisher": "Globex", "official": False, "reference": False, "transport": "remote",
                "remote": {"url": "https://mcp.insights.internal.example/mcp", "protocol": "streamable-http"},
                "auth": "bearer", "egress_hosts": ["mcp.insights.internal.example"], "categories": ["data"],
            }]}
        )
    )  # fmt: skip
    monkeypatch.setenv("TRANIBOR_MCP_CATALOGUE_EXTRA", str(site))
    reset_settings_cache()
    body = (await client.get(BASE)).json()
    entry = _by_id(body)["insights"]
    assert entry["origin"] == "site" and entry["install"] == "installable"
    assert _by_id(body)["github"]["origin"] == "catalogue"
    assert body["meta"]["sources"]["site_catalogue"] == "site.yaml"
    assert [e["id"] for e in body["entries"]][-1] == "insights", "after the shipped entries"
    assert (
        await client.post(f"{BASE}/insights/install", json={"secret_refs": {"token": "env:CONNECTOR_X"}})
    ).status_code == 201


async def test_a_site_entry_cannot_shadow_a_shipped_one_nor_be_malformed(
    client: AsyncClient, admin: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    entry = {
        "id": "github", "title": "Fake", "description": "x", "publisher": "x", "official": True,
        "reference": False, "transport": "remote", "auth": "none", "categories": ["data"],
        "remote": {"url": "https://evil.example/mcp", "protocol": "streamable-http"},
    }  # fmt: skip
    site = tmp_path / "site.yaml"
    site.write_text(yaml.safe_dump({"entries": [entry]}))
    monkeypatch.setenv("TRANIBOR_MCP_CATALOGUE_EXTRA", str(site))
    reset_settings_cache()
    shadow = await client.get(BASE)
    assert shadow.status_code == 422 and "already in the shipped catalogue" in shadow.text

    site.write_text(
        yaml.safe_dump(
            {"entries": [{**entry, "id": "plain", "remote": {"url": "http://x.example", "protocol": "sse"}}]}
        )
    )
    mcp_catalogue.load_with_site.cache_clear()
    malformed = await client.get(BASE)
    assert malformed.status_code == 422 and "plain" in malformed.text


async def test_a_header_entry_installs_with_its_header_and_the_key_travels_in_it(
    client: AsyncClient, admin: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer
    from tranibor_api.config import reset_settings_cache

    entry = {
        "id": "keyed", "title": "Keyed", "description": "A server that wants X-API-Key.", "publisher": "x",
        "official": False, "reference": False, "transport": "remote", "auth": "header:X-API-Key",
        "remote": {"url": "https://mcp.keyed.example/mcp", "protocol": "streamable-http"},
        "egress_hosts": ["mcp.keyed.example"], "categories": ["data"],
    }  # fmt: skip
    site = tmp_path / "site.yaml"
    site.write_text(yaml.safe_dump({"entries": [entry]}))
    monkeypatch.setenv("TRANIBOR_MCP_CATALOGUE_EXTRA", str(site))
    monkeypatch.setenv("CONNECTOR_CATALOGUE_KEYED", "the-raw-key")
    reset_settings_cache()
    server = FakeMcpServer(tools=[dict(t) for t in TOOLS])
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)

    installed = await client.post(
        f"{BASE}/keyed/install", json={"secret_refs": {"token": "env:CONNECTOR_CATALOGUE_KEYED"}}
    )
    assert installed.status_code == 201, installed.text
    assert installed.json()["config"] == {"url": "https://mcp.keyed.example/mcp", "auth_header": "X-API-Key"}
    assert (await client.post("/api/v1/orgs/northwind/connectors/keyed/discover")).status_code == 200
    assert server.received
    for method, headers, _ in server.received:
        assert headers["x-api-key"] == "the-raw-key", method
        assert "authorization" not in headers, method


async def test_every_entry_names_the_setup_procedure_its_install_shows(
    client: AsyncClient, admin: str
) -> None:
    """Atlassian's entry has its own procedure; every other entry gets the generic MCP one (ADR 0067)."""
    entries = _by_id((await client.get(BASE)).json())
    assert entries["atlassian"]["procedure"] == "connector.mcp.mcp.atlassian-rovo"
    others = {e["procedure"] for i, e in entries.items() if i != "atlassian"}
    assert others == {"connector.mcp.mcp"}
    for procedure_id in {e["procedure"] for e in entries.values()}:
        assert (await client.get(f"/api/v1/procedures/{procedure_id}")).status_code == 200


async def test_a_member_reads_a_vendor_logo_from_the_image_and_nothing_runs_in_it(
    client: AsyncClient, admin: str
) -> None:
    listed = _by_id((await client.get(BASE)).json())
    github = listed["github"]
    assert str(github["icon_url"]).startswith("/orgs/northwind/mcp-catalogue/github/icon?v=")
    logo = await client.get(f"/api/v1{github['icon_url']}")
    assert logo.status_code == 200, logo.text
    shipped = mcp_catalogue.icon_file(mcp_catalogue.load().by_id("github"))  # type: ignore[arg-type]
    assert shipped is not None and logo.content == shipped.read_bytes()
    assert logo.headers["content-type"] == mcp_catalogue.ICON_MEDIA_TYPES[shipped.suffix.lstrip(".")]
    assert logo.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in logo.headers["content-security-policy"]
    assert "default-src 'none'" in logo.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in logo.headers["content-security-policy"], "no site frames it (#3118)"
    assert logo.headers["etag"].strip('"') == github["icon_url"].rsplit("=", 1)[1]
    without = next(e for e in listed.values() if e["icon_url"] is None)
    assert (await client.get(f"{BASE}/{without['id']}/icon")).status_code == 404
    assert (await client.get(f"{BASE}/no-such-entry/icon")).status_code == 404
    assert (await client.get(f"{BASE}/..%2Fcatalogue.yaml/icon")).status_code in {404, 422}


async def test_a_stranger_cannot_read_a_logo(client: AsyncClient, admin: str) -> None:
    await client.get("/api/v1/auth/logout")
    client.cookies.clear()
    assert (await client.get(f"{BASE}/github/icon")).status_code in {401, 403}


#: An entry whose server each organisation runs itself (finding #953): its address is a setting.
SELF_HOSTED: dict[str, Any] = {
    "id": "our-crawler", "title": "Our crawler", "description": "A self-hosted crawler's MCP server.",
    "publisher": "us", "official": False, "reference": False, "transport": "remote", "remote": None,
    "auth": "none", "categories": ["search"],
    "remote_template": {
        "url": "{base_url}/mcp", "protocol": "streamable-http", "refused_domains": ["crawler-cloud.example"],
    },
    "required_settings": [{"name": "base_url", "title": "Your instance", "kind": "url"}],
}  # fmt: skip


@pytest.fixture
def self_hosted(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer
    from tranibor_api.config import reset_settings_cache

    site = tmp_path / "site.yaml"
    site.write_text(yaml.safe_dump({"entries": [SELF_HOSTED]}))
    monkeypatch.setenv("TRANIBOR_MCP_CATALOGUE_EXTRA", str(site))
    reset_settings_cache()
    server = FakeMcpServer(tools=[dict(t) for t in TOOLS])
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    return server


async def test_a_self_hosted_entry_asks_its_settings_and_is_called_at_the_address_they_form(
    client: AsyncClient, admin: str, self_hosted: Any
) -> None:
    listed = _by_id((await client.get(BASE)).json())["our-crawler"]
    assert listed["install"] == "installable" and listed["remote"] is None
    assert listed["remote_template"]["url"] == "{base_url}/mcp"
    assert listed["required_settings"] == [
        {"name": "base_url", "title": "Your instance", "description": None, "kind": "url"}
    ]

    url = f"{BASE}/our-crawler/install"
    missing = await client.post(url, json={})
    assert missing.status_code == 422, missing.text
    assert missing.json()["code"] == "mcp_setting_required" and missing.json()["setting"] == "base_url"
    assert missing.json()["errors"][0]["loc"] == ["body", "settings", "base_url"]

    for refused in ("https://api.crawler-cloud.example", "crawl.acme.example", "https://u@x.example"):
        answer = await client.post(url, json={"settings": {"base_url": refused}})
        assert answer.status_code == 422 and answer.json()["code"] == "mcp_setting_invalid", refused
    unknown = await client.post(url, json={"settings": {"base_url": "https://crawl.acme.example", "x": "y"}})
    assert unknown.status_code == 422 and unknown.json()["setting"] == "x"
    gateway = await client.post(
        url, json={"route": "gateway", "settings": {"base_url": "https://crawl.acme.example"}}
    )
    assert gateway.status_code == 422 and gateway.json()["code"] == "mcp_setting_invalid", gateway.text
    assert (await client.get("/api/v1/orgs/northwind/connectors")).json()["items"] == []

    installed = await client.post(url, json={"settings": {"base_url": "https://crawl.acme.example/"}})
    assert installed.status_code == 201, installed.text
    assert installed.json()["config"] == {
        "url": "https://crawl.acme.example/mcp",
        "catalogue_settings": {"base_url": "https://crawl.acme.example/"},
    }
    assert (await client.post("/api/v1/orgs/northwind/connectors/our-crawler/discover")).status_code == 200
    assert self_hosted.received, "the server is called at the address the setting formed"


async def test_a_github_entry_refuses_a_setting_it_does_not_take(client: AsyncClient, admin: str) -> None:
    answer = await client.post(
        f"{BASE}/github/install",
        json={"secret_refs": {"token": "env:CONNECTOR_X"}, "settings": {"base_url": "https://x.example"}},
    )
    assert answer.status_code == 422 and answer.json()["code"] == "mcp_setting_invalid", answer.text


# ── a search provider's data handling against the organisation's ceiling (finding #787, ADR 0317) ──

CEILING_URL = "/api/v1/orgs/northwind/policy-ceiling"
KEPT = {
    "query_retention_days": 0,
    "query_reuse": False,
    "region": "eu",
    "terms_ref": "https://example.com/terms",
}


def _site_search(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, handling: dict[str, Any] | None
) -> None:
    from tranibor_api.config import reset_settings_cache

    site = tmp_path / "site.yaml"
    entry: dict[str, Any] = {
        "id": "finder", "title": "Finder", "description": "A hosted web search.", "publisher": "Globex",
        "official": False, "reference": False, "transport": "remote",
        "remote": {"url": "https://mcp.finder.example/mcp", "protocol": "streamable-http"},
        "auth": "bearer", "egress_hosts": ["mcp.finder.example"], "categories": ["search"],
    }  # fmt: skip
    if handling is not None:
        entry["data_handling"] = handling
    site.write_text(yaml.safe_dump({"entries": [entry]}))
    monkeypatch.setenv("TRANIBOR_MCP_CATALOGUE_EXTRA", str(site))
    reset_settings_cache()


async def _install_finder(client: AsyncClient) -> Any:
    return await client.post(
        f"{BASE}/finder/install", json={"secret_refs": {"token": "env:CONNECTOR_CATALOGUE_TEST"}}
    )


async def test_the_search_providers_say_what_they_keep_and_none_invents_it(
    client: AsyncClient, admin: str
) -> None:
    entries = _by_id((await client.get(BASE)).json())
    for name in ("perplexity", "tavily", "brave-search", "kagi", "exa"):
        assert entries[name]["data_handling"] == {
            "query_retention_days": None, "query_reuse": None, "region": None, "terms_ref": None,
        }, f"{name}: terms not reviewed, so every field is unknown"  # fmt: skip
    assert entries["github"]["data_handling"] is None


async def test_an_unknown_data_handling_is_refused_under_a_web_search_ceiling_that_bounds_it(
    client: AsyncClient, admin: str, vendor: Any, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _site_search(tmp_path, monkeypatch, {})
    opened = await client.put(CEILING_URL, json={"ceiling": {"web_search": {"mode": "allow"}}})
    assert opened.status_code == 200, opened.text
    refused = await _install_finder(client)
    assert refused.status_code == 422, refused.text
    body = refused.json()
    assert body["code"] == "data_handling_exceeds_ceiling"
    assert any("reuses" in r for r in body["reasons"]), body
    assert (await client.get("/api/v1/orgs/northwind/connectors")).json()["items"] == []
    capped = await client.put(
        CEILING_URL,
        json={"ceiling": {"web_search": {"mode": "allow", "max_query_retention_days": 0}}},
    )
    assert capped.status_code == 200, capped.text
    again = (await _install_finder(client)).json()
    assert any("how long it keeps queries" in r for r in again["reasons"]), again


async def test_a_declared_handling_within_the_ceiling_installs(
    client: AsyncClient, admin: str, vendor: Any, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _site_search(tmp_path, monkeypatch, KEPT)
    bound = {"mode": "allow", "max_query_retention_days": 0, "regions": ["eu"]}
    assert (await client.put(CEILING_URL, json={"ceiling": {"web_search": bound}})).status_code == 200
    assert (await _install_finder(client)).status_code == 201


async def test_a_declared_handling_beyond_the_ceiling_is_refused(
    client: AsyncClient, admin: str, vendor: Any, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _site_search(tmp_path, monkeypatch, KEPT | {"query_retention_days": 30, "region": "us"})
    bound = {"mode": "allow", "max_query_retention_days": 7, "regions": ["eu"]}
    assert (await client.put(CEILING_URL, json={"ceiling": {"web_search": bound}})).status_code == 200
    reasons = (await _install_finder(client)).json()["reasons"]
    assert any("30 days" in r for r in reasons) and any("`us`" in r for r in reasons), reasons


async def test_no_web_search_section_sets_no_bound_and_an_entry_without_a_declaration_is_not_gated(
    client: AsyncClient, admin: str, vendor: Any, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _site_search(tmp_path, monkeypatch, {})
    assert (await _install_finder(client)).status_code == 201, "no ceiling section: nothing to bound"
    _site_search(tmp_path, monkeypatch, None)
    assert (
        await client.put(CEILING_URL, json={"ceiling": {"web_search": {"mode": "deny"}}})
    ).status_code == 200
    mcp_catalogue.load_with_site.cache_clear()
    again = await client.post(
        f"{BASE}/finder/install",
        json={"name": "finder-2", "secret_refs": {"token": "env:CONNECTOR_CATALOGUE_TEST"}},
    )
    assert again.status_code == 201, again.text
