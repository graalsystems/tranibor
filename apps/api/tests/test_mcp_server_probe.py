# SPDX-License-Identifier: Apache-2.0
"""A remote MCP server is probed before it is declared, and a person's sign-in to it is discovered and
registered (ADR 0261): `POST /orgs/{org}/mcp-servers/probe` and `POST /orgs/{org}/mcp-servers/oauth-client`.

The server is the fake MCP server, refusing with a 401 whose challenge names its protected-resource
metadata; the authorization server is the fake OAuth provider, serving its metadata and a registration
endpoint. Both are reached through the egress guard of the organisation.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.mcp import FakeMcpServer
from tranibor_adapters.fakes.oauth_provider import AUTHORIZE, BASE, REGISTER, REVOKE, TOKEN, FakeOAuthProvider
from tranibor_api.services import mcp_probe
from tranibor_api.services.connected_accounts import CALLBACK_PATH
from tranibor_core import mcp_catalogue

from .egress_support import ORG, as_person, rules_in_db

PROBE = f"{ORG}/mcp-servers/probe"
CLIENT = f"{ORG}/mcp-servers/oauth-client"
#: The catalogue's Notion entry: an `oauth` remote, the server the journey installs.
URL = "https://mcp.notion.com/mcp"
PRM_PATH = "/.well-known/oauth-protected-resource/mcp"
TOOLS: list[dict[str, Any]] = [
    {"name": "search", "title": "Search pages", "description": "search", "inputSchema": {"type": "object"},
     "annotations": {"readOnlyHint": True}},
    {"name": "create_page", "description": "write", "inputSchema": {"type": "object"}},
]  # fmt: skip
ICON = "data:image/png;base64,iVBORw0KGgo="


@pytest.fixture(autouse=True)
def _isolated() -> Iterator[None]:
    from tranibor_api.secret_store import FakeSecretStore, set_secret_store

    mcp_catalogue.load_with_site.cache_clear()
    set_secret_store(FakeSecretStore())
    yield
    set_secret_store(None)
    mcp_probe.set_probe_transport(None)
    mcp_catalogue.load_with_site.cache_clear()


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> FakeOAuthProvider:
    import tranibor_adapters

    fake = FakeOAuthProvider()
    monkeypatch.setattr(tranibor_adapters, "FAKE_OAUTH", fake)
    return fake


def _server(monkeypatch: pytest.MonkeyPatch, **options: Any) -> FakeMcpServer:
    import tranibor_adapters

    fake = FakeMcpServer(tools=[dict(t) for t in TOOLS], **options)
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", fake)
    return fake


def _protected(
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeOAuthProvider,
    *,
    challenge: str | None = None,
    path: str = PRM_PATH,
    scope: str = "read",
) -> FakeMcpServer:
    """A server that refuses without a person's token and names its authorization server."""
    resource = {"resource": URL, "authorization_servers": [provider.issuer], "scopes_supported": ["read"]}
    if challenge is None:
        challenge = f'Bearer resource_metadata="https://mcp.notion.com{path}", scope="{scope}"'
    return _server(
        monkeypatch,
        accepts=lambda token: token in provider.access_tokens,
        challenge=challenge,
        protected_resources={path: resource},
    )


# ───────────────────────── what the server is ─────────────────────────


async def test_a_server_that_needs_no_credential_shows_its_name_icons_and_tools(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = {
        "name": "Vendor Docs",
        "title": "Vendor documentation",
        "version": "2.1",
        "websiteUrl": "https://vendor.test",
        "icons": [
            {"src": "https://vendor.test/icon.svg", "mimeType": "image/svg+xml", "sizes": ["any"]},
            {"src": ICON, "mimeType": "image/png"},
            {"src": "javascript:alert(1)"},
            {"src": "http://vendor.test/plain.png"},
        ],
    }
    _server(monkeypatch, server_info=info)
    probed = await client.post(PROBE, json={"url": "https://docs.vendor.test/mcp"})
    assert probed.status_code == 200, probed.text
    body = probed.json()
    assert body["auth"] == "none" and body["oauth"] is None
    assert body["host"] == "docs.vendor.test" and body["suggested_name"] == "vendor-docs"
    assert body["server"]["title"] == "Vendor documentation" and body["server"]["version"] == "2.1"
    assert [i["src"] for i in body["server"]["icons"]] == ["https://vendor.test/icon.svg", ICON], (
        "only https addresses and small data images reach the console"
    )
    assert body["tool_count"] == 2
    assert body["tools"][0] == {"name": "search", "title": "Search pages", "description": "search",
                                "read_only": True}  # fmt: skip
    assert body["tools"][1]["read_only"] is False, "a tool that does not declare itself read-only writes"
    assert (await client.get(f"{ORG}/connectors")).json()["items"] == [], "a probe declares nothing"


async def test_a_401_without_metadata_takes_a_key(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _server(monkeypatch, token="vendor-key")
    body = (await client.post(PROBE, json={"url": "https://keyed.vendor.test/mcp"})).json()
    assert body["auth"] == "bearer" and body["oauth"] is None and body["tools"] is None


async def test_a_401_leads_to_the_authorization_server_and_its_registration_endpoint(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, provider: FakeOAuthProvider
) -> None:
    _protected(monkeypatch, provider)
    body = (await client.post(PROBE, json={"url": URL})).json()
    assert body["auth"] == "oauth" and body["tools"] is None
    oauth = body["oauth"]
    assert oauth["authorization_server"] == BASE
    assert oauth["authorization_endpoint"] == AUTHORIZE and oauth["token_endpoint"] == TOKEN
    assert oauth["revocation_endpoint"] == REVOKE and oauth["registration_endpoint"] == REGISTER
    assert oauth["resource"] == URL and oauth["resource_metadata_url"] == f"https://mcp.notion.com{PRM_PATH}"
    assert oauth["pkce"] is True and oauth["dynamic_registration"] is True and oauth["problem"] is None
    assert oauth["scopes"] == ["read", "offline_access"], "the challenge's scope, and a refresh token"
    assert oauth["redirect_uri"].endswith(CALLBACK_PATH)
    assert body["per_person_sign_in"] is True


@pytest.mark.parametrize(
    ("challenge", "path", "metadata_at", "issuer_path"),
    [
        pytest.param("", PRM_PATH, "oauth", "", id="no-challenge-path-aware-metadata"),
        pytest.param(
            "", "/.well-known/oauth-protected-resource", "oauth", "", id="no-challenge-root-metadata"
        ),
        pytest.param('Bearer error="invalid_token"', PRM_PATH, "openid", "", id="openid-discovery"),
        pytest.param("", PRM_PATH, "oauth", "/tenant", id="issuer-with-a-path"),
        pytest.param("", PRM_PATH, "openid", "/tenant", id="openid-issuer-with-a-path"),
    ],
)
async def test_every_discovery_fallback_finds_the_authorization_server(
    client: AsyncClient,
    admin: str,
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeOAuthProvider,
    challenge: str,
    path: str,
    metadata_at: str,
    issuer_path: str,
) -> None:
    provider.metadata_at = metadata_at
    provider.issuer_path = issuer_path
    _protected(monkeypatch, provider, challenge=challenge, path=path)
    body = (await client.post(PROBE, json={"url": URL})).json()
    assert body["auth"] == "oauth", body
    assert body["oauth"]["authorization_server"] == f"{BASE}{issuer_path}"
    assert body["oauth"]["scopes"] == ["read", "offline_access"], "the resource's scopes without a challenge"


async def test_an_older_server_without_resource_metadata_is_its_own_authorization_server(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, provider: FakeOAuthProvider
) -> None:
    metadata = {**provider.metadata(), "issuer": "https://legacy.vendor.test"}
    _server(
        monkeypatch,
        token="never-given",
        protected_resources={"/.well-known/oauth-authorization-server": metadata},
    )
    body = (await client.post(PROBE, json={"url": "https://legacy.vendor.test/mcp"})).json()
    assert body["auth"] == "oauth" and body["oauth"]["authorization_server"] == "https://legacy.vendor.test"
    assert body["oauth"]["resource_metadata_url"] is None


async def test_metadata_that_names_another_issuer_is_not_trusted(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, provider: FakeOAuthProvider
) -> None:
    impostor = {**provider.metadata(), "issuer": "https://elsewhere.test"}
    _server(
        monkeypatch,
        token="never-given",
        protected_resources={
            PRM_PATH: {"resource": URL, "authorization_servers": ["https://as.notion.test"]},
            "/.well-known/oauth-authorization-server": impostor,
        },
    )
    body = (await client.post(PROBE, json={"url": URL})).json()
    assert body["oauth"] is None, "an authorization server is read only at its own issuer (RFC 8414 §3.3)"


# ───────────────────────── what refuses ─────────────────────────


async def test_an_authorization_server_without_pkce_is_not_signed_in_to(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, provider: FakeOAuthProvider
) -> None:
    provider.pkce_methods = ()
    _protected(monkeypatch, provider)
    probed = (await client.post(PROBE, json={"url": URL})).json()
    assert probed["oauth"]["pkce"] is False and "PKCE" in probed["oauth"]["problem"]
    refused = await client.post(CLIENT, json={"url": URL})
    assert refused.status_code == 422 and "PKCE" in refused.text, refused.text
    assert provider.registered == [], "nothing is registered at a server that does not take PKCE"


async def test_without_dynamic_registration_the_administrator_registers_by_hand(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, provider: FakeOAuthProvider
) -> None:
    provider.registration = False
    _protected(monkeypatch, provider)
    probed = (await client.post(PROBE, json={"url": URL})).json()
    assert (
        probed["oauth"]["dynamic_registration"] is False and probed["oauth"]["registration_endpoint"] is None
    )
    refused = await client.post(CLIENT, json={"url": URL})
    assert refused.status_code == 422, refused.text
    assert "redirect URI" in refused.text and CALLBACK_PATH in refused.text


async def test_a_server_without_sign_in_has_no_client_to_register(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _server(monkeypatch)
    refused = await client.post(CLIENT, json={"url": "https://open.vendor.test/mcp"})
    assert refused.status_code == 422 and "without a credential" in refused.text


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "https://user:pw@mcp.notion.com/mcp",
        "https://mcp.notion.com/mcp#x",
        "ftp://x/y",
    ],
)
async def test_an_address_that_is_not_a_plain_https_url_is_refused(
    client: AsyncClient, admin: str, url: str
) -> None:
    assert (await client.post(PROBE, json={"url": url})).status_code == 422
    assert (await client.post(CLIENT, json={"url": url})).status_code == 422


async def test_an_address_that_does_not_answer_as_mcp_is_a_bad_gateway(
    client: AsyncClient, admin: str
) -> None:
    mcp_probe.set_probe_transport(httpx.MockTransport(lambda request: httpx.Response(500, text="oops")))
    failed = await client.post(PROBE, json={"url": "https://broken.vendor.test/mcp"})
    assert failed.status_code == 502 and "did not answer as an MCP server" in failed.text


async def test_only_the_administrator_probes_or_registers(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, provider: FakeOAuthProvider
) -> None:
    _protected(monkeypatch, provider)
    async with as_person(client, "po@northwind.dev", "project_owner") as member:
        assert (await member.post(PROBE, json={"url": URL})).status_code == 403
        assert (await member.post(CLIENT, json={"url": URL})).status_code == 403
    assert provider.registered == []


# ───────────────────────── the organisation's egress allowlist ─────────────────────────


@pytest.fixture
def enforce(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_EGRESS_MODE", "enforce")
    reset_settings_cache()


async def test_every_host_the_discovery_reaches_is_asked_for_then_opened(
    client: AsyncClient,
    admin: str,
    enforce: None,
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeOAuthProvider,
) -> None:
    _protected(monkeypatch, provider)
    asked = await client.post(PROBE, json={"url": URL})
    assert asked.status_code == 409 and asked.json()["code"] == "egress_required", asked.text
    assert [v["host"] for v in asked.json()["verdicts"]] == ["mcp.notion.com"]
    assert await rules_in_db("allowed") == []

    done = await client.post(PROBE, json={"url": URL, "allow_egress": True})
    assert done.status_code == 200, done.text
    assert done.json()["oauth"]["authorization_server"] == BASE
    opened = await rules_in_db("allowed")
    assert {r.host for r in opened} == {"mcp.notion.com", "fake-oauth.test"}, "the server, then its sign-in"
    assert {r.origin for r in opened} == {f"mcp-server:{URL}"}


async def test_an_authorization_server_the_organisation_has_not_opened_is_named(
    client: AsyncClient,
    admin: str,
    enforce: None,
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeOAuthProvider,
) -> None:
    _protected(monkeypatch, provider)
    opened = await client.post(
        f"{ORG}/egress/rules",
        json={"host": "mcp.notion.com", "ports": [443], "reason": "the vendor's server"},
    )
    assert opened.status_code in {200, 201}, opened.text
    asked = await client.post(CLIENT, json={"url": URL})
    assert asked.status_code == 409 and asked.json()["code"] == "egress_required", asked.text
    assert [v["host"] for v in asked.json()["verdicts"]] == ["fake-oauth.test"]
    assert provider.registered == [], "nothing leaves for a host the organisation has not opened"


# ───────────────────────── the journey: discover, register, install, connect ─────────────────────────


async def test_an_oauth_entry_installs_in_one_journey_and_a_person_connects_their_account(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, provider: FakeOAuthProvider
) -> None:
    server = _protected(monkeypatch, provider)
    notion = next(
        e for e in (await client.get(f"{ORG}/mcp-catalogue")).json()["entries"] if e["id"] == "notion"
    )
    assert notion["can"]["install"] is True and "direct" in notion["install_routes"]

    registered = await client.post(CLIENT, json={"url": URL})
    assert registered.status_code == 200, registered.text
    consent = registered.json()
    assert consent["client_id"] == provider.client_id and consent["resource"] == URL
    assert consent["client_secret"] is None, "a public client: PKCE is its proof"
    (asked,) = provider.registered
    assert asked["redirect_uris"] == [consent_redirect := asked["redirect_uris"][0]]
    assert consent_redirect.endswith(CALLBACK_PATH)
    assert asked["token_endpoint_auth_method"] == "none" and asked["scope"] == "read offline_access"

    installed = await client.post(f"{ORG}/mcp-catalogue/notion/install", json={"user_consent": consent})
    assert installed.status_code == 201, installed.text
    config = installed.json()["config"]
    assert config["identity_modes"] == ["user_consent"] and config["user_consent"]["resource"] == URL
    early = await client.post(f"{ORG}/connectors/notion/discover")
    assert early.status_code == 422 and "/me/connected-accounts/notion/connect" in early.text, (
        "no account of the administrator's yet: the server answers a person only"
    )

    started = await client.post("/api/v1/me/connected-accounts/notion/connect", params={"org": "northwind"})
    assert started.status_code == 200, started.text
    authorization_url = started.json()["authorization_url"]
    query = {k: v[0] for k, v in parse_qs(urlparse(authorization_url).query).items()}
    assert query["resource"] == URL, "the person's token is asked for this server only (RFC 8707)"
    redirect = provider.authorize(authorization_url, "person-at-notion")
    parsed = urlparse(redirect)
    done = await client.get(f"{parsed.path}?{parsed.query}")
    assert done.status_code == 303, done.text
    (_, code_grant) = next(r for r in provider.requests if r[1].get("grant_type") == "authorization_code")
    assert code_grant["resource"] == URL
    accounts = (await client.get("/api/v1/me/connected-accounts")).json()["items"]
    assert [(a["connector"], a["status"]) for a in accounts] == [("notion", "connected")]

    discovered = await client.post(f"{ORG}/connectors/notion/discover")
    assert discovered.status_code == 200, discovered.text
    assert sorted(discovered.json()["added"]) == ["create_page", "search"], "discovered as the administrator"
    (_, headers, _) = next(r for r in server.received if r[0] == "tools/list")
    assert headers["authorization"].startswith("Bearer access-of-person-at-notion-")


# ───────────────────────── what is read, and what the deployment can carry ─────────────────────────


def test_a_bearer_challenge_is_read_with_quoted_and_bare_values() -> None:
    header = (
        'Bearer realm="mcp", resource_metadata="https://h.test/.well-known/x", '
        'scope="a b", error=invalid_token'
    )
    assert mcp_probe.parse_challenge(header) == {
        "realm": "mcp",
        "resource_metadata": "https://h.test/.well-known/x",
        "scope": "a b",
        "error": "invalid_token",
    }
    assert mcp_probe.parse_challenge('Basic realm="x"') == {}
    assert mcp_probe.parse_challenge(None) == {}


def test_the_well_known_addresses_follow_the_specification() -> None:
    assert mcp_probe.resource_metadata_candidates("https://h.test/v1/mcp", {}) == [
        "https://h.test/.well-known/oauth-protected-resource/v1/mcp",
        "https://h.test/.well-known/oauth-protected-resource",
    ]
    assert mcp_probe.authorization_metadata_candidates("https://as.test/tenant") == [
        "https://as.test/.well-known/oauth-authorization-server/tenant",
        "https://as.test/.well-known/openid-configuration/tenant",
        "https://as.test/tenant/.well-known/openid-configuration",
    ]


@pytest.mark.parametrize(
    ("api_url", "fakes", "carries"),
    [
        ("https://api.corp.test", False, True),
        ("http://localhost:8000", False, True),
        ("http://api.corp.test", False, False),
        ("http://api.corp.test", True, True),
    ],
)
def test_a_persons_sign_in_needs_an_address_a_provider_redirects_back_to(
    api_url: str, fakes: bool, carries: bool
) -> None:
    from tranibor_api.routers.mcp_catalogue import per_person_sign_in_refusal

    refusal = per_person_sign_in_refusal(SimpleNamespace(api_url=api_url, fakes=fakes))  # type: ignore[arg-type]
    assert (refusal is None) is carries
    if not carries:
        assert refusal is not None and "https" in refusal
