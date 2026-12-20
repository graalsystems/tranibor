"""No other site frames an answer of the API (ADR 0301, found beside its design review; `framing.py`).

Each case names the guard it proves: without `never_framed` in the logging middleware, a JSON answer read with
the person's cookie, a refusal and the API's own documentation could be laid under another site's page."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from starlette.datastructures import MutableHeaders
from tranibor_api.framing import NEVER_FRAMED, never_framed


def _refused_to_frames(headers: Any) -> None:
    assert headers["content-security-policy"] == NEVER_FRAMED
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/api/v1/me", "/api/v1/orgs", "/healthz", "/docs", "/api/v1/no-such-route"])
async def test_an_answer_without_a_policy_of_its_own_is_never_framed(client: AsyncClient, path: str) -> None:
    answer = await client.get(path)
    _refused_to_frames(answer.headers)


async def test_a_refusal_is_never_framed_either(client: AsyncClient) -> None:
    client.cookies.clear()
    answer = await client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-token"})
    assert answer.status_code == 401
    _refused_to_frames(answer.headers)


def test_a_route_s_own_policy_is_kept_whole() -> None:
    """A route that chose who may frame it (the content host, a sandboxed download) keeps its policy."""
    own = "default-src 'none'; sandbox; frame-ancestors https://console.example"
    headers = MutableHeaders({"Content-Security-Policy": own, "X-Content-Type-Options": "nosniff"})
    never_framed(headers)
    assert headers["content-security-policy"] == own
    assert "x-frame-options" not in headers
