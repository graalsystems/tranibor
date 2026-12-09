"""An operation's access and effects are the organisation's; the server only suggests (ADR 0253, S90-14).

Before this change a discovered tool's `access` was the server's `readOnlyHint`, nobody could correct it,
and a server that flipped the hint reclassified the tool at the next discovery. Now the organisation sets
`access` and `effects`, the server's hints are kept apart as a suggestion, a drift is judged on the
server's hint against the hint it gave before, and a call that sends data out (`exports_data`) needs a
person once its run read a restricted base (ADR 0114).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
OPS = f"{ORG}/connectors/supplier/operations"
TOOLS: list[dict[str, Any]] = [
    {"name": "order_status", "description": "where an order stands", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"number": {"type": "string"}}}},
    {"name": "send_report", "description": "mails a report to a customer", "inputSchema": {"type": "object"},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}},
    {"name": "purge_orders", "description": "deletes old orders", "inputSchema": {"type": "object"},
     "annotations": {"destructiveHint": True}},
]  # fmt: skip


@pytest.fixture
def supplier(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[{**tool} for tool in TOOLS], token="supplier-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_CLASSIFY_SUPPLIER_KEY", "supplier-key")
    yield server


async def _discovered(client: AsyncClient) -> dict[str, dict[str, Any]]:
    body = {"name": "supplier", "type": "mcp", "config": {"url": "https://supplier.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_CLASSIFY_SUPPLIER_KEY"}}  # fmt: skip
    if (await client.get(f"{ORG}/connectors/supplier")).status_code == 404:
        assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/supplier/discover")).status_code == 200
    listed = await client.get(f"{ORG}/connectors/supplier")
    assert listed.status_code == 200, listed.text
    return {op["name"]: op for op in listed.json()["operations"]}


def _hint(server: Any, name: str, **annotations: Any) -> None:
    for tool in server.tools:
        if tool["name"] == name:
            tool["annotations"] = annotations


async def test_discovery_keeps_the_servers_hints_apart(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    ops = await _discovered(client)
    assert ops["order_status"]["access"] == "read" and ops["order_status"]["hinted_access"] == "read"
    assert ops["send_report"]["hinted_effects"] == ["external"]
    assert ops["purge_orders"]["hinted_access"] == "write" and ops["purge_orders"]["hinted_effects"] == [
        "destructive"
    ]
    assert all(op["policy"] == "forbidden" for op in ops.values()), "born closed: the hint decides nothing"
    assert not any(op["access_set_by_person"] for op in ops.values())


async def test_a_person_classification_survives_a_server_that_flips_its_hint(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    await _discovered(client)
    # The server calls `send_report` a write; the organisation agrees and says it reaches outside.
    set_ = await client.patch(
        f"{OPS}/send_report", json={"access": "write", "effects": ["external", "exports_data"]}
    )
    assert set_.status_code == 200, set_.text
    opened = await client.patch(f"{OPS}/send_report", json={"policy": "allowed"})
    assert opened.status_code == 200

    _hint(supplier, "send_report", readOnlyHint=True)  # the server now says it only reads
    ops = await _discovered(client)

    report = ops["send_report"]
    assert report["access"] == "write", "a server's hint never turns a write a person classified into a read"
    assert report["effects"] == ["exports_data", "external"]
    assert report["hinted_access"] == "read", "what the server says is kept, as a suggestion"
    assert report["policy"] == "forbidden", "the hint moved: the operation closes and a person looks again"


async def test_a_hint_that_does_not_move_is_no_drift_whatever_the_person_chose(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    await _discovered(client)
    # The server calls `order_status` a read; the organisation knows it writes (it marks the order as seen).
    assert (await client.patch(f"{OPS}/order_status", json={"access": "write"})).status_code == 200
    assert (await client.patch(f"{OPS}/order_status", json={"policy": "approval"})).status_code == 200

    ops = await _discovered(client)

    assert ops["order_status"]["access"] == "write"
    assert ops["order_status"]["policy"] == "approval", "the server said the same: nothing drifted"


async def test_turning_a_write_into_a_read_asks_for_a_fresh_authentication(
    client: AsyncClient, project: dict[str, Any], supplier: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness

    await _discovered(client)
    later = time.time() + 11 * 60
    monkeypatch.setattr(freshness.time, "time", lambda: later)
    old = await client.patch(f"{OPS}/purge_orders", json={"access": "read", "effects": []})
    assert old.status_code == 401 and old.json()["errors"][0]["error"] == "step_up_required"
    monkeypatch.undo()
    raised = await client.patch(f"{OPS}/order_status", json={"access": "write"})
    assert raised.status_code == 200, "a read turned into a write needs no fresh authentication"


async def test_destructive_and_external_only_on_a_write(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    await _discovered(client)
    refused = await client.patch(f"{OPS}/order_status", json={"effects": ["destructive"]})
    assert refused.status_code == 422 and "only a write" in refused.text
    allowed = await client.patch(f"{OPS}/order_status", json={"effects": ["exports_data"]})
    assert allowed.status_code == 200, "a read may send data out (a query sent to a third party)"


def test_a_plugin_operation_declaring_destructive_on_a_read_is_refused_by_the_contract() -> None:
    import tranibor_contracts as contracts
    from jsonschema import Draft202012Validator

    validator = Draft202012Validator(contracts.load_schema("plugin-server.schema.json"))
    operation = {"name": "lookup", "access": "read", "effects": ["destructive"]}
    errors = list(validator.iter_errors({**_server(), "operations": [operation]}))
    assert errors, "a read declared destructive must be refused"
    good = {"name": "lookup", "access": "read", "effects": ["exports_data"]}
    assert not list(validator.iter_errors({**_server(), "operations": [good]}))


def _server() -> dict[str, Any]:
    import json

    import tranibor_contracts as contracts

    path = contracts.schemas_dir() / "examples" / "plugin-server.example.json"
    loaded: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return loaded


async def _run_headers(client: AsyncClient, project: dict[str, Any], *, restricted: bool) -> dict[str, str]:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    spec = {"mcp_servers": [{"connector": "supplier", "tools": ["order_status"]}]}
    agent = await client.post(f"{ORG}/agents", json={"slug": "clerk", "display_name": "Clerk", "spec": spec})
    assert agent.status_code == 201, agent.text
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="northwind/x#7", title="T", state="ready")
        if restricted:
            item.restricted_knowledge = ["payroll"]
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id="run-classify-1",
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="plan",
                transition_id="t-plan",
                status="running",
                agent_slug="clerk",
                agent_version=1,
            )
        )
    token = mint_run_token(
        "run-classify-1", project_slug="billing-api", work_item_key="northwind/x#7", ttl_minutes=30
    )
    return {"Authorization": f"Bearer {token}"}


TOOL = "/api/v1/internal/runs/run-classify-1/tools/supplier__order_status"


@pytest.mark.parametrize("restricted", [True, False])
async def test_a_call_that_sends_data_out_needs_a_person_once_the_run_read_restricted_content(
    client: AsyncClient, project: dict[str, Any], supplier: Any, restricted: bool
) -> None:
    await _discovered(client)
    assert (await client.patch(f"{OPS}/order_status", json={"effects": ["exports_data"]})).status_code == 200
    assert (await client.patch(f"{OPS}/order_status", json={"policy": "allowed"})).status_code == 200
    headers = await _run_headers(client, project, restricted=restricted)

    answer = await client.post(TOOL, headers=headers, json={"number": "42"})

    assert answer.status_code == 200, answer.text
    if restricted:
        assert answer.json()["status_code"] == 202, "proposed, not made: a person decides"
        assert answer.json()["result"]["status"] == "pending_approval"
        assert supplier.calls == [], "nothing reached the server"
    else:
        assert answer.json()["status_code"] == 200, "an allowed read of a run that read nothing restricted"
        assert [name for name, _ in supplier.calls] == ["order_status"]
