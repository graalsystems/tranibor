"""An agent created with a monthly cap, for the tests that need an agent with a budget."""

from __future__ import annotations

from httpx import AsyncClient


async def agent(client: AsyncClient, monthly: float | None) -> None:
    budget = {"monthly_usd": monthly} if monthly else {}
    created = await client.post(
        "/api/v1/orgs/northwind/agents",
        json={"slug": "coordinator", "display_name": "Coordinator", "spec": {"budget": budget}},
    )
    assert created.status_code == 201, created.text
