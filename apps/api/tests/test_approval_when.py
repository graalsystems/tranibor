"""An operation's approval may depend on its arguments (S90-16, ADR 0250).

`approval_when` is a JSON Schema a call's arguments are tested against: a call that matches needs a person,
for that call only. Each level only adds one — the plugin's or the type's floor, the organisation's rule, the
project's policy, the agent's grant —, it fails toward a person (an absent argument, a value of another type),
and it is decided per call by one function, which the run's call path, a workflow's action and an agent
session all ask.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
ARGO_SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "revision": {"type": "string"}},
    "required": ["name"],
}
PAY_SCHEMA = {"type": "object", "properties": {"amount": {}, "to": {"type": "string"}}}
TOOLS: list[dict[str, Any]] = [
    {"name": "sync_application", "description": "syncs an application", "inputSchema": ARGO_SCHEMA,
     "annotations": {"readOnlyHint": True}},
    # A read here so that the call reaches the fake server when it is free: what is judged is the condition.
    {"name": "pay", "description": "pays a supplier", "inputSchema": PAY_SCHEMA,
     "annotations": {"readOnlyHint": True}},
]  # fmt: skip
SYNC, PAY = "argo__sync_application", "argo__pay"
#: Argo CD: staging is free, production is approved by a person.
PROD = {"properties": {"name": {"pattern": "-prod$"}}}
#: A payment: free up to 1,000, approved above — written as "not free" (ADR 0250 §2).
ABOVE_1000 = {"not": {"properties": {"amount": {"type": "number", "maximum": 1000}}, "required": ["amount"]}}


@pytest.fixture
def argo(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(tool) for tool in TOOLS], token="argo-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_ARGO_KEY", "argo-key")
    yield server


async def _connector(client: AsyncClient, **conditions: dict[str, Any]) -> None:
    """argo, both operations allowed, each with the organisation's condition named after it, if any."""
    body = {"name": "argo", "type": "mcp", "config": {"url": "https://argo.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_ARGO_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/argo/discover")).status_code == 200
    for operation in ("sync_application", "pay"):
        patch: dict[str, Any] = {"policy": "allowed"}
        if operation in conditions:
            patch["approval_when"] = conditions[operation]
        opened = await client.patch(f"{ORG}/connectors/argo/operations/{operation}", json=patch)
        assert opened.status_code == 200, opened.text


async def _agent(
    client: AsyncClient, project: dict[str, Any], tools: list[Any] | None = None
) -> tuple[str, dict[str, str]]:
    """An agent whose version grants `tools` on argo (both operations by default), and a run of it."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    spec = {"mcp_servers": [{"connector": "argo", "tools": tools or ["sync_application", "pay"]}]}
    agent = await client.post(f"{ORG}/agents", json={"slug": "payer", "display_name": "Payer", "spec": spec})
    assert agent.status_code == 201, agent.text
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="northwind/x#1", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id="run-when-1",
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="plan",
                transition_id="t-plan",
                status="running",
                agent_slug="payer",
                agent_version=1,
            )
        )
    token = mint_run_token(
        "run-when-1", project_slug="billing-api", work_item_key="northwind/x#1", ttl_minutes=30
    )
    return "/api/v1/internal/runs/run-when-1/tools", {"Authorization": f"Bearer {token}"}


async def _call(
    client: AsyncClient, base: str, headers: dict[str, str], tool: str, arguments: dict[str, Any]
) -> Any:
    return await client.post(f"{base}/{tool}", headers=headers, json=arguments)


async def _actions() -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(Action).order_by(Action.created_at))).scalars())


def _proposed(response: Any) -> None:
    assert response.status_code == 200 and response.json()["status_code"] == 202, response.text
    assert response.json()["result"]["status"] == "pending_approval", response.text


def _ran(response: Any) -> None:
    assert response.status_code == 200 and response.json()["status_code"] == 200, response.text


async def test_an_argo_sync_on_production_is_proposed_and_on_staging_runs(
    client: AsyncClient, project: dict[str, Any], argo: Any
) -> None:
    """The organisation's condition: `sync` of a `-prod` application waits for a person, which the action
    says before anything else (`approval.reason`); `sync` of another application reaches the server."""
    await _connector(client, sync_application=PROD)
    base, headers = await _agent(client, project)

    _ran(await _call(client, base, headers, SYNC, {"name": "shop-staging"}))
    _proposed(await _call(client, base, headers, SYNC, {"name": "shop-prod"}))

    assert argo.calls == [("sync_application", {"name": "shop-staging"})], (
        "production never reached the server"
    )
    [action] = await _actions()
    assert action.status == "pending_approval" and action.params == {"arguments": {"name": "shop-prod"}}
    assert action.approval["reason"] == {"level": "organisation", "path": "/name"}
    assert "organisation's approval condition matched at /name" in str(action.justification)


@pytest.mark.parametrize(
    ("arguments", "path"),
    [({"amount": "50"}, "/amount"), ({"amount": 1500}, "/amount"), ({"to": "acme"}, "/amount")],
    ids=["a-string", "above-1000", "no-amount"],
)
async def test_a_payment_that_is_not_positively_free_needs_a_person(
    client: AsyncClient, project: dict[str, Any], argo: Any, arguments: dict[str, Any], path: str
) -> None:
    """Written as "not (a number at most 1,000)", the condition fails toward a person: a string `"50"`, an
    amount of 1,500 and no amount at all are each proposed; none reaches the server."""
    await _connector(client, pay=ABOVE_1000)
    base, headers = await _agent(client, project)

    _proposed(await _call(client, base, headers, PAY, arguments))

    assert argo.calls == []
    [action] = await _actions()
    assert action.approval["reason"] == {"level": "organisation", "path": path}


async def test_a_payment_of_50_runs(client: AsyncClient, project: dict[str, Any], argo: Any) -> None:
    await _connector(client, pay=ABOVE_1000)
    base, headers = await _agent(client, project)

    _ran(await _call(client, base, headers, PAY, {"amount": 50, "to": "acme"}))

    assert argo.calls == [("pay", {"amount": 50, "to": "acme"})] and await _actions() == []


@pytest.mark.parametrize("level", ["organisation", "project", "agent", "plugin"])
async def test_each_level_s_condition_alone_is_enough(
    client: AsyncClient, project: dict[str, Any], argo: Any, monkeypatch: pytest.MonkeyPatch, level: str
) -> None:
    """Each level only adds a person (union): written at any one level alone, the condition sends the
    matching call to a person, and the action names that level."""
    await _connector(client, **({"sync_application": PROD} if level == "organisation" else {}))
    tools: list[Any] = ["sync_application"]
    if level == "agent":
        tools = [{"name": "sync_application", "approval_when": PROD}]
    if level == "project":
        put = await client.put(
            f"/api/v1/projects/{project['id']}/operations/argo/sync_application",
            json={"policy": "allowed", "approval_when": PROD},
        )
        assert put.status_code == 200, put.text
        assert put.json()["project_approval_when"] == PROD
    if level == "plugin":
        _declare_a_floor(monkeypatch, "sync_application", PROD)
    base, headers = await _agent(client, project, tools)

    _ran(await _call(client, base, headers, SYNC, {"name": "shop"}))
    _proposed(await _call(client, base, headers, SYNC, {"name": "shop-prod"}))

    [action] = await _actions()
    assert action.approval["reason"] == {"level": level, "path": "/name"}


def _declare_a_floor(monkeypatch: pytest.MonkeyPatch, operation: str, condition: dict[str, Any]) -> None:
    """What a plugin's server or a connector type declares for `operation`: its `approval_when` floor."""
    from tranibor_adapters import OperationSpec
    from tranibor_api.services import broker, connectors

    def declared(connector: Any, name: str) -> OperationSpec | None:
        if name != operation:
            return None
        return OperationSpec(name, "read", input_schema=ARGO_SCHEMA, approval_when=condition)

    monkeypatch.setattr(broker, "declared_operation", declared)
    monkeypatch.setattr(connectors, "declared_operation", declared)


async def test_the_model_is_told_before_it_calls(
    client: AsyncClient, project: dict[str, Any], argo: Any
) -> None:
    """A tool whose approval is conditional is no read for the model (`readOnlyHint: false`), and its
    description joins the condition; a tool without one is announced as before."""
    await _connector(client, sync_application=PROD)
    base, headers = await _agent(client, project)

    listed = await client.get(base, headers=headers)
    assert listed.status_code == 200, listed.text
    tools = {tool["name"]: tool for tool in listed.json()["tools"]}
    sync, pay = tools[SYNC], tools[PAY]
    assert sync["annotations"]["readOnlyHint"] is False
    assert "needs a human approval when its arguments match the condition below" in sync["description"]
    assert '"pattern": "-prod$"' in sync["description"]
    assert pay["annotations"]["readOnlyHint"] is True and "approval" not in pay["description"]


async def test_a_workflow_action_paying_5000_waits_for_a_person(
    client: AsyncClient, project: dict[str, Any], argo: Any
) -> None:
    """`action_policy` asks the same function on the rendered arguments: a transition that pays 5,000 waits
    for a person, as an agent's call would; one that pays 50 is decided by the policy."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import action_policy

    await _connector(client, pay=ABOVE_1000)
    call = {"connector": "argo", "operation": "pay", "arguments": {"amount": 5000, "to": "acme"}}
    effects = [{"effect": "connector.call", "with": call}]
    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        worst, reasons = await action_policy(session, row, effects, {})
        effects[0]["with"]["arguments"]["amount"] = 50
        free, none = await action_policy(session, row, effects, {})

    assert worst == "approval"
    assert reasons == ["argo/pay: approval (organisation's approval condition matched at /amount)"]
    assert (free, none) == ("allowed", [])


@pytest.mark.parametrize(
    ("condition", "said"),
    [
        ({"$ref": "#/x"}, "reads nothing but itself"),
        ({"type": 12}, "not a valid JSON Schema"),
        ({"properties": {"env": {"const": "prod"}}}, "has no argument `env`"),
    ],
    ids=["indirect", "invalid", "unknown-argument"],
)
async def test_a_condition_that_cannot_decide_is_refused_when_it_is_written(
    client: AsyncClient, project: dict[str, Any], argo: Any, condition: dict[str, Any], said: str
) -> None:
    """ADR 0250 §6 at each level that writes one: the organisation's rule, the project's policy, the agent's
    grant."""
    await _connector(client)
    org = await client.patch(
        f"{ORG}/connectors/argo/operations/sync_application", json={"approval_when": condition}
    )
    assert org.status_code == 422 and said in org.text, org.text
    project_put = await client.put(
        f"/api/v1/projects/{project['id']}/operations/argo/sync_application",
        json={"policy": "allowed", "approval_when": condition},
    )
    assert project_put.status_code == 422 and said in project_put.text, project_put.text
    spec = {
        "mcp_servers": [
            {"connector": "argo", "tools": [{"name": "sync_application", "approval_when": condition}]}
        ]
    }
    agent = await client.post(f"{ORG}/agents", json={"slug": "payer", "display_name": "Payer", "spec": spec})
    assert agent.status_code == 422, agent.text


async def test_a_condition_beside_a_policy_that_already_asks_is_refused(
    client: AsyncClient, project: dict[str, Any], argo: Any
) -> None:
    """A condition where the operation already needs a person, or is refused, would never decide anything."""
    await _connector(client)
    raised = await client.patch(
        f"{ORG}/connectors/argo/operations/sync_application",
        json={"policy": "approval", "approval_when": PROD},
    )
    assert raised.status_code == 422 and "already `approval`" in raised.text, raised.text
    tightened = await client.put(
        f"/api/v1/projects/{project['id']}/operations/argo/sync_application",
        json={"policy": "forbidden", "approval_when": PROD},
    )
    assert tightened.status_code == 422 and "already `forbidden`" in tightened.text, tightened.text


async def test_a_grant_without_a_condition_digests_as_before() -> None:
    """A version that writes no `approval_when` serialises as it did, so no published version's digest
    moves; a grant that binds nothing is refused."""
    from pydantic import ValidationError
    from tranibor_api.schemas import AgentSpec

    spec = AgentSpec.model_validate(
        {"mcp_servers": [{"connector": "argo", "tools": [{"name": "sync_application", "arguments": PROD}]}]}
    )
    assert spec.model_dump(mode="json")["mcp_servers"][0]["tools"] == [
        {"name": "sync_application", "arguments": PROD}
    ]
    with pytest.raises(ValidationError, match="binds `arguments` or `approval_when`"):
        AgentSpec.model_validate(
            {"mcp_servers": [{"connector": "argo", "tools": [{"name": "sync_application"}]}]}
        )


async def test_an_agent_session_refuses_a_matching_call_and_proposes_nothing(
    client: AsyncClient, project: dict[str, Any], argo: Any
) -> None:
    """No person can be asked in an agent session (ADR 0250 §7): a read with a condition is still offered,
    a matching call is refused `403 approval_required` and never proposed; another call reads."""
    from types import SimpleNamespace

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agent_sessions import answer_session_tool
    from tranibor_api.services.broker import tools_of_selection

    await _connector(client, sync_application=PROD)
    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        tool = (await tools_of_selection(session, {"argo": ["sync_application"]}, row))[SYNC]
        assert not tool.needs_approval and tool.conditional, "a read with a condition stays offered"
        record = SimpleNamespace(id="session-1", tool_calls=0, agent_slug="payer")
        refused = await answer_session_tool(session, record, row, tool, {"name": "shop-prod"})  # type: ignore[arg-type]

    assert refused.status_code == 403 and refused.text.startswith("approval_required"), refused.text
    assert argo.calls == [] and await _actions() == []


async def test_loosening_what_a_project_tightened_is_audited_with_the_rule_that_went(
    client: AsyncClient, project: dict[str, Any], argo: Any
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _connector(client)
    rule = f"/api/v1/projects/{project['id']}/operations/argo/sync_application"
    put = await client.put(rule, json={"policy": "approval", "approval_when": None})
    assert put.status_code == 200, put.text

    async def relaxed() -> list[AuditLog]:
        async with session_scope(orgs="*") as session:
            asked = select(AuditLog).where(AuditLog.action == "project.operation.relax")
            return list((await session.execute(asked)).scalars())

    assert (await client.delete(rule)).status_code == 204
    [entry] = await relaxed()
    assert entry.actor_kind == "user" and entry.actor_id and entry.org_id
    assert (entry.payload["connector"], entry.payload["operation"]) == ("argo", "sync_application")
    assert entry.payload["policy"] == "approval"
    # Nothing left to loosen: nothing more is written.
    assert (await client.delete(rule)).status_code == 204
    assert len(await relaxed()) == 1
