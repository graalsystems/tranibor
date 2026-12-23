# SPDX-License-Identifier: Apache-2.0
"""An MCP client, written by hand like the server (ADR 0017): the platform reaches an MCP server
that the organisation declared (`initialize`, `tools/list`, `tools/call`, `resources/list`,
`resources/read`) over Streamable HTTP.

What is negotiated:
- `initialize` offers the newest of `CLIENT_VERSIONS` (2026-07-28) and carries no
  `MCP-Protocol-Version` header: a server that does not know the offer answers a version it
  speaks, where a header naming the offer would be refused (400) before the offer is read;
- the version the server answers must be one of `CLIENT_VERSIONS`, or the call stops on an
  `McpError` that names it; once agreed (`negotiated_version`), it goes in `MCP-Protocol-Version`
  on every later request, `notifications/initialized` included.

What is recovered, once and only once:
- a lost session: a 404 to a request that carried an `Mcp-Session-Id` (the session lived on
  another gateway replica, or expired) opens a new session and sends the request again; a second
  404 is an error, never a loop. A server that issues no session id (stateless, the normative
  transport of 2026-07-28) is served without one, and `initialize` never carries a former id;
- a stale credential: a 401, when a `headers_provider` is given, asks it for fresh headers
  (`refresh=True`) and sends the request again; a second 401 is an error.
Nothing else is retried: not a 5xx, not a timeout.

What goes with every request: the static `headers` (a gateway's routing header, say), the
connector's token, then the headers of `headers_provider`, awaited per request: that is where an
OAuth token cache or a per-call signed assertion plugs in. A token and a provider are exclusive.
Header values are never logged.

Also:
- an answer arrives as JSON or as an SSE stream (`text/event-stream`): the client reads the message
  that carries the request's id, and nothing else;
- `tools/list` follows `nextCursor` to the end: a server pages, and a tool on page 2 that the
  client did not see would never be seen again; so does `resources/list`, which a knowledge source
  of kind `mcp` reads with `resources/read` (ADR 0191);
- the token is THE CONNECTOR'S, resolved by the platform: a run's token never leaves.

What it does not do: tasks, elicitation, sampling and the other server-to-client requests, server
notifications, resuming an interrupted stream.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Final

import httpx
from tranibor_contracts import wire

from ..http.egress import guarded

#: Beyond this, a server that pages without end is an error, not a list.
MAX_PAGES = 50
#: The same for `resources/list`: a catalogue lists far more resources than a server has tools, and a
#: server may page them ten by ten. A cursor seen twice is a loop, and an error at once.
MAX_RESOURCE_PAGES = 1000

#: The versions this CLIENT speaks, newest first; `initialize` offers the first. It differs from
#: `tranibor_core.mcp.VERSIONS`, what Tranibor's own servers claim (the sidecar, the API's door):
#: they do not implement 2026-07-28, and answer an offer of it with a version listed here.
CLIENT_VERSIONS: Final = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

#: The MCP Apps extension (SEP-1865, 2026-01-26) and the one type of interface the console shows. Said in
#: `initialize`, whatever the connector's settings: a server then announces which tools have an interface, and
#: whether one is shown is decided by the platform (ADR 0353).
UI_EXTENSION: Final = "io.modelcontextprotocol/ui"
UI_MIME_TYPE: Final = "text/html;profile=mcp-app"
CLIENT_CAPABILITIES: Final[dict[str, Any]] = {"extensions": {UI_EXTENSION: {"mimeTypes": [UI_MIME_TYPE]}}}

#: Headers computed per request (an OAuth token from a cache, a per-call signed assertion). The
#: argument is `refresh`: True after a 401, when a cached credential must be renewed.
HeadersProvider = Callable[[bool], Awaitable[Mapping[str, str]]]


#: The only headers a caller may attach to one `tools/call` (`calling_with`): the W3C trace context and
#: a write's idempotency key. A name outside this list is refused, so that no secret and no identity
#: can ride on this door: the credentials are the client's own, resolved by the platform.
CALL_HEADERS: Final = frozenset({"traceparent", "tracestate", "idempotency-key"})

_call_headers: ContextVar[Mapping[str, str] | None] = ContextVar("tranibor_mcp_call_headers", default=None)


@contextmanager
def calling_with(headers: Mapping[str, str]) -> Iterator[None]:
    """Sends `headers` with the `tools/call` request(s) made inside this block, whatever client makes them.

    Scoped to the calling task and restored on exit, so a header never outlives the call it was
    for. Only `CALL_HEADERS` are accepted (ValueError otherwise). Neither `initialize` nor
    `tools/list` carries them: they belong to one call, not to a session. A client that is not
    a plain MCP client (an outpost's) ignores them."""
    refused = sorted(name for name in headers if name.lower() not in CALL_HEADERS)
    if refused:
        raise ValueError(f"headers not allowed on a tool call: {', '.join(refused)}")
    token = _call_headers.set({name.lower(): value for name, value in headers.items()})
    try:
        yield
    finally:
        _call_headers.reset(token)


class McpError(RuntimeError):
    """The server answered a JSON-RPC error, or nothing readable.

    On a 401 or 403, `challenge` is the server's `WWW-Authenticate` header, when it sent one: where an
    unauthenticated probe reads how the server wants to be signed in to (its protected-resource
    metadata, RFC 9728)."""

    def __init__(self, message: str, code: int | None = None, challenge: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.challenge = challenge


@dataclass(frozen=True)
class McpTool:
    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)
    #: `annotations.readOnlyHint`: a tool that declares itself read-only. Without a declaration,
    #: it is taken for a write, the prudent default (ADR 0034).
    read_only: bool = False
    #: `outputSchema`: what the tool promises its `structuredContent` looks like; the broker holds
    #: the server to it (#755). Not part of the schema digest: it does not change what the tool does.
    output_schema: dict[str, Any] | None = None
    #: `annotations.destructiveHint` and `annotations.openWorldHint`, true only when the server says so.
    #: Kept as a suggestion of the operation's effects (ADR 0253 §3), never a decision.
    destructive: bool = False
    open_world: bool = False
    #: `annotations.idempotentHint`: names no effect the platform reads, but is part of the definition
    #: an organisation opened (ADR 0254 §1).
    idempotent: bool = False
    #: `title` (or `annotations.title`): the name a person reads. Not part of the schema digest.
    title: str | None = None
    #: The tool's own `_meta` (the protocol's extension point) as the server sent it; `None` when absent or
    #: not an object. Not part of the definition: a namespaced hint is read from it, never digested.
    meta: dict[str, Any] | None = None


def _title_of(raw: dict[str, Any], annotations: dict[str, Any]) -> str | None:
    title = raw.get("title") or annotations.get("title")
    return str(title) if isinstance(title, str) and title.strip() else None


def schema_digest(schema: dict[str, Any]) -> str:
    """The canonical digest of an input schema: a drift, even of one character, changes it."""
    canonical = json.dumps(schema or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def definition_of(tool: Any) -> dict[str, Any]:
    """What a tool is, as an organisation opened it (ADR 0254 §1): its input schema, its description, its
    title and its four MCP hints. `outputSchema` stays out: it bounds what the agent reads (#755) and does
    not change what the tool does."""
    return {
        "inputSchema": dict(getattr(tool, "input_schema", None) or {}),
        "description": str(getattr(tool, "description", None) or ""),
        "title": getattr(tool, "title", None),
        "annotations": {
            "readOnlyHint": bool(getattr(tool, "read_only", False)),
            "destructiveHint": bool(getattr(tool, "destructive", False)),
            "idempotentHint": bool(getattr(tool, "idempotent", False)),
            "openWorldHint": bool(getattr(tool, "open_world", False)),
        },
    }


def definition_digest(definition: dict[str, Any]) -> str:
    """The canonical digest of a tool's whole definition (`definition_of`): a change of its description
    alone changes it, as a change of its schema does."""
    canonical = json.dumps(definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _read_sse(text: str, request_id: int) -> dict[str, Any] | None:
    """The JSON-RPC message that answers `request_id` in an SSE stream; the others are ignored."""
    data: list[str] = []
    for line in [*text.splitlines(), ""]:
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif line == "" and data:
            try:
                message = json.loads("\n".join(data))
            except ValueError:
                message = None
            data = []
            if isinstance(message, dict) and message.get("id") == request_id:
                return message
    return None


@dataclass(frozen=True)
class McpResource:
    """One resource a server lists (`resources/list`): its `uri` is its identity, `name` what it is
    called, `mime_type` and `size` what the server says of its content. `last_modified` is the
    `annotations.lastModified` the server MAY declare (2025-06-18 and later); None when it does not."""

    uri: str
    name: str
    title: str | None = None
    mime_type: str | None = None
    size: int | None = None
    last_modified: str | None = None


class McpClient:
    def __init__(  # noqa: PLR0913 - one keyword per transport option
        self,
        url: str,
        *,
        token: str = "",
        auth_scheme: str = "bearer",
        username: str = "",
        auth_header: str = "Authorization",
        timeout_s: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str = "",
        headers: Mapping[str, str] | None = None,
        headers_provider: HeadersProvider | None = None,
    ) -> None:
        if auth_scheme not in {"bearer", "basic"}:
            raise ValueError(f"unknown MCP auth scheme `{auth_scheme}`: `bearer` or `basic`")
        if auth_scheme == "basic" and not username:
            raise ValueError("the `basic` auth scheme needs a `username` (the account's email)")
        if token and headers_provider is not None:
            raise ValueError("give a token or a headers_provider, not both")
        self.url = url
        self._token = token
        # `bearer` (default): `Authorization: Bearer <token>`. `basic`: `Basic base64(username:token)`,
        # which Atlassian's Rovo MCP Server asks for when it is given an API token.
        self._auth_scheme = auth_scheme
        self._username = username
        #: The header the token travels in. `Authorization` (the default) carries `Bearer <token>`;
        #: any other name carries the raw token, which is what `X-API-Key`-style servers expect.
        self._auth_header = auth_header
        #: Sent on every request when given: who is calling, and how to reach them (ADR 0070).
        self._user_agent = user_agent
        #: Sent as they are with every request: a gateway's routing header, say.
        self._static_headers = dict(headers or {})
        #: Awaited for every request, merged last: an OAuth token cache, a per-call signed assertion.
        self._headers_provider = headers_provider
        self._timeout = timeout_s
        self._transport = transport
        self._session: str | None = None
        #: The version agreed at `initialize`; None until then.
        self._version: str | None = None
        self._next_id = 0
        self.server: dict[str, Any] = {}

    @property
    def negotiated_version(self) -> str | None:
        """The protocol version the server answered at `initialize`; None before it."""
        return self._version

    async def _request_headers(self, *, initialize: bool = False, refresh: bool = False) -> dict[str, str]:
        """The headers of one request. Their values (tokens, assertions) are never logged."""
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if not initialize and self._version:
            # Never on `initialize`: a server refuses a version it does not know before reading the offer.
            headers["MCP-Protocol-Version"] = self._version
        if self._user_agent:
            headers["User-Agent"] = self._user_agent
        headers.update(self._static_headers)
        if self._token and self._auth_scheme == "basic":
            pair = base64.b64encode(f"{self._username}:{self._token}".encode()).decode("ascii")
            headers["Authorization"] = f"Basic {pair}"
        elif self._token and self._auth_header.lower() == "authorization":
            headers["Authorization"] = f"Bearer {self._token}"
        elif self._token:
            headers[self._auth_header] = self._token
        if self._headers_provider is not None:
            headers.update(await self._headers_provider(refresh))
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        return headers

    async def _send(self, http: httpx.AsyncClient, method: str, params: dict[str, Any] | None = None) -> Any:
        self._next_id += 1
        request_id = self._next_id
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            body["params"] = params
        initialize = method == "initialize"
        with_session = self._session is not None
        response = await self._post(http, body, initialize=initialize)
        if response.status_code == 401 and self._headers_provider is not None:
            # A cached credential expired: the provider renews it, once.
            response = await self._post(http, body, initialize=initialize, refresh=True)
        if response.status_code == 404 and not initialize and with_session:
            # The session is lost (it lived on another gateway replica, or expired): `_open` drops
            # its id and opens a new one, once.
            await self._open(http)
            response = await self._post(http, body, initialize=False)
        return self._parse(response, method, request_id)

    async def _post(
        self, http: httpx.AsyncClient, body: dict[str, Any], *, initialize: bool, refresh: bool = False
    ) -> httpx.Response:
        headers = await self._request_headers(initialize=initialize, refresh=refresh)
        if body.get("method") == "tools/call":
            # Before the credentials in effect: nothing here may override `Authorization`.
            headers = {**(_call_headers.get() or {}), **headers}
        return await http.post(self.url, json=body, headers=headers)

    def _parse(self, response: httpx.Response, method: str, request_id: int) -> Any:
        if response.status_code in {401, 403}:
            raise McpError(
                f"{method}: refused by the server ({response.status_code})",
                response.status_code,
                challenge=response.headers.get("www-authenticate"),
            )
        if response.status_code >= 400:
            raise McpError(f"{method}: HTTP {response.status_code}", response.status_code)
        session = response.headers.get("mcp-session-id")
        if session:
            self._session = session
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            message = _read_sse(response.text, request_id)
        else:
            try:
                message = response.json()
            except ValueError:
                message = None
        if not isinstance(message, dict):
            raise McpError(f"{method}: unreadable answer")
        if "error" in message:
            error = message["error"] or {}
            raise McpError(f"{method}: {error.get('message', 'error')}", error.get("code"))
        return message.get("result")

    async def _open(self, http: httpx.AsyncClient) -> None:
        # A new session: `initialize` never carries the id of a former one (a client called twice).
        self._session = None
        result = await self._send(
            http,
            "initialize",
            {
                "protocolVersion": CLIENT_VERSIONS[0],
                "capabilities": CLIENT_CAPABILITIES,
                "clientInfo": {"name": wire.MCP_CLIENT_NAME, "version": "1"},
            },
        )
        self.server = dict(result or {})
        version = self.server.get("protocolVersion")
        if not isinstance(version, str) or version not in CLIENT_VERSIONS:
            raise McpError(
                f"initialize: the server answered protocol version {version!r}, "
                f"which this client does not speak ({', '.join(CLIENT_VERSIONS)})"
            )
        self._version = version
        await http.post(
            self.url,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            headers=await self._request_headers(),
        )

    def _http(self, timeout_s: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout_s or self._timeout, transport=guarded(self._transport))

    def call_timeout(self, name: str) -> float:
        """The seconds one call of the tool `name` may take: the client's own, whatever the tool. A plugin
        server's client reads its operation's declaration instead (#2501)."""
        del name
        return self._timeout

    async def list_tools(self) -> list[McpTool]:
        async with self._http() as http:
            await self._open(http)
            tools: list[McpTool] = []
            cursor: str | None = None
            for _ in range(MAX_PAGES):
                result = await self._send(http, "tools/list", {"cursor": cursor} if cursor else {})
                for raw in (result or {}).get("tools", []):
                    annotations = raw.get("annotations") or {}
                    output = raw.get("outputSchema")
                    tools.append(
                        McpTool(
                            name=str(raw["name"]),
                            description=str(raw.get("description") or ""),
                            input_schema=dict(raw.get("inputSchema") or {}),
                            read_only=annotations.get("readOnlyHint") is True,
                            output_schema=dict(output) if isinstance(output, dict) else None,
                            destructive=annotations.get("destructiveHint") is True,
                            open_world=annotations.get("openWorldHint") is True,
                            idempotent=annotations.get("idempotentHint") is True,
                            title=_title_of(raw, annotations),
                            meta=dict(raw["_meta"]) if isinstance(raw.get("_meta"), dict) else None,
                        )
                    )
                cursor = (result or {}).get("nextCursor")
                if not cursor:
                    return tools
            raise McpError(f"tools/list: more than {MAX_PAGES} pages: the server pages without end")

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with self._http(self.call_timeout(name)) as http:
            await self._open(http)
            result = await self._send(http, "tools/call", {"name": name, "arguments": arguments})
            return dict(result or {})

    async def list_resources(self) -> list[McpResource]:
        """Every resource the server lists, following `nextCursor` (ADR 0191). A server that pages
        without end is an error, never a partial list: a listing taken for complete decides deletions."""
        async with self._http() as http:
            await self._open(http)
            resources: list[McpResource] = []
            cursor: str | None = None
            seen: set[str] = set()
            for _ in range(MAX_RESOURCE_PAGES):
                result = await self._send(http, "resources/list", {"cursor": cursor} if cursor else {})
                for raw in (result or {}).get("resources", []):
                    if not isinstance(raw, dict) or not isinstance(raw.get("uri"), str):
                        continue
                    annotations = raw.get("annotations") or {}
                    modified = annotations.get("lastModified") if isinstance(annotations, dict) else None
                    size = raw.get("size")
                    resources.append(
                        McpResource(
                            uri=raw["uri"],
                            name=str(raw.get("name") or ""),
                            title=str(raw["title"]) if isinstance(raw.get("title"), str) else None,
                            mime_type=str(raw["mimeType"]) if isinstance(raw.get("mimeType"), str) else None,
                            size=size if isinstance(size, int) and not isinstance(size, bool) else None,
                            last_modified=modified if isinstance(modified, str) and modified else None,
                        )
                    )
                cursor = (result or {}).get("nextCursor")
                if not cursor:
                    return resources
                if not isinstance(cursor, str) or cursor in seen:
                    raise McpError("resources/list: the server answered a cursor it had already given")
                seen.add(cursor)
            raise McpError(
                f"resources/list: more than {MAX_RESOURCE_PAGES} pages: the server pages without end"
            )

    async def read_resource(self, uri: str) -> list[dict[str, Any]]:
        """The contents `resources/read` answers for `uri`: each a `text` or a base64 `blob`."""
        async with self._http() as http:
            await self._open(http)
            result = await self._send(http, "resources/read", {"uri": uri})
            contents = (result or {}).get("contents")
            return [dict(c) for c in contents if isinstance(c, dict)] if isinstance(contents, list) else []

    async def test(self) -> dict[str, Any]:
        tools = await self.list_tools()
        return {"ok": True, "server": self.server.get("serverInfo"), "tools": len(tools)}
