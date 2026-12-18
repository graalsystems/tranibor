"""An organisation's connector is checked right after it is saved (#626).

Its status stayed `unknown` until somebody pressed *Discover*, while a project's connector is tested on
save. The save now schedules the connector's own discovery in the background, once the transaction has
committed: `ok` when the server answered, `error` with the reason when it did not, and for a connector the
platform cannot test from here, a state of its own: `needs_person` (its server answers a person only) or
`via_outpost` (reached from inside the organisation's network), never a pretended `ok`.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import as_user  # noqa: F401
from .kits import outpost_route as route
from .kits import outposts as kit

ORG = "/api/v1/orgs/northwind"
KEY = "supplier-key"  # gitleaks:allow - a made-up value the fake compares against
TOOLS: list[dict[str, Any]] = [
    {"name": "order_status", "description": "where an order stands", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"number": {"type": "string"}}}},
]  # fmt: skip


@pytest.fixture
def supplier(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=copy.deepcopy(TOOLS), token=KEY)
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_HEALTH_SUPPLIER_KEY", KEY)
    yield server


def _body(**config: Any) -> dict[str, Any]:
    return {
        "name": "supplier",
        "type": "mcp",
        "config": {"url": "https://supplier.test/mcp"} | config,
        "secret_refs": {"token": "env:CONNECTOR_HEALTH_SUPPLIER_KEY"},
    }


async def _settled(client: AsyncClient, name: str = "supplier") -> dict[str, Any]:
    from tranibor_api.services.org_connector_health import drain

    await drain()
    return (await client.get(f"{ORG}/connectors/{name}")).json()


async def test_a_saved_connector_is_ok_once_its_server_answered(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    created = await client.post(f"{ORG}/connectors", json=_body())
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "unknown", "the response does not wait for the check"
    saved = await _settled(client)
    assert saved["status"] == "ok" and saved["last_check_at"] and saved["last_error"] is None


async def test_a_saved_connector_whose_server_refuses_is_in_error_with_the_reason(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    supplier.token = "rotated-key"  # gitleaks:allow - a made-up value the fake compares against
    assert (await client.post(f"{ORG}/connectors", json=_body())).status_code == 201
    saved = await _settled(client)
    assert saved["status"] == "error" and saved["last_error"]


async def test_a_secret_set_checks_the_connector_again(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    supplier.token = "rotated-key"  # gitleaks:allow - a made-up value the fake compares against
    assert (await client.post(f"{ORG}/connectors", json=_body())).status_code == 201
    assert (await _settled(client))["status"] == "error"
    supplier.token = KEY
    reset = await client.put(f"{ORG}/connectors/supplier/secrets/token", json={"value": KEY})
    assert reset.status_code == 200, reset.text
    assert reset.json()["status"] == "unknown"
    assert (await _settled(client))["status"] == "ok"


async def test_a_connector_that_answers_a_person_only_is_not_called_ok(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    body = _body(identity_modes=["user_exchange"], token_exchange={"audience": "supplier-api"})
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    saved = await _settled(client)
    assert saved["status"] == "needs_person" and "person" in saved["last_error"]
    assert not [m for m, *_ in supplier.received if m == "tools/list"], "nothing was asked of its server"


async def test_a_connector_at_an_outpost_is_not_called_ok(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    route.switch_on(monkeypatch)
    await kit.create(client, route.SLUG)
    declared = await client.post(
        f"{route.ORG}/connectors",
        json={
            "name": route.CONNECTOR,
            "type": "mcp-outpost",
            "config": {"outpost": route.SLUG, "endpoint": route.ALIAS},
        },
    )
    assert declared.status_code == 201, declared.text
    from tranibor_api.services.org_connector_health import drain

    await drain()
    saved = (await client.get(f"{route.ORG}/connectors/{route.CONNECTOR}")).json()
    assert saved["status"] == "via_outpost" and "outpost" in saved["last_error"]


async def test_a_declaration_that_is_refused_schedules_no_check(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    assert (await client.post(f"{ORG}/connectors", json=_body())).status_code == 201
    await _settled(client)
    listed = sum(1 for m, *_ in supplier.received if m == "tools/list")
    assert (await client.post(f"{ORG}/connectors", json=_body())).status_code == 409
    await _settled(client)
    assert sum(1 for m, *_ in supplier.received if m == "tools/list") == listed
