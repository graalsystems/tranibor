"""A person, their token and the MCP door, as the decision tools' tests need them (drafting, taking)."""

from __future__ import annotations

from typing import Any

from httpx import ASGITransport, AsyncClient

from .human_actor import _member, _session
from .human_requests import _request

PERSON = "lea@northwind.dev"
OTHER = "max@northwind.dev"


async def _token(app: Any, email: str, *scopes: str) -> str:
    person = await _session(app, email)
    try:
        created = await person.post("/api/v1/me/tokens", json={"name": "claude-code", "scopes": list(scopes)})
        assert created.status_code == 201, created.text
        return str(created.json()["token"])
    finally:
        await person.aclose()


async def _rpc(app: Any, token: str, method: str, params: dict[str, Any] | None = None) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as door:
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        response = await door.post(
            "/mcp",
            json=message,
            headers={"Authorization": f"Bearer {token}", "User-Agent": "claude-code/2.1"},
        )
        assert response.status_code == 200, response.text
        return response.json()


async def _tool(app: Any, token: str, name: str, **arguments: Any) -> Any:
    return (await _rpc(app, token, "tools/call", {"name": name, "arguments": arguments}))["result"]


async def _row(request_id: str) -> Any:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(HumanRequest, request_id)


async def _audit(action: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


async def _decided_events() -> int:
    from sqlalchemy import func, select
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import EventType

    async with session_scope() as session:
        return int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(Event)
                    .where(Event.type == EventType.WORKITEM_HUMAN_DECIDED.value)
                )
            ).scalar_one()
        )


async def _setup(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    mine = await _request(client, project["id"], "Ship 1.2", user=PERSON)
    theirs = await _request(client, project["id"], "Ship 2.0", user=OTHER)
    await _member(client, PERSON, "contributor", [])
    await _member(client, OTHER, "contributor", [])
    return {"mine": mine, "theirs": theirs}
