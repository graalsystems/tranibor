# SPDX-License-Identifier: Apache-2.0
"""How long the API's own requests, its calls to connectors and the MCP door's tools take (S40-29).

Three histograms, process clocks like `http_requests_total`: a duration is not in the database, and the log
line that carries a request's draws no curve and raises no alert. A label is a route's template, a connector,
a tool, who called and how it ended: never an address, an argument, a result, a person, an organisation or
an identifier.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any, Final

from prometheus_client import Histogram
from starlette.requests import Request

from .content.address import redact
from .metrics import http_requests, registry

#: A console's page is felt slow past a second; a connector may take its thirty.
BOUNDS: Final = (0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)
#: The most (connector, tool) pairs a process keeps apart: past that, a new tool is `other` of its connector.
MOST_TOOLS: Final = 400
OTHER: Final = "other"
#: The `type` of a tool error that reached no server: the platform or the person's account said no.
REFUSED_TYPES: Final = frozenset(
    {
        "network_policy",
        "rate_limited",
        "account_not_connected",
        "member_secret_missing",
        "identity_unavailable",
    }
)

http_seconds = Histogram(
    "tranibor_http_request_seconds",
    "Time to the response of a request the API received (a stream: to its first byte)",
    ["method", "route"],
    buckets=BOUNDS,
    registry=registry,
)
connector_seconds = Histogram(
    "tranibor_connector_call_seconds",
    "Duration of a tool call to a connector",
    ["connector", "tool", "origin", "outcome"],
    buckets=BOUNDS,
    registry=registry,
)
door_seconds = Histogram(
    "tranibor_mcp_tool_seconds",
    "Duration of a tool called through the platform's own MCP server",
    ["tool", "outcome"],
    buckets=BOUNDS,
    registry=registry,
)

_seen: set[tuple[str, str]] = set()


class Outcome:
    """How a call ended: `error` until its caller says otherwise, so an exception needs no clause."""

    said = "error"

    def answered(self, status: int, body: Mapping[str, Any]) -> None:
        """What `broker.call` gives back: a status and a body."""
        refused = body.get("type") in REFUSED_TYPES
        self.said = "ok" if status < 400 else "refused" if refused else "error"


def count_request(request: Request, status: int, seconds: float) -> None:
    """One request answered, under the template of its route. No route: its duration is `unmatched`, since an
    address is anyone's to invent; `http_requests_total` keeps the address it always had, a page's cut."""
    route = getattr(request.scope.get("route"), "path", None)
    http_requests.labels(request.method, route or redact(request.url.path), str(status)).inc()
    http_seconds.labels(request.method, route or "unmatched").observe(seconds)


def _named(connector: str, tool: str) -> str:
    if (connector, tool) not in _seen:
        if len(_seen) >= MOST_TOOLS:
            return OTHER
        _seen.add((connector, tool))
    return tool


@contextmanager
def _timed(histogram: Histogram, *labels: str) -> Iterator[Outcome]:
    outcome, started = Outcome(), time.perf_counter()
    try:
        yield outcome
    except asyncio.CancelledError:
        outcome.said = "cancelled"
        raise
    finally:
        histogram.labels(*labels, outcome.said).observe(time.perf_counter() - started)


def connector_call(connector: str, tool: str, origin: str) -> Any:
    """Times one call to a connector. `origin`: `run`, `ask` (a discussion or its tasks), `action`
    (an action's call, or one its project's policy lets leave without a person) or `platform` (what the
    platform reads by itself: a mailbox)."""
    return _timed(connector_seconds, connector, _named(connector, tool), origin)


def door_call(tool: str) -> Any:
    """Times one tool of `/mcp`, announced to its caller: an unknown name never comes here."""
    return _timed(door_seconds, tool)
