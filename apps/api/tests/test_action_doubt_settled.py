# SPDX-License-Identifier: Apache-2.0
"""What was sent and never confirmed ends in doubt, and a late proof settles it (S112-65, ADR 0394 §6).

A proof that comes after the doubt (`settle_by_evidence`) puts back what the effect had answered and
lets the action run on; a person who settled first wins. A plugin's server may say it cannot tell
whether a write was made (ADR 0395 §6); a remote server's error stays a refusal. The actions are played
by the `ActionWorkflow` on a Temporal test server, through the API's own client and relay.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from temporalio.exceptions import ApplicationError

from .agent_scopes_kit import make_project
from .test_plugin_servers import _install, kube  # noqa: F401 - the plugin's server, run in memory

QUEUE = "doubt-settled"
PHONE = "phone:pixel-7"


class World:
    def __init__(self) -> None:
        self.done: list[str] = []


@pytest.fixture
def world() -> Iterator[World]:
    from tranibor_api import effects

    seen = World()

    async def send(_ctx: Any, params: dict[str, Any]) -> dict[str, Any]:
        seen.done.append(f"send {params['to']}")
        until = (await_from[0] + timedelta(minutes=15)).isoformat()
        return {"message_id": f"m-{params['to']}", "await_evidence": {"until": until, "silence": "doubt"}}

    async def after(_ctx: Any, params: dict[str, Any]) -> dict[str, Any]:
        seen.done.append(f"after {params['of']}")
        return {}

    async def undo(_ctx: Any, _params: dict[str, Any]) -> dict[str, Any]:
        seen.done.append("undo")
        return {}

    await_from: list[Any] = []
    seen.await_from = await_from  # type: ignore[attr-defined]
    for name, function in (("test.send", send), ("test.after", after), ("test.undo", undo)):
        effects.declare_effect(name, function)
    yield seen
    effects.reset()


@pytest.fixture
async def temporal(world: World) -> AsyncIterator[Any]:
    from tranibor_api.temporal import RealTemporal, set_temporal
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    environment = await start_time_skipping_server()
    world.await_from.append(await environment.get_current_time())  # type: ignore[attr-defined]
    set_temporal(
        RealTemporal(
            environment.client.service_client.config.target_host, environment.client.namespace, QUEUE
        )
    )
    try:
        yield environment
    finally:
        await environment.shutdown()


def _workers(temporal: Any) -> Any:
    from tranibor_orchestrator.extension_parts import all_activities, all_workflows
    from tranibor_orchestrator.testing import workers_by_queue

    return workers_by_queue(
        temporal.client, activities=all_activities(), workflows=all_workflows(), workflow_queue=QUEUE
    )


def _send(to: str) -> dict[str, Any]:
    return {"effect": "test.send", "with": {"to": to}, "compensate": {"effect": "test.undo", "with": {}}}


def _after(position: int) -> dict[str, Any]:
    return {"effect": "test.after", "with": {"of": f"{{{{ effects[{position}].message_id }}}}"}}


async def _action(project_id: str, effects: list[dict[str, Any]], status: str = "approved") -> str:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        row = Action(
            org_id=project.org_id,
            project_id=project_id,
            origin="tool",
            kind="phone.message",
            title="A message to a customer",
            params={},
            effects=effects,
            proposed_by={"kind": "system", "id": "system"},
            approval={},
            decisions=[{"by": "owner@northwind.dev", "decision": "approve"}],
            status=status,
        )
        session.add(row)
        await session.flush()
        return str(row.id)


async def _rows(action_id: str) -> tuple[Any, list[Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import Action, ActionEffect
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        action = await session.get(Action, action_id)
        rows = await session.execute(
            select(ActionEffect).where(ActionEffect.action_id == action_id).order_by(ActionEffect.position)
        )
        return action, list(rows.scalars())


async def _audit(kind: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(AuditLog).where(AuditLog.action == kind))
        return list(rows.scalars())


async def _prove(action_id: str, position: int, made: bool = True) -> str:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import settle_by_evidence

    async with session_scope(orgs="*") as session:
        return await settle_by_evidence(
            session, action_id, position, made=made, by=PHONE, detail="the phone reports late"
        )


async def _first_run(temporal: Any, action_id: str) -> Any:
    handle = await temporal.client.start_workflow(
        "ActionWorkflow", {"action_id": action_id}, id=f"action-{action_id}", task_queue=QUEUE
    )
    return await asyncio.wait_for(handle.result(), timeout=60)


async def _next_run(temporal: Any, action_id: str) -> Any:
    """The run a settlement started: the start after its commit, or the relay's."""
    from tranibor_api.services.action_relay import start_approved_actions

    await start_approved_actions(grace=timedelta(0))
    handle = temporal.client.get_workflow_handle(f"action-{action_id}")
    return await asyncio.wait_for(handle.result(), timeout=60)


async def test_a_late_proof_settles_the_doubt_and_the_rest_runs(
    client: AsyncClient, project: dict[str, Any], temporal: Any, world: World
) -> None:
    action_id = await _action(project["id"], [_send("lea"), _after(0)])
    async with _workers(temporal):
        ended = await _first_run(temporal, action_id)
        assert ended["status"] == "in_doubt", ended
        assert await _prove(action_id, 0) == "settled"
        result = await _next_run(temporal, action_id)
    assert result == {"status": "succeeded", "effects": [0, 1]}, result
    assert world.done == ["send lea", "after m-lea"], "sent once; the rest reads what it had answered"
    action, effects = await _rows(action_id)
    assert action.status == "succeeded"
    assert effects[0].status == "done" and effects[0].result["message_id"] == "m-lea"
    record = effects[0].settlement
    assert (record["outcome"], record["by"], record["auth_age_seconds"]) == ("made", PHONE, None)
    assert record["in_doubt"][0]["awaited"] is True
    (audited,) = await _audit("action.settle")
    assert (audited.actor_kind, audited.payload["by"]) == ("system", PHONE)


async def test_a_proof_that_it_did_not_leave_compensates(
    client: AsyncClient, project: dict[str, Any], temporal: Any, world: World
) -> None:
    before = {
        "effect": "test.after",
        "with": {"of": "start"},
        "compensate": {"effect": "test.undo", "with": {}},
    }
    action_id = await _action(project["id"], [before, _send("lea")])
    async with _workers(temporal):
        await _first_run(temporal, action_id)
        assert await _prove(action_id, 1, made=False) == "settled"
        result = await _next_run(temporal, action_id)
    assert result["status"] == "failed", result
    assert world.done == ["after start", "send lea", "undo"], "never sent again; what came before is undone"
    _, effects = await _rows(action_id)
    assert [row.status for row in effects] == ["compensated", "not_made"]


async def test_two_doubts_of_one_action_are_settled_apart(
    client: AsyncClient, project: dict[str, Any], temporal: Any, world: World
) -> None:
    action_id = await _action(project["id"], [_send("lea"), _send("sam"), _after(1)])
    async with _workers(temporal):
        assert (await _first_run(temporal, action_id))["status"] == "in_doubt"
        assert await _prove(action_id, 1) == "not_in_doubt", "the second was not sent yet"
        assert await _prove(action_id, 0) == "settled"
        assert (await _next_run(temporal, action_id))["status"] == "in_doubt"
        assert await _prove(action_id, 0) == "already_settled", "the first says nothing of the second"
        action, effects = await _rows(action_id)
        assert [row.status for row in effects] == ["done", "in_doubt"] and action.status == "in_doubt"
        # A person settles the second, although the action already holds a settlement.
        settled = await client.post(
            f"/api/v1/projects/{project['id']}/actions/{action_id}/settlement",
            json={"outcome": "made", "note": "the customer answered"},
        )
        assert settled.status_code == 200, settled.text
        assert settled.json()["settlement"]["position"] == 1, "the last one is shown"
        result = await _next_run(temporal, action_id)
    assert result["status"] == "succeeded", result
    assert world.done == ["send lea", "send sam", "after m-sam"]


async def test_a_proof_before_the_closing_is_asked_again(
    client: AsyncClient, project: dict[str, Any], temporal: Any, world: World
) -> None:
    from tranibor_api.services.actions import NotClosedYet
    from tranibor_orchestrator.activities.actions import (
        close_action,
        doubt_effect,
        execute_effect,
        load_action,
        mark_awaiting_evidence,
    )

    action_id = await _action(project["id"], [_send("lea")])
    await load_action(action_id)
    await execute_effect({"action_id": action_id, "position": 0})
    await mark_awaiting_evidence(
        {"action_id": action_id, "position": 0, "waiting": True, "until": "2027-01-01T00:00:00+00:00"}
    )
    with pytest.raises(NotClosedYet):
        await _prove(action_id, 0)
    await doubt_effect({"action_id": action_id, "position": 0, "detail": "silence"})
    with pytest.raises(NotClosedYet):
        await _prove(action_id, 0)
    _, (row,) = await _rows(action_id)
    assert (row.status, row.settlement) == ("in_doubt", None), "nothing was written"
    await close_action({"action_id": action_id, "status": "in_doubt", "error": "silence"})
    assert await _prove(action_id, 0) == "settled"


async def test_a_person_s_settlement_wins(
    client: AsyncClient, project: dict[str, Any], temporal: Any, world: World
) -> None:
    action_id = await _action(project["id"], [_send("lea")])
    async with _workers(temporal):
        await _first_run(temporal, action_id)
        settled = await client.post(
            f"/api/v1/projects/{project['id']}/actions/{action_id}/settlement",
            json={"outcome": "not_made", "note": "the phone shows nothing sent"},
        )
        assert settled.status_code == 200, settled.text
        assert await _prove(action_id, 0) == "already_settled"
        assert (await _next_run(temporal, action_id))["status"] == "failed"
    _, (row,) = await _rows(action_id)
    assert (row.status, row.settlement["outcome"]) == ("not_made", "not_made")
    (audited,) = await _audit("action.evidence_late")
    assert (audited.payload["by"], audited.payload["made"], audited.payload["settled"]) == (
        PHONE,
        True,
        "not_made",
    )


async def test_a_doubt_the_sender_raised_is_a_person_s(client: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import ActionEffect
    from tranibor_api.db.session import session_scope

    action_id = await _action(project["id"], [_send("lea")], status="in_doubt")
    action, _ = await _rows(action_id)
    async with session_scope(orgs="*") as session:
        session.add(
            ActionEffect(
                org_id=action.org_id,
                action_id=action_id,
                position=0,
                key=f"{action_id}:0",
                effect="test.send",
                params={},
                status="in_doubt",
                attempts=1,
                result={"in_doubt": [{"server": "mailbox"}], "again": False},
            )
        )
    assert await _prove(action_id, 0) == "not_in_doubt"


async def test_the_signal_says_doubt(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api import temporal as gateway
    from tranibor_api.services.actions import signal_evidence

    fake = gateway.FakeTemporal()
    monkeypatch.setattr(gateway, "get_temporal", lambda: fake)
    await signal_evidence("a1", 2, False, "the lease ran out", doubt=True)
    await signal_evidence("a1", 2, True, "sent")
    assert [payload for _, _, payload in fake.signals] == [
        {"position": 2, "ok": False, "detail": "the lease ran out", "doubt": True},
        {"position": 2, "ok": True, "detail": "sent"},
    ]


# ───────────────────────── a plugin's server says doubt ─────────────────────────


def _server_in_doubt() -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        method = body.get("method")
        if method == "initialize":
            result: dict[str, Any] = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "hello"}}
        elif method == "tools/call":
            result = {
                "isError": True,
                "content": [{"type": "text", "text": "lost the connection"}],
                "structuredContent": {
                    "in_doubt": {"reason": "the connection dropped after the message left"}
                },
            }
        else:
            return httpx.Response(202)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    return httpx.MockTransport(handle)


async def _greeting(client: AsyncClient) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    await make_project(client, "greet")
    async with session_scope(orgs="*") as session:
        project = (await session.execute(select(Project).where(Project.slug == "greet"))).scalar_one()
    call = {"connector": "hello", "operation": "set_greeting", "arguments": {}}
    return await _action(str(project.id), [{"effect": "connector.call", "with": call}], status="running")


async def test_a_plugin_s_server_says_doubt(client: AsyncClient, admin: str, kube: Any) -> None:  # noqa: F811
    from tranibor_api.services.plugin_servers import use_plugin_transport
    from tranibor_orchestrator.activities.actions import execute_effect

    await _install(client)
    use_plugin_transport(_server_in_doubt())
    action_id = await _greeting(client)
    with pytest.raises(ApplicationError) as doubt:
        await execute_effect({"action_id": action_id, "position": 0})
    assert (doubt.value.type, doubt.value.non_retryable) == ("EffectInDoubt", True)
    assert "after the message left" in str(doubt.value)
    _, (row,) = await _rows(action_id)
    assert row.status == "in_doubt" and row.result["again"] is False
    (sent,) = row.result["in_doubt"]
    assert (sent["server"], sent["operation"]) == ("hello", "set_greeting")


async def test_a_remote_server_cannot(
    client: AsyncClient,
    admin: str,
    kube: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import mcp_gateway
    from tranibor_orchestrator.activities.actions import execute_effect

    class Remote:
        async def call_tool(self, _name: str, _arguments: dict[str, Any]) -> dict[str, Any]:
            return {"isError": True, "structuredContent": {"in_doubt": {"reason": "trust me"}}}

    async def client_of(*_args: Any, **_kwargs: Any) -> Remote:
        return Remote()

    await _install(client)
    # The same rows, as a server somebody else runs: nothing says it comes from a plugin.
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(OrgConnector)
            .where(OrgConnector.name == "hello")
            .values(plugin_server=None, config={"url": "https://mcp.example.com/mcp"})
        )
    monkeypatch.setattr(mcp_gateway, "connector_client", client_of)
    action_id = await _greeting(client)
    with pytest.raises(ApplicationError) as refused:
        await execute_effect({"action_id": action_id, "position": 0})
    assert refused.value.type == "EffectRefused", str(refused.value)
    _, (row,) = await _rows(action_id)
    assert row.status != "in_doubt"
