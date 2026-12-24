# SPDX-License-Identifier: Apache-2.0
"""`tracker/tracker-profile`: a tool that serves the tracker profile itself is a project's tracker (ADR 0378).

An in-house ticketing tool needs no plugin and no server image of ours: it serves the eight tools of the
profile (`plugin.py`) over MCP streamable HTTP, at one address per project of the tool. The connector is a
project's, like Jira's: `url`, the MCP address of ONE project of the tool, and `token`, its bearer token.
Two projects of an organisation follow two projects of the tool with two addresses.

The address is typed by a person, where a plugin server's is written by the platform. So every request goes
through the organisation's egress allowlist and network bounds (`http/egress.py`, ADR 0066, ADR 0070), and a
redirect is refused, never followed: the next address is one nobody declared, and it would receive the
token. The scheme is not restricted, as for the generic MCP connector: `http://` reaches a tool of the same
cluster, and the allowlist decides on its host and port.

The policy is carried by the client, not read from the caller's context: a tracker is called from many
places (a webhook, the poll, a stage's status comment) and none of them is asked to remember it. Without a
policy, the guard decides as it does everywhere: refused in `enforce`.
"""

from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from typing import Any
from urllib.parse import urlsplit

import httpx
from tranibor_core.egress import EgressPolicy, host_port_of, use_policy

from ..errors import ConfigurationError
from ..mcp.client import McpClient, McpError, McpTool
from .plugin import ProfileTracker

#: The connector type. Not `mcp`: `POST /orgs/{org}/connectors` finds the kind from the type alone, and
#: `mcp` is already the type of the generic MCP connector (ADR 0378).
TYPE = "tracker-profile"

#: The pods that call the tool: the API (a delivery, a comment, the test) and the workers (the poll, the
#: status written at each step). A rule of the allowlist names the pods it is opened to.
CALLERS = ("api", "workers")

#: The tests' transport (an in-memory server): the platform builds the adapter, no test can hand it one.
TRANSPORT: httpx.AsyncBaseTransport | None = None


def check_tracker_profile(cfg: dict[str, Any]) -> None:
    """`url` and nothing else: an `http(s)` address with a host, no credentials in it (they would be stored
    and shown in clear) and no fragment (never sent)."""
    extra = sorted(set(cfg) - {"url"})
    if extra:
        raise ConfigurationError(f"a `{TYPE}` tracker is configured by `url` only, not {extra}")
    url = cfg.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ConfigurationError(
            f"a `{TYPE}` tracker needs `url`, the MCP address of one project of the tool"
        )
    if url != url.strip() or host_port_of(url) is None:
        raise ConfigurationError("`url` is a full address, `https://<host>/<path>` (or `http://`)")
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None:
        raise ConfigurationError("`url` carries no user name or password: the credential is the `token`")
    if parts.fragment:
        raise ConfigurationError("`url` has no `#` part: it is never sent to the tool")


def tracker_profile_egress(cfg: dict[str, Any]) -> list[tuple[str, int]]:
    """The tool's host and port: the one address the connector calls."""
    found = host_port_of(cfg.get("url"))
    return [found] if found else []


class _NoRedirect(httpx.AsyncBaseTransport):
    """What the guard let through, minus a redirect's answer."""

    def __init__(self, inner: httpx.AsyncBaseTransport | None) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        if response.is_redirect:
            await response.aclose()
            raise McpError(
                f"the tool answered with a redirect ({response.status_code}), which is not followed: "
                "give the address it finally answers at",
                response.status_code,
            )
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


class _UnderPolicy:
    """The generic MCP client (`McpClient`, the one the organisation's `mcp` connectors use), each call made
    under the organisation's own policy. It holds the client and is not one: Tranibor has a single client
    for the servers it does not run (ADR 0105)."""

    def __init__(self, client: McpClient, policy: EgressPolicy | None, family: str) -> None:
        self._client = client
        self._policy = policy
        self._family = family

    def _scope(self) -> AbstractContextManager[Any]:
        if self._policy is None:
            return nullcontext()
        return use_policy(self._policy, self._family, f"connector:tracker/{TYPE}")

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        with self._scope():
            return await self._client.call_tool(name, arguments)

    async def list_tools(self) -> list[McpTool]:
        with self._scope():
            return await self._client.list_tools()


class ToolTracker(ProfileTracker):
    """The tool's project as a tracker."""

    def __init__(self, client: _UnderPolicy, url: str, *, policy: EgressPolicy | None) -> None:
        host = urlsplit(url).netloc
        super().__init__(client, service=f"{TYPE}:{host}", kind=TYPE, identity={"host": host})
        self._url = url
        self._policy = policy

    async def test(self) -> dict[str, Any]:
        """The address is open to every pod that calls it, and the tool serves the whole profile. A rule
        opened to the API alone would pass a test run by the API, and leave each step's status unwritten."""
        found = host_port_of(self._url)
        if self._policy is not None and found is not None:
            for family in CALLERS:
                self._policy.check(*found, family, f"connector:tracker/{TYPE}")
        return await super().test()


def tracker_profile(cfg: dict[str, Any]) -> ToolTracker:
    """The adapter: `url` and `token` from the connector; the policy and the `User-Agent` from the platform
    (`tranibor_api.services.tracker_runtime`), never stored and never typed."""
    check_tracker_profile({"url": cfg.get("url")})
    if not cfg.get("token"):
        raise ConfigurationError(f"a `{TYPE}` tracker needs its `token`, the tool's bearer token")
    url = str(cfg["url"])
    policy = cfg.get("egress_policy")
    client = McpClient(
        url,
        token=str(cfg["token"]),
        transport=_NoRedirect(TRANSPORT),
        user_agent=str(cfg.get("user_agent") or ""),
    )
    family = str(cfg.get("egress_family") or "api")
    return ToolTracker(_UnderPolicy(client, policy, family), url, policy=policy)


__all__ = [
    "CALLERS",
    "TYPE",
    "ToolTracker",
    "check_tracker_profile",
    "tracker_profile",
    "tracker_profile_egress",
]
