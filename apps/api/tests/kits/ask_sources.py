"""What the Ask connector tests share: opening a connector to Ask, a turn of the house assistant."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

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


async def _exchange_connector(
    name: str,
    operations: dict[str, str] | tuple[str, ...],
    *,
    availability: str = "all_projects",
    offered: bool = True,
    kind: str = "mcp",
    type_: str = "mcp",
    config: dict[str, Any] | None = None,
    access: str = "read",
) -> None:
    """A connector written straight to the table, with `operations` (a name or a name -> policy) allowed."""
    from tranibor_api.db.models import ConnectorOperation, Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    declared = config or {
        "url": f"https://{name}.test/mcp",
        "identity_modes": ["service", "user_exchange"],
        "token_exchange": {"audience": f"{name}-mcp"},
    }
    policies = operations if isinstance(operations, dict) else dict.fromkeys(operations, "allowed")
    async with session_scope() as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        connector = OrgConnector(
            org_id=org_id,
            name=name,
            kind=kind,
            type=type_,
            config=declared,
            availability=availability,
            offered_to_ask=offered,
        )
        session.add(connector)
        await session.flush()
        for operation, policy in policies.items():
            session.add(
                ConnectorOperation(
                    org_id=org_id, connector_id=connector.id, name=operation, access=access, policy=policy
                )
            )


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


async def _again(
    client: AsyncClient, upstream: Upstream, conversation: str, *calls: tuple[str, dict[str, Any]]
) -> None:
    """Another turn in `conversation`: the person asks for a change, the model makes `calls`, then answers."""
    script = upstream.model
    for tool, arguments in calls:
        script = script.call(tool, arguments)
    script.say("Done again.")
    said = await client.post(f"{ME}/conversations/{conversation}/messages", json={"input": "Change it"})
    assert said.status_code == 200, said.text


def _sent_tools(upstream: Upstream) -> set[str]:
    return _offered(upstream, 0)


def _told(upstream: Upstream) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [m["content"] for m in last["messages"] if m["role"] == "tool"]
