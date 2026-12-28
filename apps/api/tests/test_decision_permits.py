# SPDX-License-Identifier: Apache-2.0
"""The policy `after_person` (ADR 0391 point 7, S112-66): a person's decision on a step releases the one
transition action that follows it, once; everything else waits for an approval.

The interpreter's side, which way into a step leaves a permit behind, is in
`apps/orchestrator/tests/test_decision_permits_interpreter.py`.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.oauth_provider import FakeOAuthProvider

from .conftest import SUITE_ON_POSTGRES
from .kits.connected_accounts import (  # noqa: F401 - fixtures imported for their use here
    _consent,
    _consent_config,
    provider,
    sealed_store,
)
from .kits.user_exchange import source  # noqa: F401 - fixture

ORG = "/api/v1/orgs/northwind"
DECIDER = "po@northwind.dev"
ARGUMENTS = {"upn": "{{ params.upn }}", "display_name": "{{ params.name }}"}
CALL = {"connector": "entra-acme", "operation": "create_user", "arguments": ARGUMENTS}
FORM = {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}}
SEND = {
    "kind": "account.create",
    "title": "The account of {{ fields.upn }}",
    "params": {"upn": "{{ fields.upn }}", "name": "{{ fields.name }}"},
    "effects": [{"effect": "connector.call", "with": CALL}],
}
RETRY = {"to": "send", "max_attempts": 3, "escalate_to": "stuck"}
FLOW: dict[str, Any] = {
    "apiVersion": "tranibor/v1",
    "kind": "Workflow",
    "metadata": {
        "name": "outreach",
        "version": 1,
        "inputs": {"type": "object", "properties": {"upn": {"type": "string"}, "name": {"type": "string"}}},
    },
    "initial": "draft",
    "actors": {"owner": {"type": "human", "group": "reception"}, "platform": {"type": "system"}},
    "states": {
        "draft": {"display": "Draft", "kind": "wait"},
        "send": {"display": "To send", "kind": "wait"},
        "other": {"display": "Other", "kind": "wait"},
        "stuck": {"display": "Stuck", "kind": "wait"},
        "done": {"display": "Done", "terminal": True},
    },
    "transitions": [
        {
            "id": "t-approve",
            "from": "draft",
            "to": "send",
            "by": "owner",
            "task": {"title": "Read it", "form": FORM},
        },
        {"id": "t-aside", "from": "draft", "to": "other", "by": "owner"},
        {"id": "t-send", "from": "send", "to": "done", "by": "platform", "action": SEND, "on_fail": RETRY},
        {"id": "t-other", "from": "other", "to": "done", "by": "platform", "action": SEND, "on_fail": RETRY},
    ],
}
WHY = "No person decided right before this step"


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.entra import FakeEntra

    fake = FakeEntra()
    monkeypatch.setattr(tranibor_adapters, "FAKE_ENTRA", fake)
    monkeypatch.setenv("CONNECTOR_ENTRA_CLIENT_SECRET", "connector-secret")
    yield fake


async def _directory(client: AsyncClient) -> None:
    body = {"name": "entra-acme", "type": "entra", "config": {"tenant_id": "acme", "client_id": "tranibor"},
            "secret_refs": {"client_secret": "env:CONNECTOR_ENTRA_CLIENT_SECRET"}}  # fmt: skip
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text


async def _policy(client: AsyncClient, policy: str, **more: Any) -> None:
    changed = await client.patch(
        f"{ORG}/connectors/entra-acme/operations/create_user", json={"policy": policy, **more}
    )
    assert changed.status_code == 200, changed.text


async def _scene(client: AsyncClient, pid: str, policy: str = "after_person") -> tuple[str, str]:
    """The directory under `policy`, the workflow, a work item at its draft and the request it waits on."""
    import json

    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _directory(client)
    await _policy(client, policy)
    published = await client.put(
        f"/api/v1/projects/{pid}/workflows/outreach", json={"yaml": json.dumps(FLOW)}
    )
    assert published.status_code == 200, published.text
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "Lea", "workflow": "outreach", "fields": {"upn": "lea@acme.test", "name": "Lea"}},
    )
    assert created.status_code == 201, created.text
    item_id = str(created.json()["id"])
    async with session_scope() as session:
        row = HumanRequest(
            work_item_id=item_id,
            project_id=pid,
            transition_id="t-approve",
            kind="task",
            payload={"form": FORM},
            requested_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        return item_id, str(row.id)


async def _decide(client: AsyncClient, item_id: str, request_id: str, **body: Any) -> None:
    sent = {"kind": "complete", "request_id": request_id, "values": {"name": "Lea Martin"}, **body}
    decided = await client.post(f"/api/v1/work-items/{item_id}/decisions", json=sent)
    assert decided.status_code == 202, decided.text


async def _propose(
    pid: str,
    item_id: str,
    request_id: str | None,
    *,
    transition: str = "t-send",
    attempt: int = 1,
    **spec: Any,
) -> dict[str, Any]:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition

    async with session_scope() as session:
        project, item = await session.get(Project, pid), await session.get(WorkItem, item_id)
        assert project is not None and item is not None
        action = await propose_for_transition(
            session,
            project,
            item,
            {**SEND, **spec},
            transition=transition,
            attempt=attempt,
            workflow_id="wi-x",
            decided_by_request=request_id,
        )
        return {"id": action.id, "status": action.status, "decisions": action.decisions,
                "justification": action.justification}  # fmt: skip


async def _play(action_id: str) -> None:
    """The call as the `ActionWorkflow` delivers it."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect, render

    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        project = await session.get(Project, action.project_id)
        assert project is not None
        spec = action.effects[0]
        ctx = EffectContext(session, action, project, spec=spec)
        await effect("connector.call")(ctx, render(spec["with"], {"params": action.params, "effects": []}))


async def _refused_at_delivery(action_id: str, said: str) -> None:
    from tranibor_api.effects import EffectRefused

    with pytest.raises(EffectRefused, match=said):
        await _play(action_id)


async def _project(pid: str) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(Project, pid)


def _waits(action: dict[str, Any]) -> None:
    assert (action["status"], action["decisions"]) == ("pending_approval", []), action
    assert action["justification"].startswith(WHY)


# ───────────── everything but a transition's action ─────────────


async def test_an_agent_and_ask_wait_as_before(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    """The broker computes its own policy and asks `== "approval"`: `after_person` read there as anything
    else would let every agent send."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tools_of_selection
    from tranibor_api.services.connectors import policy_for_call, policy_for_project

    pid = project["id"]
    await _directory(client)
    await _policy(client, "after_person")
    row = await _project(pid)
    async with session_scope() as session:
        tools = await tools_of_selection(session, {"entra-acme": ["create_user"]}, row)
        assert tools["entra-acme__create_user"].needs_approval is True
        call = ("entra-acme", "create_user")
        assert await policy_for_project(session, row, *call) == "approval"
        assert await policy_for_project(session, row, *call, by_transition=True) == "after_person"
        assert await policy_for_call(session, row, *call, {"upn": "x"}) == ("approval", None)
        assert (await policy_for_call(session, row, *call, {"upn": "x"}, by_transition=True))[0] == (
            "after_person"
        )
    literal = {"connector": "entra-acme", "operation": "create_user",
               "arguments": {"upn": "lea@acme.test", "display_name": "Lea"}}  # fmt: skip
    proposed = await client.post(
        f"/api/v1/projects/{pid}/actions",
        json={"kind": "x", "title": "x", "effects": [{"effect": "connector.call", "with": literal}]},
    )
    assert proposed.status_code == 201 and proposed.json()["status"] == "pending_approval", proposed.text
    await _refused_at_delivery(proposed.json()["id"], "not approved")
    assert graph.accounts == {}


async def test_an_assistant_s_read_under_it_is_closed_as_one_under_approval(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_reach import closed_operations

    await _directory(client)
    await _policy(client, "after_person")
    async with session_scope() as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "entra-acme"))
        ).scalar_one()
        tool = {"access": "read", "operations": ["create_user"]}
        assert await closed_operations(session, connector, tool) == {"create_user": "under approval"}


async def test_an_effect_a_plugin_declares_after_person(client: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api import effects
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import action_policy

    async def send(_ctx: Any, _params: dict[str, Any]) -> dict[str, Any]:
        return {}

    effects.declare_effect("test.outbox", send, policy="after_person")
    try:
        row = await _project(project["id"])
        async with session_scope() as session:
            spec = [{"effect": "test.outbox"}]
            assert (await action_policy(session, row, spec, {}))[0] == "approval"
            assert (await action_policy(session, row, spec, {}, by_transition=True))[0] == "after_person"
    finally:
        effects.reset()


# ───────────── the permit ─────────────


async def test_a_decision_lets_one_action_leave(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    from tranibor_api.db.models import AuditLog, Event, HumanRequest
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)

    action = await _propose(pid, item_id, request_id)

    assert action["status"] == "approved", action
    (decision,) = action["decisions"]
    assert decision["by"] == "admin@northwind.dev" and decision["decision"] == "approve"
    assert decision["permit"] == {"request_id": request_id, "step": "t-approve"} and decision["at"]
    await _play(action["id"])
    assert [a["displayName"] for a in graph.accounts.values()] == ["Lea Martin"]
    async with session_scope() as session:
        request = await session.get(HumanRequest, request_id)
        assert request is not None and request.spent_by == action["id"]
        assert request.decided_at is not None
        audit = (
            await session.execute(select(AuditLog).where(AuditLog.action == "action.decide"))
        ).scalar_one()
        assert (audit.target_id, audit.actor_kind, audit.payload["request_id"]) == (
            action["id"],
            "user",
            request_id,
        )
        assert audit.actor_id
        event = (
            await session.execute(
                select(Event).where(Event.subject == action["id"], Event.type.contains("decided"))
            )
        ).scalar_one()
        assert event.payload["by"] == "admin@northwind.dev"

    # Another action of the same decision: the permit is spent.
    _waits(await _propose(pid, item_id, request_id, attempt=2))
    # The same action asked again (a replayed activity) is found, not decided twice.
    assert (await _propose(pid, item_id, request_id))["id"] == action["id"]


async def test_a_replayed_activity_finds_its_own_permit(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.decision_permits import take

    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)
    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        first = await take(session, item, request_id, "t-send", "a-1")
        assert first is not None and first.step == "t-approve"
        assert await take(session, item, request_id, "t-send", "a-1") == first
        assert await take(session, item, request_id, "t-send", "a-2") is None


async def test_a_permit_is_not_another_item_s_nor_another_step_s(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)
    other = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={
            "title": "Bob",
            "workflow": "outreach",
            "fields": {"upn": "bob@acme.test", "name": "Lea Martin"},
        },
    )
    assert other.status_code == 201, other.text
    _waits(await _propose(pid, str(other.json()["id"]), request_id))
    _waits(await _propose(pid, item_id, request_id, transition="t-other"))
    _waits(await _propose(pid, item_id, request_id, transition="t-nowhere", attempt=2))
    _waits(await _propose(pid, item_id, "no-such-request", attempt=3))
    _waits(await _propose(pid, item_id, None, attempt=4))
    assert (await _propose(pid, item_id, request_id, attempt=5))["status"] == "approved"


async def test_a_field_changed_after_the_decision_asks_again(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)
    changed = await client.patch(f"/api/v1/work-items/{item_id}", json={"fields": {"name": "Somebody Else"}})
    assert changed.status_code == 200, changed.text
    _waits(await _propose(pid, item_id, request_id))


@pytest.mark.parametrize(
    ("change", "spoils"),
    [
        ({"decision": {"approved": False}}, "a send-back"),
        ({"decision": {"in_session": None}}, "a token's decision"),
        ({"decision": {"outputs": {"message": 1}}}, "an output that changed"),
        ({"decision": {"values": {"name": "Lea"}}}, "another value"),
        ({"decision": {"transition_id": "t-send"}}, "a step no person takes"),
        ({"decided_by": "the platform"}, "nobody"),
        ({"decided_at": None}, "not decided"),
        ({"kind": "question"}, "an answer"),
    ],
)
async def test_what_is_not_a_person_s_approval_of_this_releases_nothing(
    client: AsyncClient, project: dict[str, Any], graph: Any, change: dict[str, Any], spoils: str
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)
    async with session_scope() as session:
        row = await session.get(HumanRequest, request_id)
        assert row is not None
        for key, value in change.items():
            setattr(row, key, {**(row.decision or {}), **value} if key == "decision" else value)
    _waits(await _propose(pid, item_id, request_id))
    assert graph.accounts == {}, spoils


async def test_a_token_s_decision_releases_nothing(
    client: AsyncClient, project: dict[str, Any], graph: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deployment may let a token decide a step (`post_decision`): no token releases a write."""
    from tranibor_api.config import reset_settings_cache

    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    token = await client.post("/api/v1/me/tokens", json={"name": "bot"})
    assert token.status_code == 201, token.text
    monkeypatch.setenv("TRANIBOR_LEGACY_DECISION_ROUTES", "post_decision")
    reset_settings_cache()
    client.cookies.clear()
    client.headers["authorization"] = f"Bearer {token.json()['token']}"
    await _decide(client, item_id, request_id)
    _waits(await _propose(pid, item_id, request_id))


async def test_what_raises_the_policy_raises_it_still(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    """An approval condition that matches, a transition that asks its own validation."""
    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)
    demanded = {"approval": {"approvers": [{"role": "project_owner", "min": 1}]}}
    own = await _propose(pid, item_id, request_id, **demanded)
    assert (own["status"], own["decisions"]) == ("pending_approval", [])
    assert not (own["justification"] or "").startswith(WHY)
    condition = {"properties": {"display_name": {"pattern": "Martin"}}, "required": ["display_name"]}
    await _policy(client, "after_person", approval_when=condition)
    matched = await _propose(pid, item_id, request_id, attempt=2)
    assert (matched["status"], matched["decisions"]) == ("pending_approval", [])


async def _person_only_server(client: AsyncClient, provider: FakeOAuthProvider) -> None:
    """A supplier that answers a person only, discovered with an account that is then disconnected."""
    config = _consent_config() | {"identity_modes": ["user_consent"]}
    created = await client.post(
        f"{ORG}/connectors", json={"name": "fournisseur", "type": "mcp", "config": config}
    )
    assert created.status_code == 201, created.text
    await _consent(client, provider, [])
    assert (await client.post(f"{ORG}/connectors/fournisseur/discover")).status_code == 200
    gone = await client.delete("/api/v1/me/connected-accounts/fournisseur", params={"org": "northwind"})
    assert gone.status_code in {200, 204}, gone.text


async def test_a_server_that_answers_a_person_only_still_asks(
    client: AsyncClient,
    project: dict[str, Any],
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    """The call would be made AS the decider (ADR 0385): they read the action first."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import action_policy

    await _person_only_server(client, provider)
    changed = await client.patch(
        f"{ORG}/connectors/fournisseur/operations/suivi_commande", json={"policy": "after_person"}
    )
    assert changed.status_code == 200, changed.text
    row = await _project(project["id"])
    call = {"connector": "fournisseur", "operation": "suivi_commande", "arguments": {"numero": "42"}}
    async with session_scope() as session:
        effects = [{"effect": "connector.call", "with": call}]
        worst, (reason,) = await action_policy(session, row, effects, {}, by_transition=True)
    assert worst == "approval" and "called as the person who approves" in reason


# ───────────── at the delivery ─────────────


@pytest.mark.parametrize("born", ["by the policy", "waiting, then forced"])
async def test_with_no_permit_nothing_leaves_at_the_delivery(
    client: AsyncClient, project: dict[str, Any], graph: Any, born: str
) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item_id, _ = await _scene(client, pid, policy="allowed")
    if born == "by the policy":
        action = await _propose(pid, item_id, None)
        assert action["decisions"][0]["by"] == "policy"
        await _policy(client, "after_person")  # tightened while the action was on its way
    else:
        await _policy(client, "after_person")
        action = await _propose(pid, item_id, None)
        async with session_scope() as session:
            row = await session.get(Action, action["id"])
            assert row is not None
            row.status = "approved"
    await _refused_at_delivery(action["id"], "needs an approval")
    assert graph.accounts == {}


@pytest.mark.parametrize("tightened", ["approval", "forbidden", "a condition"])
async def test_a_permit_does_not_outlive_a_tightened_rule(
    client: AsyncClient, project: dict[str, Any], graph: Any, tightened: str
) -> None:
    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)
    action = await _propose(pid, item_id, request_id)
    assert action["status"] == "approved"
    if tightened == "a condition":
        condition = {"properties": {"display_name": {"pattern": "Martin"}}, "required": ["display_name"]}
        await _policy(client, "after_person", approval_when=condition)
    else:
        await _policy(client, tightened)
    await _refused_at_delivery(action["id"], "needs a person who reads|forbidden")
    assert graph.accounts == {}


async def test_a_person_s_approval_of_the_action_releases_it_as_before(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    pid = project["id"]
    item_id, _ = await _scene(client, pid)
    action = await _propose(pid, item_id, None)
    _waits(action)
    approved = await client.post(
        f"/api/v1/projects/{pid}/actions/{action['id']}/decision", json={"decision": "approve"}
    )
    assert approved.status_code == 200, approved.text
    await _play(action["id"])
    assert len(graph.accounts) == 1


# ───────────── who may choose it ─────────────


async def test_a_project_only_tightens_it(client: AsyncClient, project: dict[str, Any], graph: Any) -> None:
    pid = project["id"]
    await _directory(client)
    await _policy(client, "after_person")
    address = f"/api/v1/projects/{pid}/operations/entra-acme/create_user"
    loosened = await client.put(address, json={"policy": "allowed"})
    assert loosened.status_code == 422, loosened.text
    tightened = await client.put(address, json={"policy": "approval"})
    assert tightened.status_code == 200 and tightened.json()["effective_policy"] == "approval"
    await _policy(client, "approval")
    back = await client.put(address, json={"policy": "after_person"})
    assert back.status_code == 422, back.text


async def test_an_organisation_that_never_sets_it_sees_no_change(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    pid = project["id"]
    item_id, request_id = await _scene(client, pid, policy="approval")
    await _decide(client, item_id, request_id)
    held = await _propose(pid, item_id, request_id)
    assert (held["status"], held["decisions"], held["justification"]) == ("pending_approval", [], None)
    await _policy(client, "allowed")
    free = await _propose(pid, item_id, request_id, attempt=2)
    assert free["status"] == "approved" and free["decisions"][0]["by"] == "policy"
    await _play(free["id"])
    assert len(graph.accounts) == 1


def test_the_outpost_s_statement_is_asked_of_it_too() -> None:
    from tranibor_adapters import POLICIES
    from tranibor_api.services.outpost_writes import OPEN

    assert POLICIES == ("allowed", "after_person", "approval", "forbidden")
    assert set(OPEN) == set(POLICIES) - {"forbidden"}


@pytest.mark.skipif(not SUITE_ON_POSTGRES, reason="row locks are PostgreSQL's")
async def test_two_proposals_at_once_spend_one_permit(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.decision_permits import take

    pid = project["id"]
    item_id, request_id = await _scene(client, pid)
    await _decide(client, item_id, request_id)
    read = asyncio.Event()

    async def second() -> Any:
        async with session_scope() as session:
            item = await session.get(WorkItem, item_id)
            assert item is not None
            read.set()
            return await take(session, item, request_id, "t-send", "a-2")

    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        assert await take(session, item, request_id, "t-send", "a-1") is not None
        other = asyncio.create_task(second())
        await read.wait()
        await asyncio.sleep(0.5)
        assert not other.done(), "it waits for the first to commit"
    assert await other is None
