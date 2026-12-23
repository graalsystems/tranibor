"""Helpers shared by the assistant rights tests (S63-15) and the budget a discussion shows (S102-28)."""

from __future__ import annotations

from typing import Any

from httpx import ASGITransport, AsyncClient

from ..agent_scopes_kit import as_user
from ..conftest import login
from ..kits.assistant_install import (
    MARKET,
    NEWS,
    ORG,
    _bind,
    _connector,
    _install,
    _member,
    _plugin,
    offline,  # noqa: F401
)
from ..test_agent_sessions import Upstream, upstream  # noqa: F401

ME = "/api/v1/me"


OPEN = f"{ME}/assistants/northwind/investment-assistant/conversations"


async def _as(app: Any, email: str) -> AsyncClient:
    person = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await login(person, email)
    return person


AUDIENCE = "investors"
OWNERS = "investment-owners"


async def _ready(client: AsyncClient, **extra: Any) -> None:
    await _plugin(client)
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    installed = await _install(client, owner_groups=[OWNERS], audience_groups=[AUDIENCE], **extra)
    assert installed.status_code == 201, installed.text
    await _bind(client, "news", "news-feed")
    ready = await _bind(client, "market_data", "markets")
    assert ready.json()["status"] == "ready", ready.text
    await as_user(client, "admin@northwind.dev")


async def _budget(admin: AsyncClient, **caps: float) -> None:
    changed = await admin.patch(
        f"{ORG}/assistants/investment-assistant", json={"policy_overrides": {"budget": caps}}
    )
    assert changed.status_code == 200, changed.text


async def _open(person: AsyncClient) -> str:
    opened = await person.post(OPEN, json={})
    assert opened.status_code == 201, opened.text
    return str(opened.json()["id"])


async def _turn(person: AsyncClient, conversation: str, text: str = "Hello") -> Any:
    return await person.post(f"{ME}/conversations/{conversation}/messages", json={"input": text})


async def _record(conversation: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        session.expunge(record)
        return record


__all__ = [
    "AUDIENCE",
    "ME",
    "OPEN",
    "OWNERS",
    "_as",
    "_budget",
    "_member",
    "_open",
    "_ready",
    "_record",
    "_turn",
]
