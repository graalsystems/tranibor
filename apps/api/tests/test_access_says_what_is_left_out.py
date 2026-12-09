"""`/access` says what an agent version cannot do, and what binds what it can (S90-18).

For each connector the version names, every operation it is not offered carries its reason: forbidden by
the organisation or by the project, reserved to project groups, not named by the version, named but absent
from the connector, closed by a drift of its definition. Each offered tool carries its effects, every
level's argument constraint and every level's approval condition, an inert one marked. The run's listing
is still read from the same function, so what `/access` says is offered is what a run gets.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
SCHEMA = {"type": "object", "properties": {"env": {"type": "string"}}}
OPERATIONS = ["deploy", "rollback", "purge", "payroll", "status", "approve_me"]
TOOLS = [
    {"name": n, "description": n, "inputSchema": SCHEMA, "annotations": {"readOnlyHint": True}}
    for n in OPERATIONS
]
PROD = {"properties": {"env": {"const": "prod"}}}
ONLY_SHOP = {"properties": {"env": {"enum": ["staging", "prod"]}}, "required": ["env"]}


@pytest.fixture
def ops(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(tool) for tool in TOOLS], token="ops-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_OPS_KEY", "ops-key")
    yield server


async def _organisation(client: AsyncClient, project: dict[str, Any]) -> None:
    """ops: `deploy` allowed with a constraint and a condition, `rollback` forbidden by the organisation,
    `purge` forbidden by the project, `payroll` reserved to a group the project is not in, `status` allowed
    and not named by the version, `approve_me` under approval (so a condition on it decides nothing)."""
    body = {"name": "ops", "type": "mcp", "config": {"url": "https://ops.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_OPS_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/ops/discover")).status_code == 200
    patches: dict[str, dict[str, Any]] = {
        "deploy": {"policy": "allowed", "arguments": ONLY_SHOP, "approval_when": PROD},
        "rollback": {"policy": "forbidden"},
        "purge": {"policy": "allowed"},
        "payroll": {"policy": "allowed", "groups": ["finance"]},
        "status": {"policy": "allowed"},
        "approve_me": {"policy": "approval"},
    }
    for operation, patch in patches.items():
        done = await client.patch(f"{ORG}/connectors/ops/operations/{operation}", json=patch)
        assert done.status_code == 200, done.text
    narrowed = await client.put(
        f"/api/v1/projects/{project['id']}/operations/ops/purge", json={"policy": "forbidden"}
    )
    assert narrowed.status_code in {200, 201}, narrowed.text


async def _version(client: AsyncClient) -> None:
    grants: list[Any] = [
        "deploy",
        "rollback",
        "purge",
        "payroll",
        "ghost",
        {"name": "approve_me", "approval_when": PROD},
    ]
    spec = {"mcp_servers": [{"connector": "ops", "tools": grants}]}
    created = await client.post(f"{ORG}/agents", json={"slug": "deployer", "display_name": "D", "spec": spec})
    assert created.status_code == 201, created.text


async def _access(client: AsyncClient) -> dict[str, dict[str, Any]]:
    access = await client.get(f"{ORG}/agents/deployer/access", params={"project": "billing-api"})
    assert access.status_code == 200, access.text
    return {t["name"]: t for t in access.json()["tools"] if t["source"] == "connector"}


async def test_every_operation_not_offered_says_why(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    await _organisation(client, project)
    await _version(client)

    tools = await _access(client)

    refused = {name: t["reason"] for name, t in tools.items() if t["origin"] == "refused"}
    assert set(refused) == {"ops__rollback", "ops__purge", "ops__payroll", "ops__status", "ops__ghost"}
    assert refused["ops__rollback"] == "forbidden by the organisation"
    assert refused["ops__purge"] == "forbidden by the project"
    assert "finance" in refused["ops__payroll"]
    assert refused["ops__status"] == "the version does not name it"
    assert "no such operation" in refused["ops__ghost"]


async def test_an_offered_tool_carries_its_constraints_and_conditions_by_level(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    await _organisation(client, project)
    await _version(client)

    tools = await _access(client)

    deploy = tools["ops__deploy"]
    assert deploy["origin"] == "agent" and deploy["access"] == "read"
    assert deploy["constraints"] == [{"level": "organisation", "rule": ONLY_SHOP, "inert": False}]
    assert deploy["conditions"] == [{"level": "organisation", "rule": PROD, "inert": False}]
    approve_me = tools["ops__approve_me"]
    assert approve_me["access"] == "approval"
    assert approve_me["conditions"] == [{"level": "agent", "rule": PROD, "inert": True}], (
        "already asks every call"
    )


async def test_what_access_offers_is_what_the_run_is_listed(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    await _organisation(client, project)
    await _version(client)
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="northwind/x#1", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(Run(id="run-left-out", work_item_id=item.id, project_id=project["id"], stage_role="x",
                        status="running", agent_slug="deployer", agent_version=1))  # fmt: skip
    token = mint_run_token(
        "run-left-out", project_slug="billing-api", work_item_key="northwind/x#1", ttl_minutes=5
    )
    listed = await client.get(
        "/api/v1/internal/runs/run-left-out/tools", headers={"Authorization": f"Bearer {token}"}
    )
    assert listed.status_code == 200, listed.text

    offered = {name for name, t in (await _access(client)).items() if t["origin"] != "refused"}
    assert offered == {t["name"] for t in listed.json()["tools"] if t["name"].startswith("ops__")}
    assert offered == {"ops__deploy", "ops__approve_me"}


async def test_an_operation_closed_by_a_drift_says_so(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    await _organisation(client, project)
    await _version(client)
    ops.tools = [
        {**tool, "description": "now deletes the environment"} if tool["name"] == "deploy" else tool
        for tool in ops.tools
    ]
    assert (await client.post(f"{ORG}/connectors/ops/discover")).status_code == 200

    tools = await _access(client)

    assert tools["ops__deploy"]["origin"] == "refused"
    assert tools["ops__deploy"]["reason"].startswith("closed by a drift of its definition")
