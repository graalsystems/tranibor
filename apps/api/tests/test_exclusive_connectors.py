"""A connector instance reserved to one project (S112-04, ADR 0393): no other project, assistant or person
reaches it by any way in, and two projects whose workflows say one name reach two instances.

The instances of the broker's tests are remote `mcp` connectors on one fake server, told apart by the token
each sends; a plugin's server is used where its creation is what is tested."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi

from .agent_scopes_kit import add_member, as_user, make_project
from .catalogue_kit import project_only
from .kits.assistant_install import _bind, _install, _plugin, offline  # noqa: F401
from .kits.plugin_instances import INSTANCES, _connector, kube  # noqa: F401
from .kits.plugin_instances import _install as _install_hello

ORG = "/api/v1/orgs/northwind"
ADMIN = "admin@northwind.dev"
TOOLS: list[dict[str, Any]] = [
    {"name": "search_news", "description": "read", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
    {"name": "get_article", "description": "read", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
]  # fmt: skip


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(t) for t in TOOLS], accepts=lambda _bearer: True)
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    yield server


async def _declare(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """A remote `mcp` connector, discovered, its operations open; its token is its own name."""
    await as_user(client, ADMIN)
    variable = f"CONNECTOR_{name.upper().replace('-', '_')}_TEST"
    monkeypatch.setenv(variable, f"token-of-{name}")
    body = {"name": name, "type": "mcp", "config": {"url": f"https://{name}.test/mcp"},
            "secret_refs": {"token": f"env:{variable}"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/{name}/discover")).status_code == 200
    for tool in TOOLS:
        opened = await client.patch(
            f"{ORG}/connectors/{name}/operations/{tool['name']}", json={"policy": "allowed"}
        )
        assert opened.status_code == 200, opened.text


async def _reserve(name: str, project: dict[str, Any], serves_as: str | None = None) -> None:
    """What `createPluginServerInstance` writes for a reserved instance."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == name))).scalar_one()
        row.exclusive_project_id, row.serves_as = project["id"], serves_as
        row.availability = "selected_projects"


async def _agent(client: AsyncClient, connector: str) -> None:
    await as_user(client, ADMIN)
    spec = {"mcp_servers": [{"connector": connector, "tools": ["*"]}]}
    created = await client.post(
        f"{ORG}/agents", json={"slug": "caller", "display_name": "Caller", "spec": spec}
    )
    assert created.status_code == 201, created.text


async def _run(project: dict[str, Any]) -> tuple[str, dict[str, str]]:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    run_id, key = f"run-{project['slug']}", f"northwind/{project['slug']}#1"
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key=key, title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(id=run_id, work_item_id=item.id, project_id=project["id"], stage_role="plan",
                transition_id="t-plan", status="running", agent_slug="caller", agent_version=1)
        )  # fmt: skip
    token = mint_run_token(run_id, project_slug=project["slug"], work_item_key=key, ttl_minutes=30)
    return f"/api/v1/internal/runs/{run_id}/tools", {"Authorization": f"Bearer {token}"}


async def _tools(client: AsyncClient, run: tuple[str, dict[str, str]]) -> list[str]:
    listed = await client.get(run[0], headers=run[1])
    assert listed.status_code == 200, listed.text
    return sorted(t["name"] for t in listed.json()["tools"] if t["name"] != "web_fetch")


async def _call(client: AsyncClient, run: tuple[str, dict[str, str]], tool: str) -> Any:
    return await client.post(f"{run[0]}/{tool}", headers=run[1], json={})


def _tokens(server: Any) -> list[str]:
    """The bearer of every `tools/call` the fake server received."""
    return [h["authorization"].removeprefix("Bearer ") for m, h, _ in server.received if m == "tools/call"]


async def _workflow_call(project: dict[str, Any], connector: str) -> Any:
    """A workflow's `connector.call`, as the `ActionWorkflow` plays it."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, call_of_operation

    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        action = Action(
            org_id=row.org_id, project_id=row.id, kind="x", title="x", params={}, effects=[],
            status="approved", proposed_by={"kind": "agent", "id": "caller"}, justification="x",
            origin="workflow",
        )  # fmt: skip
        session.add(action)
        await session.flush()
        return await call_of_operation(EffectContext(session, action, row), connector, "search_news", {})


async def test_a_reserved_connector_serves_no_other_project(
    client: AsyncClient, project: dict[str, Any], vendor: Any, offline: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    from tranibor_api.effects import EffectRefused

    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "acme-news")
    await _reserve("acme-news", other)
    await _agent(client, "acme-news")
    run = await _run(project)

    # 1. the listing of tools
    assert await _tools(client, run) == []
    # 2. an agent's call
    assert (await _call(client, run, "acme-news__search_news")).status_code == 404
    # 3. a workflow's `connector.call`
    with pytest.raises(EffectRefused):
        await _workflow_call(project, "acme-news")
    # 4. an assistant's binding, by the organisation's administrator
    await _plugin(client)
    assert (await _install(client)).status_code == 201
    bound = await _bind(client, "news", "acme-news")
    assert bound.status_code == 409 and bound.json()["code"] == "connector_exclusive", bound.text
    # 5. Ask
    offered = await client.put(f"{ORG}/ask/connectors/acme-news")
    assert offered.status_code == 409 and offered.json()["code"] == "connector_exclusive", offered.text
    listed = (await client.get(f"{ORG}/ask/connectors")).json()["items"]
    assert "acme-news" not in [c["name"] for c in listed]
    assert vendor.calls == []


async def test_neither_all_projects_nor_a_lift_opens_a_reserved_connector(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`serves` is asked first: a row that says `all_projects`, a binding's `bound` name and the
    read Ask makes all come after it."""
    from tranibor_api.db.models import OrgConnector, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tools_of_selection
    from tranibor_api.services.connectors import policy_for_project, why_forbidden

    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "acme-news")
    await _reserve("acme-news", other)
    async with session_scope() as session:
        row = (await session.execute(select(OrgConnector))).scalar_one()
        row.availability = "all_projects"
    async with session_scope() as session:
        here = await session.get(Project, project["id"])
        assert here is not None
        selection = {"acme-news": ["*"]}
        assert await tools_of_selection(session, selection, here, bound=frozenset(selection)) == {}
        assert await tools_of_selection(session, selection, here) == {}
        assert await policy_for_project(session, here, "acme-news", "search_news") == "forbidden"
        assert await policy_for_project(session, here, "acme-news", "search_news", as_ask=True) == "forbidden"
        why = await why_forbidden(session, here, "acme-news", "search_news")
        assert why is not None and "organisation has no connector" in why
        # Its own project reaches it by its agents, and no person or assistant does, even from there.
        there = await session.get(Project, other["id"])
        assert there is not None
        assert await tools_of_selection(session, selection, there, bound=frozenset(selection)) == {}
        assert len(await tools_of_selection(session, selection, there)) == 2


async def test_two_projects_call_one_name_and_reach_two_mailboxes(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = await make_project(client, "checkout")
    for name in ("mailbox", "acme-mail", "globex-mail"):
        await _declare(client, monkeypatch, name)
    await _reserve("acme-mail", project, "mailbox")
    await _reserve("globex-mail", other, "mailbox")
    await _agent(client, "mailbox")
    mine, theirs = await _run(project), await _run(other)

    for run in (mine, theirs):
        assert await _tools(client, run) == ["mailbox__get_article", "mailbox__search_news"]
        assert (await _call(client, run, "mailbox__search_news")).status_code == 200
    assert _tokens(vendor) == ["token-of-acme-mail", "token-of-globex-mail"]

    vendor.received.clear()
    await _workflow_call(project, "mailbox")
    await _workflow_call(other, "mailbox")
    assert _tokens(vendor) == ["token-of-acme-mail", "token-of-globex-mail"]

    # The project's own page of operations names them as its workflows do, and narrows the right one.
    operations = f"/api/v1/projects/{project['id']}/operations"
    assert {o["connector"] for o in (await client.get(operations)).json()["items"]} == {"mailbox"}
    narrowed = await client.put(f"{operations}/mailbox/search_news", json={"policy": "forbidden"})
    assert narrowed.status_code == 200, narrowed.text
    assert await _tools(client, mine) == ["mailbox__get_article"]
    assert await _tools(client, theirs) == ["mailbox__get_article", "mailbox__search_news"]
    assert (await client.delete(f"{operations}/mailbox/search_news")).status_code == 204
    assert await _tools(client, mine) == ["mailbox__get_article", "mailbox__search_news"]


async def test_a_reserved_connector_answers_to_its_own_name_too(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _declare(client, monkeypatch, "acme-mail")
    await _reserve("acme-mail", project, "mailbox")
    await _agent(client, "acme-mail")
    run = await _run(project)
    assert await _tools(client, run) == ["acme-mail__get_article", "acme-mail__search_news"]
    assert (await _call(client, run, "acme-mail__search_news")).status_code == 200
    await _workflow_call(project, "acme-mail")
    assert _tokens(vendor) == ["token-of-acme-mail"] * 2


async def test_a_reserved_connector_cannot_be_enabled_elsewhere_even_by_an_administrator(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "acme-mail")
    await _reserve("acme-mail", other)
    path = f"/api/v1/projects/{project['id']}/org-connectors/acme-mail/enablement"
    for refused in (await client.put(path), await client.delete(path)):
        assert refused.status_code == 409 and refused.json()["code"] == "connector_exclusive", refused.text
    for body in ({"availability": "all_projects"}, {"available_in_spaces": True}):
        widened = await client.patch(f"{ORG}/connectors/acme-mail", json=body)
        assert widened.status_code == 409, widened.text
    read = (await client.get(f"{ORG}/connectors/acme-mail")).json()
    assert read["exclusive_project"] == other["id"] and read["enabled_projects"] == []


async def test_a_reserved_connector_s_name_is_not_listed_to_another_project(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "acme-mail")
    await _reserve("acme-mail", other, "mailbox")
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    await _agent(client, "mailbox")
    run = await _run(project)
    assert await _tools(client, run) == []
    await as_user(client, ADMIN)
    assert [c["name"] for c in (await client.get(f"{ORG}/connectors")).json()["items"]] == ["acme-mail"]

    base = f"/api/v1/projects/{project['id']}"
    await add_member(client, "dev@northwind.dev", "contributor", "billing-api")
    await project_only(client, "dev@northwind.dev")
    for path in (f"{base}/org-connectors", f"{base}/operations"):
        answer = await client.get(path)
        assert answer.status_code == 200 and "acme-mail" not in answer.text, (path, answer.text)

    # A reader of the whole organisation with no role on the reserved, confidential project.
    async with session_scope() as session:
        row = await session.get(Project, other["id"])
        assert row is not None
        row.confidential = True
    await add_member(client, "reader@northwind.dev", "viewer")
    await as_user(client, "reader@northwind.dev")
    for answer in (
        await client.get(f"{ORG}/connectors"),
        await client.post(f"{ORG}/search", json={"q": "acme"}),
    ):
        path = answer.url.path
        assert answer.status_code == 200 and "acme-mail" not in answer.text, (path, answer.text)
    assert (await client.get(f"{ORG}/connectors/acme-mail")).status_code == 404

    await add_member(client, "reader@northwind.dev", "contributor", "checkout")
    await as_user(client, "reader@northwind.dev")
    assert (await client.get(f"{ORG}/connectors/acme-mail")).status_code == 200, "a role on its project"


async def test_a_second_instance_is_born_closed(
    client: AsyncClient, project: dict[str, Any], kube: FakeKubernetesApi
) -> None:
    await _install_hello(client)
    assert (await client.post(INSTANCES, json={"name": "hello-b"})).status_code == 201
    assert (await _connector("hello-b")).availability == "selected_projects"
    opened = await client.post(INSTANCES, json={"name": "hello-c", "availability": "all_projects"})
    assert opened.status_code == 201, opened.text
    assert (await _connector("hello-c")).availability == "all_projects"
    reserved = await client.post(
        INSTANCES, json={"name": "acme-hello", "exclusive_project": project["id"], "serves_as": "greeter"}
    )
    assert reserved.status_code == 201, reserved.text
    row = await _connector("acme-hello")
    assert (row.availability, row.exclusive_project_id, row.serves_as) == (
        "selected_projects", project["id"], "greeter",
    )  # fmt: skip


async def test_the_first_instance_keeps_its_default(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi
) -> None:
    await _install_hello(client)
    row = await _connector("hello")
    assert (row.availability, row.exclusive_project_id, row.serves_as) == ("all_projects", None, None)


async def test_what_a_reservation_may_not_be(
    client: AsyncClient, project: dict[str, Any], kube: FakeKubernetesApi
) -> None:
    await _install_hello(client)

    async def ask(**body: Any) -> Any:
        return await client.post(INSTANCES, json={"name": "new-one", **body})

    assert (await ask(serves_as="greeter")).status_code == 422
    assert (await ask(exclusive_project="nope")).status_code == 422
    assert (await ask(exclusive_project=project["id"], availability="all_projects")).status_code == 422
    first = await client.post(
        INSTANCES, json={"name": "acme-a", "exclusive_project": project["id"], "serves_as": "greeter"}
    )
    assert first.status_code == 201, first.text
    for body in (
        {"name": "acme-b", "serves_as": "greeter"},
        {"name": "acme-b", "serves_as": "acme-a"},
        {"name": "greeter"},
    ):
        clash = await client.post(INSTANCES, json={**body, "exclusive_project": project["id"]})
        assert clash.status_code == 409 and clash.json()["code"] == "connector_exclusive", clash.text


async def test_deleting_the_project_leaves_its_connector_closed(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "acme-mail")
    await _reserve("acme-mail", other)
    async with session_scope() as session:
        row = await session.get(Project, other["id"])
        assert row is not None
        await session.delete(row)
    read = (await client.get(f"{ORG}/connectors/acme-mail")).json()
    assert read["exclusive_project"] is None
    assert read["availability"] == "selected_projects" and read["enabled_projects"] == []
    await _agent(client, "acme-mail")
    assert await _tools(client, await _run(project)) == [], "open to nobody until an administrator opens it"
    enabled = await client.put(f"/api/v1/projects/{project['id']}/org-connectors/acme-mail/enablement")
    assert enabled.status_code == 200, enabled.text


async def test_who_turns_a_connector_on_is_the_organisation_s_choice(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _declare(client, monkeypatch, "shared")
    assert (
        await client.patch(f"{ORG}/connectors/shared", json={"availability": "selected_projects"})
    ).status_code == 200
    path = f"/api/v1/projects/{project['id']}/org-connectors/shared/enablement"
    await add_member(client, "owner@northwind.dev", "project_owner", "billing-api")
    await project_only(client, "owner@northwind.dev")
    assert (await client.put(path)).status_code == 200, "an organisation that sets nothing sees no change"
    assert (await client.delete(path)).status_code == 204
    assert (await client.patch(ORG, json={"connectors_enabling": "administrators"})).status_code == 403

    await as_user(client, ADMIN)
    changed = await client.patch(ORG, json={"connectors_enabling": "administrators"})
    assert changed.status_code == 200 and changed.json()["connectors_enabling"] == "administrators"
    await as_user(client, "owner@northwind.dev")
    refused = await client.put(path)
    assert refused.status_code == 403 and "administrator" in refused.text
    listed = (await client.get(f"/api/v1/projects/{project['id']}/org-connectors")).json()["items"]
    assert listed[0]["can_toggle"] is False
    await as_user(client, ADMIN)
    assert (await client.put(path)).status_code == 200
    back = await client.patch(ORG, json={"connectors_enabling": None})
    assert back.json()["connectors_enabling"] == "owners"


# ── a confirmed write leaves through the instance its tool was chosen from, and no other ──


async def _two_billings(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, project: dict[str, Any], *, reserve: bool = True
) -> None:
    """The organisation's `billing`, and `billing-dupont` reserved to the project, answering to `billing`;
    a person decides every call of either."""
    for name in ("billing", "billing-dupont"):
        await _declare(client, monkeypatch, name)
        for tool in TOOLS:
            await _policy(client, name, tool["name"], "approval")
    if reserve:
        await _reserve("billing-dupont", project, "billing")


async def _policy(client: AsyncClient, name: str, operation: str, policy: str) -> None:
    await as_user(client, ADMIN)
    patched = await client.patch(f"{ORG}/connectors/{name}/operations/{operation}", json={"policy": policy})
    assert patched.status_code == 200, patched.text


async def _propose_for_the_organisation(project: dict[str, Any]) -> str:
    """A write chosen for the organisation or a person in the project (Ask), proposed with its tool."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tool_action, tools_of_selection

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        tools = await tools_of_selection(session, {"billing": ["*"]}, row, organisational=True)
        action = await tool_action(
            session, row, tools["billing__search_news"], {}, action_id=None,
            proposed_by={"kind": "agent", "id": "agent:assistant"}, justification="asked",
        )  # fmt: skip
        return str(action.id)


async def _propose_by_the_agent(client: AsyncClient, project: dict[str, Any]) -> str:
    await _agent(client, "billing")
    run = await _run(project)
    asked = await _call(client, run, "billing__search_news")
    assert asked.json()["status_code"] == 202, asked.text
    return str(asked.json()["result"]["action"])


async def _approve(client: AsyncClient, project: dict[str, Any], action_id: str) -> None:
    """Approved by a second administrator: the first one owns the agent that proposes."""
    await as_user(client, ADMIN)
    await add_member(client, "approver@northwind.dev", "org_admin")
    await as_user(client, "approver@northwind.dev")
    decided = await client.post(
        f"/api/v1/projects/{project['id']}/actions/{action_id}/decision", json={"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "approved"


async def _deliver(action_id: str) -> None:
    from tranibor_orchestrator.activities.actions import execute_effect

    await execute_effect({"action_id": action_id, "position": 0})


async def _action(action_id: str) -> Any:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.get(Action, action_id)
        assert found is not None
        return found


async def _as_before_the_change(action_id: str) -> None:
    """A row proposed by a release before this one: its effects carry no instance."""
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(Action, action_id)
        assert row is not None
        row.effects = [{k: v for k, v in spec.items() if k != "instance"} for spec in row.effects]


async def test_a_write_confirmed_on_the_organisation_s_connector_leaves_through_it(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _two_billings(client, monkeypatch, project)
    action_id = await _propose_for_the_organisation(project)
    await _approve(client, project, action_id)
    await _deliver(action_id)
    assert _tokens(vendor) == ["token-of-billing"]


async def test_its_compensation_leaves_through_the_same_instance(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from tranibor_api.services import broker
    from tranibor_orchestrator.activities.actions import compensate_effect

    undo = SimpleNamespace(
        compensation={"operation": "get_article", "arguments": {}}, approval_when=None, human_approval=False
    )
    await _two_billings(client, monkeypatch, project)
    monkeypatch.setattr(broker, "declared_operation", lambda *_: undo)
    action_id = await _propose_for_the_organisation(project)
    await _approve(client, project, action_id)
    await _deliver(action_id)
    vendor.received.clear()
    undone = await compensate_effect({"action_id": action_id, "position": 0})
    assert undone["undone"], undone
    assert _tokens(vendor) == ["token-of-billing"]


async def test_an_agent_s_tool_in_the_project_reaches_the_reserved_instance(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _two_billings(client, monkeypatch, project)
    action_id = await _propose_by_the_agent(client, project)
    await _approve(client, project, action_id)
    await _deliver(action_id)
    assert _tokens(vendor) == ["token-of-billing-dupont"]


@pytest.mark.parametrize("forbidden", ["billing-dupont", "billing"])
async def test_the_policy_read_at_delivery_is_the_chosen_instance_s(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch, forbidden: str
) -> None:
    from temporalio.exceptions import ApplicationError

    await _two_billings(client, monkeypatch, project)
    action_id = await _propose_for_the_organisation(project)
    await _approve(client, project, action_id)
    await _policy(client, forbidden, "search_news", "forbidden")
    if forbidden == "billing":
        with pytest.raises(ApplicationError, match="forbidden"):
            await _deliver(action_id)
        assert _tokens(vendor) == []
    else:
        await _deliver(action_id)
        assert _tokens(vendor) == ["token-of-billing"]


async def test_the_accounts_asked_of_the_approver_are_the_chosen_instance_s(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import action_identity

    await _two_billings(client, monkeypatch, project)
    action = await _action(await _propose_for_the_organisation(project))
    monkeypatch.setattr(action_identity, "person_only", lambda _connector: True)
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        called = await action_identity.called_as_the_approver(
            session, row, action.effects, {}, origin=action.origin, proposed_by=action.proposed_by
        )
    assert [c.name for c in called.values()] == ["billing"]


async def test_a_deleted_and_recreated_instance_is_not_the_one_approved(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from temporalio.exceptions import ApplicationError

    await _two_billings(client, monkeypatch, project)
    action_id = await _propose_for_the_organisation(project)
    await _approve(client, project, action_id)
    assert (await client.delete(f"{ORG}/connectors/billing")).status_code == 204
    await _declare(client, monkeypatch, "billing")
    with pytest.raises(ApplicationError, match="no connector billing"):
        await _deliver(action_id)
    assert _tokens(vendor) == []


async def test_a_tool_s_action_proposed_before_keeps_the_instance_of_its_own_name(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No key on the row: a tool always wrote the instance's own name, so no `serves_as` takes it over."""
    await _two_billings(client, monkeypatch, project, reserve=False)
    action_id = await _propose_by_the_agent(client, project)
    await _as_before_the_change(action_id)
    await _approve(client, project, action_id)
    await _reserve("billing-dupont", project, "billing")
    await _deliver(action_id)
    assert _tokens(vendor) == ["token-of-billing"]


async def test_a_tool_s_action_proposed_before_does_not_reach_a_connector_reserved_since(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from temporalio.exceptions import ApplicationError

    other = await make_project(client, "checkout")
    await _two_billings(client, monkeypatch, project, reserve=False)
    action_id = await _propose_by_the_agent(client, project)
    await _as_before_the_change(action_id)
    await _approve(client, project, action_id)
    await _reserve("billing", other)
    with pytest.raises(ApplicationError, match="no connector billing"):
        await _deliver(action_id)
    assert _tokens(vendor) == []


def _written(connector: str, **extra: Any) -> dict[str, Any]:
    call = {"connector": connector, "operation": "search_news", "arguments": {}}
    return {"effect": "connector.call", "with": call | extra}


async def test_an_action_written_by_name_reads_the_project_s_name_and_no_hand_written_instance(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _two_billings(client, monkeypatch, project)
    organisation_s = (await _connector("billing")).id
    url = f"/api/v1/projects/{project['id']}/actions"

    async def propose(effect: dict[str, Any]) -> Any:
        await as_user(client, ADMIN)
        return await client.post(url, json={"kind": "x.y", "title": "T", "effects": [effect]})

    assert (await propose(_written("billing") | {"instance": organisation_s})).status_code == 422
    undoing = _written("billing") | {"instance": organisation_s}
    refused = await propose(_written("billing") | {"compensate": undoing})
    assert refused.status_code == 422 and "instance" in refused.text, refused.text

    await add_member(client, "dev@northwind.dev", "contributor")
    await as_user(client, "dev@northwind.dev")
    proposed = await client.post(
        url,
        json={"kind": "x.y", "title": "T", "effects": [_written("billing", instance=organisation_s)]},
    )
    assert proposed.status_code == 201, proposed.text
    assert "instance" not in proposed.json()["effects"][0]
    await _approve(client, project, proposed.json()["id"])
    await _deliver(proposed.json()["id"])
    assert _tokens(vendor) == ["token-of-billing-dupont"]


async def test_the_platform_s_own_calls_of_a_tool_s_action_reach_its_instance(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guarantee reads back what a tool's action did (`call_unattended`): the same instance."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext
    from tranibor_api.planned_effects import call_unattended

    await _two_billings(client, monkeypatch, project)
    action = await _action(await _propose_for_the_organisation(project))
    await _policy(client, "billing", "get_article", "allowed")
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        ctx = EffectContext(session, action, row, spec=action.effects[0])
        await call_unattended(ctx, "billing", "get_article", {})
    assert _tokens(vendor) == ["token-of-billing"]


async def test_a_gitops_provider_is_named_as_the_project_names_it(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan of `gitops.sync` offers no provider reserved to another project, and takes `serves_as`."""
    from tranibor_api.db.models import OrgConnector, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, EffectRefused
    from tranibor_software_delivery.gitops_sync import PROFILE, _provider_connector

    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "argo-dupont")
    await _declare(client, monkeypatch, "argo-globex")
    async with session_scope() as session:
        for found in (await session.execute(select(OrgConnector))).scalars():
            found.plugin_server = {"implements": [PROFILE]}
    await _reserve("argo-dupont", project, "argocd")
    await _reserve("argo-globex", other, "argocd")
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        ctx = EffectContext(session, None, row)  # type: ignore[arg-type]
        assert await _provider_connector(ctx, "argocd") == "argocd"
        with pytest.raises(EffectRefused) as refused:
            await _provider_connector(ctx, "nothing")
    assert "globex" not in str(refused.value), refused.value


async def test_a_call_approved_with_changes_is_checked_against_the_chosen_instance_s_tool(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.changed_arguments import _tool_of_run

    await _two_billings(client, monkeypatch, project)
    action = await _action(await _propose_by_the_agent(client, project))
    call, chosen = action.effects[0]["with"], action.effects[0]["instance"]
    assert chosen == (await _connector("billing-dupont")).id
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        tool = await _tool_of_run(session, row, action.run_id, call, chosen)
        assert tool.connector.id == chosen
        with pytest.raises(ApiError) as refused:
            await _tool_of_run(session, row, action.run_id, call, (await _connector("billing")).id)
    assert "no longer reaches" in refused.value.detail
