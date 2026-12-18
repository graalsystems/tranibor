"""An agent in a list says how it runs, so a client offers Chat or Talk without one call per agent (#1943)."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient


async def _agent(client: AsyncClient, slug: str, spec: dict[str, Any], kind: str = "internal") -> None:
    created = await client.post(
        "/api/v1/orgs/northwind/agents",
        json={"slug": slug, "kind": kind, "display_name": slug, "spec": spec},
    )
    assert created.status_code == 201, created.text


async def test_the_list_carries_each_agent_s_runtime_kind(client: AsyncClient, admin: str) -> None:
    await _agent(client, "chatty", {"instructions": "Help.", "runtime": {"kind": "prompt"}})
    await _agent(client, "coder", {"instructions": "Code."})
    await _agent(client, "caller", {}, kind="external")
    listing = await client.get("/api/v1/orgs/northwind/agents")
    assert listing.status_code == 200, listing.text
    kinds = {a["slug"]: a["runtime_kind"] for a in listing.json()["items"]}
    assert kinds["chatty"] == "prompt"
    assert kinds["coder"] == "acp"  # no runtime in the spec: an ACP coding agent
    one = await client.get("/api/v1/orgs/northwind/agents/chatty")
    assert one.json()["runtime_kind"] == "prompt"
