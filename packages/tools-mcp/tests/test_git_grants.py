"""The run's git grants for a scope of several repositories (ADR 0275 §8): `grants[]` of `POST /git-token`."""

from __future__ import annotations

import json

import httpx
from tranibor_tools_mcp.client import GitGrant, InternalClient


def _client(body: dict[str, object]) -> InternalClient:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/internal/runs/r-1/git-token"
        return httpx.Response(
            200, content=json.dumps(body).encode(), headers={"content-type": "application/json"}
        )

    return InternalClient("http://api/internal", "r-1", "tok", transport=httpx.MockTransport(answer))


async def test_each_owner_s_grant_is_read() -> None:
    grant = {"expires_at": "2026-12-09T12:00:00Z"}
    client = _client(
        {
            "token": "lead",
            "grants": [
                {"owner": "acme", "repositories": ["acme/api", "acme/web"], "token": "t-acme", **grant},
                {"owner": "globex", "repositories": ["globex/lib"], "token": "t-globex", **grant},
            ],
        }
    )
    async with client:
        grants = await client.fetch_git_grants()
    assert grants == [
        GitGrant(owner="acme", repositories=("acme/api", "acme/web"), token="t-acme"),
        GitGrant(owner="globex", repositories=("globex/lib",), token="t-globex"),
    ]
    assert "t-acme" not in repr(grants[0]), "a grant's token never shows in a log line"


async def test_an_answer_without_grants_grants_nothing() -> None:
    async with _client({"token": None}) as client:
        assert await client.fetch_git_grants() == []
