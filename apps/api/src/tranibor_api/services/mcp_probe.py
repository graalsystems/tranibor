# SPDX-License-Identifier: Apache-2.0
"""Probing a remote MCP server before it is declared, and discovering how a person signs in to it (ADR 0261).

`probe(url)` asks the server, unauthenticated, what it is (`initialize`: its `serverInfo`, SEP-973's title,
icons and website included) and lists its tools when it needs no credential. A server that refuses with a
401 says how it wants to be signed in to, as the MCP authorization specification has it:

1. its protected-resource metadata (RFC 9728): the `resource_metadata` of its `WWW-Authenticate` challenge,
   else the well-known address with the server's path, then at the root;
2. the authorization server that document names, whose metadata (RFC 8414) is read at its path-aware
   well-known address, then OpenID Connect discovery's two;
3. PKCE `S256` must be advertised: a server that does not is not signed in to (the specification tells a
   client to refuse);
4. a registration endpoint (RFC 7591) lets the platform register itself (`register`) with the connected
   accounts' callback as its only redirect; without one, an administrator registers a client by hand.

A server whose 401 leads to no metadata takes a key (`bearer`). A server that answered with neither (an
older one) is asked for the authorization server's metadata at its own origin, as the 2025-03-26 revision
did.

Every call goes through the egress guard of the organisation (ADR 0066): a host the organisation has not
opened raises `EgressNeeded`, which the route turns into a 409 `egress_required`, or opens with
`allow_egress` and asks again. Nothing here writes anything: a registration is the one side effect, at the
authorization server, and only `register` makes it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Final, Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
from tranibor_adapters.http.egress import guarded
from tranibor_adapters.mcp.client import McpClient, McpError
from tranibor_adapters.plugin_servers import PluginServerClient
from tranibor_core.egress import EgressRefusedError

from ..config import Settings
from .connected_accounts import acceptable_endpoint, redirect_uri
from .oauth_registration import RegisteredClient, register_client

Auth = Literal["none", "bearer", "oauth"]

#: The tools a probe returns for a preview: a server that lists more says how many, not every one.
MAX_TOOLS: Final = 200
#: An icon handed to the console: an `https` address or a small `data:image/…` value, nothing else.
MAX_DATA_ICON: Final = 65_536
_DATA_ICON = re.compile(r"^data:image/(png|jpeg|webp|gif|svg\+xml);base64,[A-Za-z0-9+/=]+$")
_PARAM = re.compile(r'([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s,]+))')

_TRANSPORT: list[httpx.AsyncBaseTransport] = []


def set_probe_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """For tests: the transport every call of a probe goes through (the server, its metadata, the
    authorization server)."""
    _TRANSPORT.clear()
    if transport is not None:
        _TRANSPORT.append(transport)


class _FakesRouter(httpx.AsyncBaseTransport):
    """Under TRANIBOR_FAKES=1: the fake OAuth provider at its host, the fake MCP server everywhere else."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        import tranibor_adapters
        from tranibor_adapters.fakes.oauth_provider import BASE, current_fake_oauth_provider

        if request.url.host == urlsplit(BASE).hostname:
            inner = current_fake_oauth_provider().transport()
        else:
            inner = tranibor_adapters.fake_mcp_server().transport()
        return await inner.handle_async_request(request)


def _transport(settings: Settings) -> httpx.AsyncBaseTransport | None:
    if _TRANSPORT:
        return _TRANSPORT[0]
    if settings.fakes:
        return _FakesRouter()
    return None


class ProbeFailure(Exception):  # noqa: N818 - what the server did, said in a sentence
    """The address is not an MCP server this platform can reach or read."""


class EgressNeeded(Exception):  # noqa: N818 - the host to open before asking again
    def __init__(self, refusal: EgressRefusedError) -> None:
        super().__init__(str(refusal))
        self.refusal = refusal


@dataclass(frozen=True, slots=True)
class Icon:
    src: str
    mime_type: str | None = None
    sizes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ServerInfo:
    name: str
    title: str | None = None
    version: str | None = None
    description: str | None = None
    website_url: str | None = None
    icons: tuple[Icon, ...] = ()


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    title: str | None
    description: str
    read_only: bool


@dataclass(frozen=True, slots=True)
class OAuthDiscovery:
    """How a person signs in to the server: the authorization server and what it offers."""

    resource: str
    authorization_server: str
    authorization_endpoint: str
    token_endpoint: str
    redirect_uri: str
    resource_metadata_url: str | None = None
    registration_endpoint: str | None = None
    revocation_endpoint: str | None = None
    scopes: tuple[str, ...] = ()
    pkce: bool = False
    #: why the platform cannot sign a person in, when it cannot; `None` when it can
    problem: str | None = None

    @property
    def dynamic_registration(self) -> bool:
        return self.registration_endpoint is not None


@dataclass(frozen=True, slots=True)
class Probe:
    url: str
    auth: Auth
    server: ServerInfo | None = None
    protocol_version: str | None = None
    instructions: str | None = None
    tools: tuple[Tool, ...] | None = None
    tool_count: int | None = None
    oauth: OAuthDiscovery | None = None
    notes: list[str] = field(default_factory=list)


# ───────────────────────────────────── reading ─────────────────────────────────────


def parse_challenge(header: str | None) -> dict[str, str]:
    """The parameters of a `Bearer` challenge (RFC 6750 §3), lower-cased names; `{}` for another scheme."""
    if not header:
        return {}
    scheme, _, rest = header.strip().partition(" ")
    if scheme.lower() != "bearer":
        return {}
    return {
        m.group(1).lower(): (m.group(2) if m.group(2) is not None else m.group(3))
        for m in _PARAM.finditer(rest)
    }


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "", "", ""))


def _path(url: str) -> str:
    return urlsplit(url).path.rstrip("/")


def resource_metadata_candidates(url: str, challenge: dict[str, str]) -> list[str]:
    """Where the protected-resource metadata is looked for, in the specification's order."""
    named = challenge.get("resource_metadata")
    if named:
        return [named]
    origin, path = _origin(url), _path(url)
    candidates = [f"{origin}/.well-known/oauth-protected-resource{path}"] if path else []
    return [*candidates, f"{origin}/.well-known/oauth-protected-resource"]


def authorization_metadata_candidates(issuer: str) -> list[str]:
    """Where an authorization server's metadata is looked for (RFC 8414 §3.1, then OpenID Connect)."""
    origin, path = _origin(issuer), _path(issuer)
    if not path:
        return [
            f"{origin}/.well-known/oauth-authorization-server",
            f"{origin}/.well-known/openid-configuration",
        ]
    return [
        f"{origin}/.well-known/oauth-authorization-server{path}",
        f"{origin}/.well-known/openid-configuration{path}",
        f"{origin}{path}/.well-known/openid-configuration",
    ]


def _icons(raw: Any) -> tuple[Icon, ...]:
    if not isinstance(raw, list):
        return ()
    kept: list[Icon] = []
    for item in raw:
        src = item.get("src") if isinstance(item, dict) else None
        if not isinstance(src, str):
            continue
        is_https = src.startswith("https://") and bool(urlsplit(src).hostname)
        is_data = len(src) <= MAX_DATA_ICON and _DATA_ICON.match(src) is not None
        if not (is_https or is_data):
            continue
        sizes = item.get("sizes")
        mime = item.get("mimeType")
        kept.append(
            Icon(
                src=src,
                mime_type=mime if isinstance(mime, str) else None,
                sizes=tuple(str(s) for s in sizes) if isinstance(sizes, list) else (),
            )
        )
    return tuple(kept[:8])


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def server_info_of(initialized: dict[str, Any]) -> ServerInfo | None:
    raw = initialized.get("serverInfo")
    if not isinstance(raw, dict) or not _text(raw.get("name")):
        return None
    website = _text(raw.get("websiteUrl"))
    return ServerInfo(
        name=str(raw["name"]).strip(),
        title=_text(raw.get("title")),
        version=_text(raw.get("version")),
        description=_text(raw.get("description")),
        website_url=website if website and website.startswith("https://") else None,
        icons=_icons(raw.get("icons")),
    )


# ───────────────────────────────────── probing ─────────────────────────────────────


async def _get_json(client: httpx.AsyncClient, url: str) -> dict[str, Any] | None:
    """A metadata document, or `None` when there is none at that address."""
    try:
        response = await client.get(url, headers={"Accept": "application/json"})
    except EgressRefusedError as refusal:
        raise EgressNeeded(refusal) from None
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        document = response.json()
    except ValueError:
        return None
    return document if isinstance(document, dict) else None


def _same_issuer(declared: Any, expected: str) -> bool:
    return isinstance(declared, str) and declared.rstrip("/") == expected.rstrip("/")


async def _authorization_server(client: httpx.AsyncClient, issuer: str) -> tuple[dict[str, Any], str] | None:
    for candidate in authorization_metadata_candidates(issuer):
        document = await _get_json(client, candidate)
        if document is not None and _same_issuer(document.get("issuer"), issuer):
            return document, candidate
    return None


def _endpoint(document: dict[str, Any], name: str, settings: Settings) -> str | None:
    value = document.get(name)
    return value if isinstance(value, str) and acceptable_endpoint(value, settings) else None


def _scopes(challenge: dict[str, str], resource: dict[str, Any], server: dict[str, Any]) -> tuple[str, ...]:
    """The scopes to ask for: the challenge's, else the resource's; `offline_access` added when the
    authorization server offers it, since a connected account lives on its refresh token."""
    asked = challenge.get("scope", "").split()
    if not asked:
        listed = resource.get("scopes_supported")
        asked = [str(s) for s in listed] if isinstance(listed, list) else []
    offered = server.get("scopes_supported")
    if isinstance(offered, list) and "offline_access" in offered and "offline_access" not in asked:
        asked.append("offline_access")
    return tuple(asked)


async def discover_oauth(
    client: httpx.AsyncClient, url: str, challenge: dict[str, str], settings: Settings
) -> OAuthDiscovery | None:
    """The sign-in the server's 401 leads to, or `None` when it leads to no authorization server."""
    resource: dict[str, Any] = {}
    metadata_url: str | None = None
    for candidate in resource_metadata_candidates(url, challenge):
        document = await _get_json(client, candidate)
        if document is not None:
            resource, metadata_url = document, candidate
            break
    servers = resource.get("authorization_servers")
    if metadata_url is not None and isinstance(servers, list) and servers and isinstance(servers[0], str):
        issuer = servers[0]
    elif metadata_url is None:
        issuer = _origin(url)  # the 2025-03-26 revision: the server's origin is its authorization server
    else:
        return None
    found = await _authorization_server(client, issuer)
    if found is None:
        return None
    document, _ = found
    authorization = _endpoint(document, "authorization_endpoint", settings)
    token = _endpoint(document, "token_endpoint", settings)
    if authorization is None or token is None:
        return None
    methods = document.get("code_challenge_methods_supported")
    pkce = isinstance(methods, list) and "S256" in methods
    registration = _endpoint(document, "registration_endpoint", settings)
    declared_resource = resource.get("resource")
    problem = None
    if not pkce:
        problem = (
            f"the authorization server {issuer} does not advertise PKCE `S256`: the MCP authorization "
            "specification tells a client not to sign in there"
        )
    return OAuthDiscovery(
        resource=declared_resource if isinstance(declared_resource, str) and declared_resource else url,
        authorization_server=issuer,
        authorization_endpoint=authorization,
        token_endpoint=token,
        redirect_uri=redirect_uri(settings),
        resource_metadata_url=metadata_url,
        registration_endpoint=registration,
        revocation_endpoint=_endpoint(document, "revocation_endpoint", settings),
        scopes=_scopes(challenge, resource, document),
        pkce=pkce,
        problem=problem,
    )


async def probe(url: str, settings: Settings, *, timeout_s: float = 15) -> Probe:
    """What the server at `url` is, and how it wants to be signed in to."""
    transport = _transport(settings)
    mcp = McpClient(url, transport=transport, timeout_s=timeout_s, user_agent="Tranibor-probe")
    try:
        listed = await mcp.list_tools()
    except EgressRefusedError as refusal:
        raise EgressNeeded(refusal) from None
    except McpError as refused:
        if refused.code not in (401, 403):
            raise ProbeFailure(f"the server did not answer as an MCP server: {refused}") from refused
        return await _refused(url, mcp, refused, settings, transport, timeout_s)
    except httpx.HTTPError as exc:
        raise ProbeFailure(f"the server is unreachable ({type(exc).__name__})") from exc
    tools = tuple(Tool(t.name, t.title, t.description, t.read_only) for t in listed[:MAX_TOOLS])
    return Probe(
        url=url,
        auth="none",
        server=server_info_of(mcp.server),
        protocol_version=mcp.negotiated_version,
        instructions=_text(mcp.server.get("instructions")),
        tools=tools,
        tool_count=len(listed),
    )


@dataclass(frozen=True, slots=True)
class Listing:
    """What a server answered to `initialize` and `tools/list` sent with ONE given credential (S63-131).

    `refused`: an HTTP 401 or 403, or a JSON-RPC error. `status` is that HTTP status or JSON-RPC code, and
    `tools` how many it listed otherwise."""

    refused: bool
    status: int | None
    tools: int = 0


async def list_tools_with(
    url: str, settings: Settings, *, token: str = "", timeout_s: float = 10, plugin_server: bool = False
) -> Listing:
    """Lists the tools of the server at `url` sending `token` as its bearer (none when empty), and nothing
    else: no `tools/call`, no discovery of a sign-in. A server that cannot be asked (network, timeout, a 5xx,
    another HTTP error, an unreadable answer) is `ProbeFailure`: it says nothing of its rights.

    `plugin_server`: `url` is the Service of a plugin's server, which the platform wrote and runs. It is asked
    the way its operations are called (`PluginServerClient`): not an egress of the organisation (ADR 0066)."""
    if plugin_server:
        from .plugin_servers import transport

        mcp: McpClient = PluginServerClient(
            url, token=token, transport=transport(), timeout_s=timeout_s, user_agent="Tranibor-probe"
        )
    else:
        mcp = McpClient(
            url, token=token, transport=_transport(settings), timeout_s=timeout_s, user_agent="Tranibor-probe"
        )
    try:
        listed = await mcp.list_tools()
    except EgressRefusedError as refusal:
        raise EgressNeeded(refusal) from None
    except McpError as refused:
        code = refused.code
        if code in (401, 403) or (isinstance(code, int) and code < 0):
            return Listing(True, code)
        raise ProbeFailure(f"the server did not answer as an MCP server: {refused}") from refused
    except httpx.HTTPError as exc:
        raise ProbeFailure(f"the server is unreachable ({type(exc).__name__})") from exc
    return Listing(False, 200, len(listed))


async def _refused(
    url: str,
    mcp: McpClient,
    refused: McpError,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    timeout_s: float,
) -> Probe:
    challenge = parse_challenge(refused.challenge)
    async with httpx.AsyncClient(
        transport=guarded(transport), timeout=timeout_s, follow_redirects=False
    ) as http:
        oauth = await discover_oauth(http, url, challenge, settings)
    return Probe(
        url=url,
        auth="oauth" if oauth is not None else "bearer",
        # `initialize` may have been answered before a later request was refused.
        server=server_info_of(mcp.server),
        protocol_version=mcp.negotiated_version,
        instructions=_text(mcp.server.get("instructions")),
        oauth=oauth,
    )


async def register(
    discovery: OAuthDiscovery, settings: Settings, *, timeout_s: float = 20
) -> RegisteredClient:
    """Registers the platform at the server's authorization server (RFC 7591). The caller has checked
    `discovery.problem` and `discovery.registration_endpoint`."""
    assert discovery.registration_endpoint is not None
    try:
        return await register_client(
            discovery.registration_endpoint,
            redirect_uri=discovery.redirect_uri,
            scopes=discovery.scopes,
            transport=guarded(_transport(settings)),
            timeout_s=timeout_s,
        )
    except EgressRefusedError as refusal:
        raise EgressNeeded(refusal) from None
