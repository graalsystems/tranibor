"""What the tests of the MCP door's read tools share (S62-10, ADR 0150): a personal token with the scopes
asked for, and one JSON-RPC call with it."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient, Response


async def token(client: AsyncClient, *scopes: str, project: str | None = None) -> str:
    body: dict[str, Any] = {"name": "claude-code", "scopes": list(scopes)}
    if project:
        body["project"] = project
    created = await client.post("/api/v1/me/tokens", json=body)
    assert created.status_code == 201, created.text
    token = str(created.json()["token"])
    client.cookies.clear()
    return token


async def rpc(
    client: AsyncClient, token: str, method: str, params: dict[str, Any] | None = None, path: str = "/mcp"
) -> Response:
    message: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        message["params"] = params
    return await client.post(path, json=message, headers={"Authorization": f"Bearer {token}"})
