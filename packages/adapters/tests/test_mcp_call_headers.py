"""`calling_with`: the headers of one `tools/call`, and only those (ADR 0169 §6).

The door is narrow on purpose: the W3C trace context and a write's idempotency key, nothing else, so
that no secret and no identity can be attached to a call through it.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from tranibor_adapters.mcp import McpClient, calling_with

TRACEPARENT = "00-" + "ab" * 16 + "-" + "cd" * 8 + "-01"


def _client(seen: list[tuple[str, dict[str, str]]]) -> McpClient:
    def handler(request: httpx.Request) -> httpx.Response:
        body: dict[str, Any] = json.loads(request.content or b"{}")
        method = str(body.get("method", ""))
        seen.append((method, {k.lower(): v for k, v in request.headers.items()}))
        result: dict[str, Any] = {"content": []}
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "s"}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": result})

    return McpClient("https://s.test/mcp", token="key", transport=httpx.MockTransport(handler))


async def test_the_headers_reach_the_tools_call_only_and_do_not_outlive_the_block() -> None:
    seen: list[tuple[str, dict[str, str]]] = []
    client = _client(seen)

    with calling_with({"traceparent": TRACEPARENT, "Idempotency-Key": "a:0"}):
        await client.call_tool("t", {})
    await client.call_tool("t", {})

    with_header = [(m, h) for m, h in seen if "traceparent" in h]
    assert [m for m, _ in with_header] == ["tools/call"], "not initialize, not the notification"
    assert with_header[0][1]["traceparent"] == TRACEPARENT
    assert with_header[0][1]["idempotency-key"] == "a:0"
    last = [h for m, h in seen if m == "tools/call"][-1]
    assert "traceparent" not in last, "restored on exit"


async def test_a_credential_header_is_refused_and_never_overrides_the_clients() -> None:
    with pytest.raises(ValueError, match="Authorization"), calling_with({"Authorization": "Bearer stolen"}):
        pass
    with (
        pytest.raises(ValueError, match="x-user"),
        calling_with({"traceparent": TRACEPARENT, "x-user": "someone@example.com"}),
    ):
        pass
