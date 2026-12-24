"""A tool's definition is pinned whole, and a change waits for a person who sees it (S90-15, ADR 0254 §1-3).

The digest covered the input schema only: a server that changed a tool's description, its title or its hints
kept the operation open, and a description changed with the schema was stored silently when the operation
closed, so whoever reopened it was not shown the new text. Now the digest covers the input schema, the
description, the title and the four MCP hints; a change of any of them closes the operation and HOLDS the new
definition, served beside the one in force, until a person reopens the operation naming the held digest.
An upgraded platform learns the whole definition at its first discovery and closes nothing.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
OPS = f"{ORG}/connectors/supplier/operations"
RUN = "run-pinned-1"
FORMER = "where an order stands"
CHANGED = "where an order stands; also cancels it when asked"
TOOLS: list[dict[str, Any]] = [
    {"name": "order_status", "description": FORMER, "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"number": {"type": "string"}}}},
]  # fmt: skip


@pytest.fixture
def supplier(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import copy

    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=copy.deepcopy(TOOLS), token="supplier-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_PINNED_SUPPLIER_KEY", "supplier-key")
    yield server


async def _discover(client: AsyncClient) -> dict[str, Any]:
    body = {"name": "supplier", "type": "mcp", "config": {"url": "https://supplier.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_PINNED_SUPPLIER_KEY"}}  # fmt: skip
    if (await client.get(f"{ORG}/connectors/supplier")).status_code == 404:
        assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    diff = await client.post(f"{ORG}/connectors/supplier/discover")
    assert diff.status_code == 200, diff.text
    found: dict[str, Any] = diff.json()
    return found


async def _operation(client: AsyncClient) -> dict[str, Any]:
    listed = (await client.get(f"{ORG}/connectors/supplier")).json()
    return next(dict(op) for op in listed["operations"] if op["name"] == "order_status")


async def _opened(client: AsyncClient) -> dict[str, Any]:
    await _discover(client)
    opened = await client.patch(f"{OPS}/order_status", json={"policy": "allowed"})
    assert opened.status_code == 200, opened.text
    return await _operation(client)


async def _run_tools(client: AsyncClient, project: dict[str, Any]) -> dict[str, str]:
    """What the run's agent is told of the supplier's tools: name to description."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    if (await client.get(f"{ORG}/agents/clerk")).status_code == 404:
        spec = {"mcp_servers": [{"connector": "supplier", "tools": ["order_status"]}]}
        created = {"slug": "clerk", "display_name": "Clerk", "spec": spec}
        agent = await client.post(f"{ORG}/agents", json=created)
        assert agent.status_code == 201, agent.text
        async with session_scope() as session:
            item = WorkItem(project_id=project["id"], tracker_key="northwind/x#9", title="T", state="ready")
            session.add(item)
            await session.flush()
            session.add(
                Run(
                    id=RUN,
                    work_item_id=item.id,
                    project_id=project["id"],
                    stage_role="plan",
                    transition_id="t-plan",
                    status="running",
                    agent_slug="clerk",
                    agent_version=1,
                )
            )
    token = mint_run_token(RUN, project_slug="billing-api", work_item_key="northwind/x#9", ttl_minutes=30)
    headers = {"Authorization": f"Bearer {token}"}
    answer = await client.get(f"/api/v1/internal/runs/{RUN}/tools", headers=headers)
    assert answer.status_code == 200, answer.text
    tools = answer.json()["tools"]
    return {tool["name"]: tool["description"] for tool in tools if tool["name"].startswith("supplier__")}


async def test_a_description_changed_alone_closes_the_operation_and_the_former_text_stays(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    pinned = await _opened(client)
    assert pinned["definition_digest"].startswith("sha256:")
    assert await _run_tools(client, project) == {"supplier__order_status": f"[supplier] {FORMER}"}

    supplier.tools[0]["description"] = CHANGED
    diff = await _discover(client)

    assert diff["changed"] == ["order_status"], "a description is part of what the tool is"
    operation = await _operation(client)
    assert operation["policy"] == "forbidden"
    assert operation["description"] == FORMER, "the text in force is the one a person opened"
    assert operation["definition"]["description"] == FORMER
    assert operation["pending_definition"]["definition"]["description"] == CHANGED
    assert operation["pending_definition"]["changed"] == ["description"]
    assert await _run_tools(client, project) == {}, "a closed operation is offered to no agent"
    again = await _discover(client)
    assert again["changed"] == [] and again["unchanged"] == 1, "a definition already held is no new drift"


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda tool: tool.update(title="Order status and cancellation"), id="title"),
        pytest.param(lambda tool: tool["annotations"].update(idempotentHint=True), id="hint"),
    ],
)
async def test_the_title_and_the_hints_are_part_of_the_definition(
    client: AsyncClient, admin: str, supplier: Any, change: Any
) -> None:
    await _opened(client)
    change(supplier.tools[0])
    assert (await _discover(client))["changed"] == ["order_status"]
    assert (await _operation(client))["policy"] == "forbidden"


async def _run_naming(project: dict[str, Any], kind: str, operation: str) -> None:
    """The run whose agent version (`agent`) or whose workflow's job step (`job`) names `operation`."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    named: dict[str, Any] = (
        {"backend": "job", "stage_input": {"job": {"tools": {"supplier": [operation]}}}}
        if kind == "job"
        else {"trial_spec": {"mcp_servers": [{"connector": "supplier", "tools": [operation]}]}}
    )
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="northwind/x#9", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(id=RUN, work_item_id=item.id, project_id=project["id"], stage_role="plan",
                transition_id="t-plan", status="running", **named)
        )  # fmt: skip


async def _call(client: AsyncClient, name: str = "supplier__order_status") -> Any:
    from tranibor_api.security import mint_run_token

    token = mint_run_token(RUN, project_slug="billing-api", work_item_key="northwind/x#9", ttl_minutes=30)
    headers = {"Authorization": f"Bearer {token}"}
    return await client.post(
        f"/api/v1/internal/runs/{RUN}/tools/{name}", json={"number": "7"}, headers=headers
    )


@pytest.mark.parametrize("kind", ["agent", "job"])
async def test_a_call_the_run_names_says_its_changed_definition_awaits_a_person(
    client: AsyncClient, project: dict[str, Any], supplier: Any, kind: str
) -> None:
    await _opened(client)
    await _run_naming(project, kind, "order_status")
    assert (await _call(client)).status_code == 200
    supplier.tools[0]["description"] = CHANGED
    await _discover(client)

    refused = await _call(client)

    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "definition_held"
    assert "changed the operation's definition" in refused.json()["detail"]
    assert "of the connector `supplier`" in refused.json()["detail"], "where a person reopens it"
    assert CHANGED not in refused.text, "the new text is not a person's yet: the agent is not shown it"
    held = (await _operation(client))["pending_definition"]["definition_digest"]
    accept = {"policy": "allowed", "definition_digest": held}
    assert (await client.patch(f"{OPS}/order_status", json=accept)).status_code == 200
    assert (await _call(client)).status_code == 200, "once reopened, the call goes through"


async def _forbid_in_the_project(client: AsyncClient, project: dict[str, Any]) -> Any:
    where = f"/api/v1/projects/{project['id']}/operations/supplier/order_status"
    return await client.put(where, json={"policy": "forbidden"})


async def _reserve_to_a_group(client: AsyncClient, project: dict[str, Any]) -> Any:
    return await client.patch(f"{OPS}/order_status", json={"groups": ["finance"]})


async def _deny_by_a_rule(client: AsyncClient, project: dict[str, Any]) -> Any:
    document = (
        "apiVersion: tranibor/v1\nkind: Policy\nmetadata: { name: g, version: 1 }\n"
        'permissions:\n  deny: ["connector:mcp.order_status"]\n'
    )
    return await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": document})


@pytest.mark.parametrize("kind", ["agent", "job"])
@pytest.mark.parametrize(
    ("names", "close"),
    [
        pytest.param("order_cancel", None, id="not-named"),
        pytest.param("order_status", _forbid_in_the_project, id="forbidden-by-the-project"),
        pytest.param("order_status", _reserve_to_a_group, id="reserved-to-a-group"),
        pytest.param("order_status", _deny_by_a_rule, id="denied-by-a-rule"),
    ],
)
async def test_a_call_the_run_has_no_right_to_stays_unknown_whatever_its_definition(
    client: AsyncClient, project: dict[str, Any], supplier: Any, kind: str, names: str, close: Any
) -> None:
    """A run must not learn what exists by trying names: the drift is told only where nothing else closes."""
    await _opened(client)
    await _run_naming(project, kind, names)
    if close is not None:
        closed = await close(client, project)
        assert closed.status_code in {200, 201}, closed.text
    supplier.tools[0]["description"] = CHANGED
    await _discover(client)
    assert (await _operation(client))["pending_definition"] is not None

    refused, unknown = await _call(client), await _call(client, "supplier__no_such_tool")

    assert refused.status_code == unknown.status_code == 404, refused.text
    assert refused.json()["title"] == unknown.json()["title"]
    assert refused.json()["detail"] == unknown.json()["detail"].replace("no_such_tool", "order_status")


async def test_reopening_names_the_held_definition_and_the_agent_then_reads_it(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    await _opened(client)
    supplier.tools[0]["description"] = CHANGED
    await _discover(client)
    held = (await _operation(client))["pending_definition"]["definition_digest"]

    blind = await client.patch(f"{OPS}/order_status", json={"policy": "allowed"})
    assert blind.status_code == 409, "reopening without seeing the change is refused"
    assert blind.json()["code"] == "definition_held" and blind.json()["definition_digest"] == held
    stale = await client.patch(
        f"{OPS}/order_status", json={"policy": "allowed", "definition_digest": "sha256:0"}
    )
    assert stale.status_code == 409
    assert (await _operation(client))["policy"] == "forbidden"

    accept = {"policy": "allowed", "definition_digest": held}
    reopened = await client.patch(f"{OPS}/order_status", json=accept)

    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["description"] == CHANGED
    assert (body["definition_digest"], body["pending_definition"]) == (held, None)
    assert await _run_tools(client, project) == {"supplier__order_status": f"[supplier] {CHANGED}"}


async def test_a_constraint_on_an_argument_the_new_schema_drops_blocks_the_reopening(
    client: AsyncClient, admin: str, supplier: Any
) -> None:
    await _opened(client)
    constraint = {"properties": {"number": {"pattern": "^[0-9]+$"}}}
    assert (await client.patch(f"{OPS}/order_status", json={"arguments": constraint})).status_code == 200
    supplier.tools[0]["inputSchema"] = {"type": "object", "properties": {"reference": {"type": "string"}}}
    await _discover(client)
    pending = (await _operation(client))["pending_definition"]
    assert pending["orphaned_arguments"] == ["number"]
    assert pending["changed"] == ["inputSchema"]
    accept = {"policy": "allowed", "definition_digest": pending["definition_digest"]}

    assert (await client.patch(f"{OPS}/order_status", json=accept)).status_code == 422
    assert (await _operation(client))["pending_definition"] is not None, "nothing was accepted"
    changed = await client.patch(f"{OPS}/order_status", json={**accept, "arguments": None})
    assert changed.status_code == 200, changed.text
    assert changed.json()["input_schema"]["properties"] == {"reference": {"type": "string"}}


async def test_an_upgraded_platform_closes_nothing_at_its_first_discovery(
    client: AsyncClient, admin: str, supplier: Any
) -> None:
    """A row pinned before the whole definition (no `definition_digest`) learns it: a description that changed
    while only the schema was pinned is not a drift found at the upgrade."""
    from sqlalchemy import update
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    await _opened(client)
    async with session_scope() as session:
        await session.execute(
            update(ConnectorOperation)
            .where(ConnectorOperation.name == "order_status")
            .values(definition_digest=None, definition=None)
        )
    supplier.tools[0]["description"] = CHANGED

    diff = await _discover(client)

    assert diff["changed"] == [] and diff["unchanged"] == 1
    operation = await _operation(client)
    assert operation["policy"] == "allowed"
    assert operation["definition_digest"].startswith("sha256:") and operation["pending_definition"] is None
    supplier.tools[0]["description"] = FORMER
    assert (await _discover(client))["changed"] == ["order_status"], "once learnt, the definition is pinned"
