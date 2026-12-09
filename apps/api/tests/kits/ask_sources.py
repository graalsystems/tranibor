"""What the Ask connector tests share: opening a connector to Ask, a turn of the house assistant."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from ..test_agent_sessions import Upstream
from .assistant_rights import ME
from .discussion_offers import _offered

ORG = "/api/v1/orgs/northwind"
ASK_CONNECTORS = f"{ORG}/ask/connectors"
SUPPLIER = "fournisseur"


async def _open_to_ask(client: AsyncClient, name: str = SUPPLIER) -> None:
    opened = await client.put(f"{ASK_CONNECTORS}/{name}")
    assert opened.status_code == 200, opened.text
    assert opened.json()["offered"] is True and opened.json()["name"] == name


async def _ask_turn(client: AsyncClient, upstream: Upstream, *calls: tuple[str, dict[str, Any]]) -> Any:
    """One turn of the house assistant for whoever `client` is; the model makes `calls`, then answers."""
    opened = await client.post(f"{ME}/conversations", json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"
    script = upstream.model
    for tool, arguments in calls:
        script = script.call(tool, arguments)
    script.say("Done.")
    turn = await client.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "Go"})
    assert turn.status_code == 200, turn.text
    return opened.json()["id"], turn.json()


def _sent_tools(upstream: Upstream) -> set[str]:
    return _offered(upstream, 0)


def _told(upstream: Upstream) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [m["content"] for m in last["messages"] if m["role"] == "tool"]
