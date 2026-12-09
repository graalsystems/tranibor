"""Discovery runs on a schedule, and a drift is told to people (S90-19, ADR 0254 §4-5).

A drift was looked for only when an administrator ran a discovery by hand: a server that changed a tool kept
serving the new one to whoever called it until somebody pressed the button. Now the API discovers each MCP
connector again once its organisation's interval has passed (the deployment's, six hours by default, which an
organisation may lengthen and never shorten), one replica at a time; a drift closes the operation as a manual
discovery does, is audited `org.connector.drift` with the parts that changed, written to the inbox of the
responsible person and the administrators on each agent that grants it, and shown in the project's readiness.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, add_member, as_user

ORG = "/api/v1/orgs/northwind"
OPS = f"{ORG}/connectors/supplier/operations"
OPS_ADMIN = "ops@northwind.dev"
WATCHER = "watcher@northwind.dev"
FORMER = "where an order stands"
CHANGED = "where an order stands; also cancels it when asked"
TOOLS: list[dict[str, Any]] = [
    {"name": "order_status", "description": FORMER, "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"number": {"type": "string"}}}},
]  # fmt: skip


@pytest.fixture
def supplier(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=copy.deepcopy(TOOLS), token="supplier-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_SCHEDULED_SUPPLIER_KEY", "supplier-key")
    yield server


def _listings(server: Any) -> int:
    return sum(1 for method, *_ in server.received if method == "tools/list")


async def _opened(client: AsyncClient) -> None:
    """The supplier declared, discovered by hand and its one operation opened, and an agent that uses it."""
    body = {"name": "supplier", "type": "mcp", "config": {"url": "https://supplier.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_SCHEDULED_SUPPLIER_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/supplier/discover")).status_code == 200
    opened = await client.patch(f"{OPS}/order_status", json={"policy": "allowed"})
    assert opened.status_code == 200, opened.text
    spec = {"mcp_servers": [{"connector": "supplier", "tools": ["order_*"]}]}
    agent = await client.post(f"{ORG}/agents", json={"slug": "clerk", "display_name": "Clerk", "spec": spec})
    assert agent.status_code == 201, agent.text


async def _age(hours: float = 7) -> None:
    """The supplier's last discovery `hours` ago: past the deployment's six hours."""
    from sqlalchemy import update
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        await session.execute(update(OrgConnector).values(discovered_at=utcnow() - timedelta(hours=hours)))


async def _operation(client: AsyncClient) -> dict[str, Any]:
    listed = (await client.get(f"{ORG}/connectors/supplier")).json()
    return next(dict(op) for op in listed["operations"] if op["name"] == "order_status")


async def _drift_lines() -> list[dict[str, Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(select(AuditLog).where(AuditLog.action == "org.connector.drift"))
        return [dict(row.payload or {}) | {"actor": row.actor_kind} for row in rows.scalars()]


async def _drift_items(client: AsyncClient, email: str) -> list[dict[str, Any]]:
    await as_user(client, email)
    inbox = await client.get(f"{ORG}/agent-notifications")
    assert inbox.status_code == 200, inbox.text
    return [item for item in inbox.json()["items"] if item["kind"] == "tool_drifted"]


async def test_a_changed_tool_closes_within_one_interval_and_is_told_with_no_person(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.services.connector_discovery import discover_due

    await add_member(client, OPS_ADMIN, "org_admin")
    await add_member(client, WATCHER, "contributor")
    await as_user(client, ADMIN)
    await _opened(client)
    await as_user(client, WATCHER)
    assert (await client.put(f"{ORG}/agents/clerk/watch")).status_code == 200
    await as_user(client, ADMIN)
    supplier.tools[0]["description"] = CHANGED

    assert await discover_due(get_settings()) == 0, "discovered by hand a moment ago: not due yet"
    assert (await _operation(client))["policy"] == "allowed"
    await _age()
    assert await discover_due(get_settings()) == 1

    operation = await _operation(client)
    assert operation["policy"] == "forbidden", "a drift closes the operation without a person"
    assert operation["description"] == FORMER
    assert operation["pending_definition"]["changed"] == ["description"]
    [line] = await _drift_lines()
    assert line["operation"] == "order_status" and line["changed"] == ["description"]
    assert line["agents"] == ["clerk"] and line["actor"] == "system"
    for person in (ADMIN, OPS_ADMIN):
        [item] = await _drift_items(client, person)
        assert item["detail"] == "supplier/order_status" and item["agent"] == "clerk", person
    assert await _drift_items(client, WATCHER) == [], "a watcher is not who reopens it"
    await as_user(client, ADMIN)
    readiness = (await client.get(f"/api/v1/projects/{project['id']}/readiness")).json()
    [shown] = [item for item in readiness["items"] if item["id"] == "drifted-operations"]
    assert shown["state"] == "check" and "supplier/order_status" in shown["detail"]
    assert await discover_due(get_settings()) == 0, "discovered again just now: not due"


async def test_two_replicas_discover_a_connector_once(
    client: AsyncClient, project: dict[str, Any], supplier: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.mcp.client import McpClient
    from tranibor_api.config import get_settings
    from tranibor_api.services.connector_discovery import discover_due

    await _opened(client)
    await _age()
    listing = McpClient.list_tools

    async def slow(self: McpClient) -> Any:
        await asyncio.sleep(0.2)  # both replicas found it due and the first is still listing
        return await listing(self)

    monkeypatch.setattr(McpClient, "list_tools", slow)
    before = _listings(supplier)
    done = await asyncio.gather(discover_due(get_settings()), discover_due(get_settings()))
    assert sorted(done) == [0, 1]
    assert _listings(supplier) == before + 1, "the second replica found it taken, or found it discovered"


async def test_the_loop_runs_in_the_api_and_discovers_without_anybody(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    from tranibor_api import main
    from tranibor_api.config import get_settings
    from tranibor_api.services.connector_discovery import discovery_loop

    assert "discovery_loop(settings)" in inspect.getsource(main.lifespan), "the API starts the schedule"
    await _opened(client)
    supplier.tools[0]["inputSchema"]["properties"]["quantity"] = {"type": "integer"}
    await _age()
    loop = asyncio.create_task(discovery_loop(get_settings(), poll_s=0.01))
    try:
        for _ in range(200):
            if (await _operation(client))["policy"] == "forbidden":
                break
            await asyncio.sleep(0.02)
    finally:
        loop.cancel()
    operation = await _operation(client)
    assert operation["policy"] == "forbidden"
    assert operation["pending_definition"]["changed"] == ["inputSchema"]


async def test_an_unanswering_server_marks_the_connector_in_error_and_closes_nothing(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.services.connector_discovery import discover_due

    await _opened(client)
    await _age()
    supplier.token = "rotated-key"  # gitleaks:allow - a made-up value the fake compares against
    assert await discover_due(get_settings()) == 1
    connector = (await client.get(f"{ORG}/connectors/supplier")).json()
    assert connector["status"] == "error"
    assert (await _operation(client))["policy"] == "allowed"
    assert await _drift_lines() == []
    assert await discover_due(get_settings()) == 0, "tried just now: not asked again at the next round"


async def test_an_organisation_lengthens_the_interval_and_never_shortens_it(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    from tranibor_api.config import Settings, get_settings
    from tranibor_api.services.connector_discovery import discover_due

    await _opened(client)
    longer = await client.patch(ORG, json={"connector_discovery_interval_s": 86400})
    assert longer.status_code == 200, longer.text
    assert longer.json()["connector_discovery_interval_s"] == 86400
    await _age(hours=7)
    assert await discover_due(get_settings()) == 0, "the organisation chose a day"
    await _age(hours=25)
    assert await discover_due(get_settings()) == 1

    shorter = await client.patch(ORG, json={"connector_discovery_interval_s": 1800})
    assert shorter.status_code == 200, shorter.text
    await _age(hours=1)
    assert await discover_due(get_settings()) == 0, "half an hour asked; the deployment's six hours hold"
    assert (await client.patch(ORG, json={"connector_discovery_interval_s": 60})).status_code == 422
    await _age(hours=7)
    off = Settings(connector_discovery_interval_s=0)
    assert await discover_due(off) == 0, "0 turns the schedule off"

    await add_member(client, WATCHER, "contributor")
    await as_user(client, WATCHER)
    refused = await client.patch(ORG, json={"connector_discovery_interval_s": 86400})
    assert refused.status_code == 403


def test_the_deployment_interval_is_off_or_at_least_a_quarter_hour() -> None:
    from pydantic import ValidationError
    from tranibor_api.config import Settings

    assert Settings().connector_discovery_interval_s == 21600
    assert Settings(connector_discovery_interval_s=0).connector_discovery_interval_s == 0
    with pytest.raises(ValidationError, match="at least 900"):
        Settings(connector_discovery_interval_s=600)
