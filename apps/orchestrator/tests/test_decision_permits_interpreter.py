# SPDX-License-Identifier: Apache-2.0
"""Which way into a step leaves a permit behind (ADR 0391 point 7, S112-66).

One write (`activate_badge`, under `after_person`) proposed from the state `send`, entered in every way a
work item enters a state. A person's decision, just accepted, releases it; after any other way the
connector receives nothing and the action waits for an approval.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from tranibor_testkit.orchestrator import ON_POSTGRES

from .conftest import Fixture, stage_result
from .test_dated_action import _actions, _iso, _wait_for

pytestmark = pytest.mark.asyncio

WHY = "No person decided right before this step"
FORM = {"type": "object", "required": ["badge_uid"], "properties": {"badge_uid": {"type": "string"}}}
TASK = {"title": "Read what will leave", "form": FORM}
#: What the person types; the item carries the same before the step, so no case waits on a missing field.
TYPED = {"kind": "complete", "values": {"badge_uid": "04A1"}}


@pytest.fixture
def readers(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The fake badge readers: what they hold is what left the platform."""
    import tranibor_adapters
    from tranibor_adapters.fakes.hr import FakeBadges

    fake = FakeBadges(expected_key="cle-des-readers")
    monkeypatch.setitem(tranibor_adapters.FAUX_METIER, "access_control", fake)
    monkeypatch.setenv("CONNECTOR_TEST_READERS_KEY", "cle-des-readers")
    yield fake


def _send(not_before: str | None = None, to: str = "send", attempts: int = 1) -> dict[str, Any]:
    action = {
        "kind": "badge.activate",
        "title": "Activate the badge {{ fields.badge_uid }}",
        "params": {"uid": "{{ fields.badge_uid }}", "bearer": "{{ fields.upn }}"},
        "effects": [
            {
                "effect": "connector.call",
                "with": {
                    "connector": "badges",
                    "operation": "activate_badge",
                    "arguments": {"uid": "{{ params.uid }}", "holder": "{{ params.bearer }}"},
                },
            }
        ],
        **({"not_before": not_before} if not_before else {}),
    }
    return {
        "id": "t-send",
        "from": "send",
        "to": "done",
        "by": "platform",
        "action": action,
        "on_fail": {"to": to, "max_attempts": attempts, "escalate_to": "to_review"},
    }


def _read(source: str = "draft", to: str = "send", **more: Any) -> dict[str, Any]:
    return {"id": "t-read", "from": source, "to": to, "by": "reception", "task": TASK, **more}


#: A second choice at the draft, never taken: it only makes `send` reachable for the validator.
ASIDE = {"id": "t-aside", "from": "draft", "to": "send", "by": "reception"}


def _flow(*transitions: dict[str, Any], initial: str = "draft", **more: Any) -> dict[str, Any]:
    """A workflow with just the states its transitions name."""
    used = {initial}
    for t in transitions:
        used |= {t["from"], t["to"], t.get("on_reject"), t.get("on_fail", {}).get("escalate_to")}
        used |= {t.get("on_fail", {}).get("to")}
    used |= set(more.get("defaults", {}).get("from_any_agent_state", {}).values())
    states: dict[str, Any] = {}
    for name in sorted(n for n in used if n):
        states[name] = (
            {"display": name, "terminal": True} if name == "done" else {"display": name, "kind": "wait"}
        )
        if name in {"parked", "send"}:
            states[name]["tracker"] = {"status": name.title()}
    return {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {
            "name": "mailing",
            "version": 1,
            "inputs": {
                "type": "object",
                "properties": {
                    "upn": {"type": "string"},
                    "badge_uid": {"type": "string"},
                    "send_at": {"type": "string", "format": "date-time"},
                },
            },
        },
        "initial": initial,
        "actors": {
            "reception": {"type": "human", "group": "reception"},
            "platform": {"type": "system"},
            **(
                {"writer": {"type": "agent", "role": "refine", "model": "profile:standard"}}
                if any(t["by"] == "writer" for t in transitions)
                else {}
            ),
        },
        "states": states,
        "transitions": list(transitions),
        **more,
    }


async def _set_up(setup: Fixture, document: dict[str, Any], **fields: Any) -> None:
    from tranibor_adapters import spec_of
    from tranibor_api.db.models import ConnectorOperation, OrgConnector, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.temporal import interpreter_id

    spec = spec_of("access_control", "demo")
    assert spec is not None
    activate = next(o for o in spec.operations if o.name == "activate_badge")
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        connector = OrgConnector(
            org_id=project.org_id,
            name="badges",
            kind="access_control",
            type="demo",
            config={},
            secret_refs={"api_key": "env:CONNECTOR_TEST_READERS_KEY"},
        )
        session.add(connector)
        await session.flush()
        session.add(
            ConnectorOperation(
                org_id=project.org_id,
                connector_id=connector.id,
                name="activate_badge",
                access="write",
                policy="after_person",
                groups=[],
                input_schema=activate.input_schema,
            )
        )
        session.add(User(email="reception@northwind.dev", display_name="Reception"))
        definition = await publish_workflow(session, SYSTEM, project, json.dumps(document))
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id, item.state = definition.id, document["initial"]
        item.fields = {"upn": "lea@acme.test", "badge_uid": "04A1", **fields}
        item.temporal_wf_id = interpreter_id("northwind", setup.project_slug, setup.tracker_key)


async def _start(env: Any, setup: Fixture, **more: Any) -> Any:
    from tranibor_api.temporal import interpreter_id

    return await env.client.start_workflow(
        "WorkflowInterpreter",
        {
            "project_id": setup.project_id,
            "project_slug": setup.project_slug,
            "work_item_id": setup.work_item_id,
            "tracker_key": setup.tracker_key,
            **more,
        },
        id=interpreter_id("northwind", setup.project_slug, setup.tracker_key),
        task_queue="test",
    )


async def _decide(setup: Fixture, handle: Any, **body: Any) -> None:
    """The decision as the console's route takes it (`human_decisions.decide`), then its signal, sent once
    the transaction is committed."""
    from sqlalchemy import select
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal, Role
    from tranibor_api.schemas import DecisionRequest
    from tranibor_api.services.human_decisions import decide
    from tranibor_api.temporal import FakeTemporal, get_temporal, set_temporal

    status = await _wait_for(handle, lambda s: s.get("pending_request"), "a person is asked")
    before, kept = get_temporal(), FakeTemporal()
    set_temporal(kept)
    try:
        async with session_scope() as session:
            project = await session.get(Project, setup.project_id)
            item = await session.get(WorkItem, setup.work_item_id)
            user = (
                await session.execute(select(User).where(User.email == "reception@northwind.dev"))
            ).scalar_one()
            assert project is not None and item is not None
            person = Principal(
                user_id=user.id,
                email=user.email,
                org_roles={"northwind": Role.ORG_ADMIN},
                groups=["reception"],
                credential="cookie",
                authenticated_at=int(time.time()),
            )
            request = DecisionRequest(request_id=status["pending_request"], **body)
            await decide(session, person, item, project, "northwind", request, settings=get_settings())
    finally:
        set_temporal(before)
    ((_, name, payload),) = [s for s in kept.signals if s[1] == "human_decision"]
    await handle.signal(name, payload)


async def _the_action(setup: Fixture, handle: Any, count: int = 1) -> list[Any]:
    for _ in range(600):
        found = sorted(await _actions(setup), key=lambda a: a.created_at)
        if len(found) >= count:
            return found
        await asyncio.sleep(0.05)
    raise AssertionError(f"no action number {count}: {await handle.query('status')}")


def _waits(action: Any, badges: Any) -> None:
    assert (action.status, action.decisions) == ("pending_approval", []), (action.status, action.decisions)
    assert action.justification.startswith(WHY), action.justification
    assert badges.badges == {}, "the connector received nothing"


def _left(result: dict[str, Any], badges: Any) -> None:
    assert result["state"] == "done", result
    assert list(badges.badges) == ["04A1"]


# ───────────── a decision, just accepted ─────────────


@pytest.mark.parametrize("asked", ["a task", "an approval"])
async def test_a_decision_lets_one_action_leave(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any, asked: str
) -> None:
    read = (
        _read() if asked == "a task" else {"id": "t-read", "from": "draft", "to": "send", "by": "reception"}
    )
    await _set_up(setup, _flow(read, _send()))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **(TYPED if asked == "a task" else {"kind": "approve"}))
        _left(await handle.result(), readers)
    (action,) = await _actions(setup)
    assert action.decisions[0]["by"] == "reception@northwind.dev"
    assert action.decisions[0]["permit"]["step"] == "t-read"


async def test_a_renewed_history_keeps_it(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any
) -> None:
    """`continue_as_new` between the decision and the step: the permit's id is carried."""
    await _set_up(setup, _flow(_read(), _send()))
    async with worker_factory():
        handle = await _start(temporal_env, setup, history_threshold=1)
        first = handle.first_execution_run_id
        await _decide(setup, handle, **TYPED)
        _left(await handle.result(), readers)
        assert (await temporal_env.client.get_workflow_handle(handle.id).describe()).run_id != first


# ───────────── every other way into the step ─────────────


async def test_the_first_state_releases_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any
) -> None:
    await _set_up(setup, _flow(_send(), initial="send"))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")


async def test_a_refusal_releases_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any
) -> None:
    read = _read(to="done", on_reject="send")
    await _set_up(setup, _flow(read, _send()))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, kind="reject", reason="rewrite it")
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")


@pytest.mark.parametrize("way", ["on_timeout", "on_reject"])
async def test_silence_releases_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any, way: str
) -> None:
    if way == "on_timeout":
        read = _read(to="done", timeout_hours=2)
        document = _flow(read, ASIDE, _send(), defaults={"from_any_agent_state": {"on_timeout": "send"}})
    else:
        document = _flow(_read(to="done", timeout_hours=2, on_reject="send"), _send())
    await _set_up(setup, document)
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _wait_for(handle, lambda s: s.get("pending_request"), "a person is asked")
        await temporal_env.sleep(timedelta(hours=3))
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")


@pytest.mark.parametrize("between", ["a gate", "an agent"])
async def test_a_step_between_releases_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any, between: str
) -> None:
    step = {"id": "t-mid", "from": "mid", "to": "send", "by": "platform"}
    if between == "an agent":
        step = {**step, "by": "writer", "outputs": ["brief"]}
        setup.adapters.executor.handler = lambda _input: stage_result("done", outputs={"brief": "# B"})
    await _set_up(setup, _flow(_read(to="mid"), step, _send()))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **TYPED)
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")


async def test_an_escalation_releases_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any
) -> None:
    from tranibor_contracts import StageResult, StageStatus

    failed = StageResult(status=StageStatus.FAILED, reason="invalid_result", summary="nothing")
    setup.adapters.executor.handler = lambda _input: failed
    step = {
        "id": "t-mid",
        "from": "mid",
        "to": "done",
        "by": "writer",
        "outputs": ["brief"],
        "on_fail": {"to": "mid", "max_attempts": 1, "escalate_to": "send"},
    }
    await _set_up(setup, _flow(_read(to="mid"), step, _send()))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **TYPED)
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")


@pytest.mark.parametrize("back", ["in place", "through a gate"])
async def test_a_send_that_failed_asks_again(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    readers: Any,
    monkeypatch: pytest.MonkeyPatch,
    back: str,
) -> None:
    """The permit released the first send, which the readers refused: `on_fail` brings the work item back,
    and the second send waits."""
    monkeypatch.setenv("CONNECTOR_TEST_READERS_KEY", "not-the-readers-key")
    again = {"id": "t-again", "from": "mid", "to": "send", "by": "platform"}
    more = [again] if back == "through a gate" else []
    send = _send(to="mid" if more else "send", attempts=3)
    await _set_up(setup, _flow(_read(), send, *more))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **TYPED)
        first, second = await _the_action(setup, handle, count=2)
        assert first.status == "failed" and first.decisions[0]["permit"], (first.status, first.error)
        _waits(second, readers)
        await handle.terminate("test over")


@pytest.mark.parametrize("history", [{}, {"history_threshold": 1}], ids=["one history", "renewed"])
async def test_a_step_retried_in_place_has_no_permit(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    readers: Any,
    monkeypatch: pytest.MonkeyPatch,
    history: dict[str, int],
) -> None:
    """The proposal right after the decision is refused and the step retries where it stands: nothing is
    left of the decision, and a renewed history must not bring it back."""
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services import actions

    real, seen = actions.propose_for_transition, []

    async def once_refused(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs.get("decided_by_request"))
        if len(seen) == 1:
            raise EffectRefused("not now")
        return await real(*args, **kwargs)

    monkeypatch.setattr(actions, "propose_for_transition", once_refused)
    await _set_up(setup, _flow(_read(), _send(attempts=3)))
    async with worker_factory():
        handle = await _start(temporal_env, setup, **history)
        await _decide(setup, handle, **TYPED)
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")
    assert seen[0] and seen[1:] == [None], seen


async def _dated(setup: Fixture, temporal_env: Any, document: dict[str, Any]) -> None:
    now = await temporal_env.get_current_time()
    await _set_up(setup, document, send_at=_iso(now + timedelta(days=6)))


async def _waits_for_its_date(handle: Any, setup: Fixture) -> None:
    await _wait_for(
        handle, lambda s: s["state"] == "send" and s.get("waiting_until"), "it waits for its date"
    )
    assert await _actions(setup) == []


async def test_a_dated_send_keeps_its_permit_while_it_waits(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any
) -> None:
    """The control of the two tests that follow: the same wait, and nothing moves the work item."""
    await _dated(setup, temporal_env, _flow(_read(), _send("fields.send_at - 1d")))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **TYPED)
        await _waits_for_its_date(handle, setup)
        await temporal_env.sleep(timedelta(days=6))
        _left(await handle.result(), readers)


@pytest.mark.parametrize("interruption", ["migrated to another workflow", "the interpreter started again"])
async def test_a_work_item_moved_under_the_decision_releases_nothing(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    readers: Any,
    interruption: str,
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow

    document = _flow(_read(), _send("fields.send_at - 1d"))
    await _dated(setup, temporal_env, document)
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **TYPED)
        await _waits_for_its_date(handle, setup)
        if interruption == "the interpreter started again":
            await handle.terminate("restart")
            handle = await _start(temporal_env, setup)
        else:
            other = {**document, "metadata": {**document["metadata"], "version": 2}}
            async with session_scope() as session:
                project = await session.get(Project, setup.project_id)
                assert project is not None
                definition = await publish_workflow(session, SYSTEM, project, json.dumps(other))
                target, moved = definition.id, definition.json_doc
            await handle.signal(
                "control",
                {"action": "migrate", "workflow_def_id": target, "workflow": moved, "by": "a@northwind.dev"},
            )
        await _waits_for_its_date(handle, setup)
        await temporal_env.sleep(timedelta(days=6))
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")


async def test_an_event_that_moves_the_work_item_releases_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any
) -> None:
    """Moved by hand on the tracker: a state with no outgoing transition, reached by a person's decision,
    then left by the board's event."""
    await _set_up(setup, _flow(_read(to="parked"), ASIDE, _send()))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **TYPED)
        await _wait_for(handle, lambda s: s["state"] == "parked", "parked")
        await handle.signal("inbound", {"type": "tracker.item.moved", "payload": {"to_status": "Send"}})
        _waits((await _the_action(setup, handle))[0], readers)
        await handle.terminate("test over")


async def test_a_second_send_after_one_decision_waits(
    setup: Fixture, temporal_env: Any, worker_factory: Any, readers: Any
) -> None:
    second = {
        **_send(),
        "id": "t-send-2",
        "from": "mid",
        "on_fail": {"to": "mid", "max_attempts": 1, "escalate_to": "to_review"},
    }
    first = {**_send(), "to": "mid"}
    await _set_up(setup, _flow(_read(), first, second))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        await _decide(setup, handle, **TYPED)
        one, two = await _the_action(setup, handle, count=2)
        assert one.decisions[0]["permit"] and (two.status, two.decisions) == ("pending_approval", [])
        assert two.justification.startswith(WHY)
        await handle.terminate("test over")


# ───────────── the row the API writes and the interpreter closes ─────────────


@pytest.mark.skipif(not ON_POSTGRES, reason="row locks are PostgreSQL's")
async def test_closing_a_request_never_writes_over_a_decision_being_committed(setup: Fixture) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities.tracker import close_human_request

    async with session_scope() as session:
        row = HumanRequest(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-read",
            kind="approval",
            payload={},
            requested_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        request_id = row.id
    async with session_scope() as session:
        held = await session.get(HumanRequest, request_id)
        assert held is not None
        held.decided_at, held.decided_by = utcnow(), "reception@northwind.dev"
        held.decision = {"approved": True, "in_session": True}
        await session.flush()
        closing = asyncio.create_task(
            close_human_request({"request_id": request_id, "decision": {"approved": True}})
        )
        await asyncio.sleep(0.5)
        assert not closing.done()
    await closing
    async with session_scope() as session:
        after = await session.get(HumanRequest, request_id)
        assert after is not None and after.decision == {"approved": True, "in_session": True}
