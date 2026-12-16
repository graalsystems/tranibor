# SPDX-License-Identifier: Apache-2.0
"""A member's turn with the investment assistant: the installation made ready, the member, the conversation
and the turn (shared by the stop and the spend readback tests)."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from ..agent_scopes_kit import as_user
from .assistant_install import MARKET, NEWS, _bind, _connector, _install, _member, _plugin
from .assistant_rights import ME, OPEN, _as

AUDIENCE = "investors"
PERSON = "probe@northwind.dev"


async def _ready(client: AsyncClient) -> None:
    await _plugin(client)
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    installed = await _install(client, audience_groups=[AUDIENCE])
    assert installed.status_code == 201, installed.text
    await _bind(client, "news", "news-feed")
    ready = await _bind(client, "market_data", "markets")
    assert ready.json()["status"] == "ready", ready.text
    await as_user(client, "admin@northwind.dev")


async def _person(client: AsyncClient, app: Any, email: str = PERSON) -> AsyncClient:
    await _member(client, email, [AUDIENCE])
    return await _as(app, email)


async def _opened(person: AsyncClient) -> str:
    opened = await person.post(OPEN, json={})
    assert opened.status_code == 201, opened.text
    return str(opened.json()["id"])


async def _turn(person: AsyncClient, conversation: str, text: str = "Hello") -> Any:
    return await person.post(f"{ME}/conversations/{conversation}/messages", json={"input": text})
