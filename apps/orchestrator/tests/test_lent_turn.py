"""`LentTurn` (S89-97, ADR 0307): a turn of a person's discussion is answered on the AI account they lent.

One pod of the platform is handed their token for its Secret alone, waited for until the turn is over, and
removed whatever happened; a turn it left without an answer is closed. Its history replays."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from temporalio import activity
from tranibor_core import lent_turn
from tranibor_orchestrator.activities import lent_account

from .conftest import Fixture
from .kits.lent_subscription import ADA_TOKEN, lend, lending, org_id, withdraw  # noqa: F401
from .test_placement import _scene

HISTORY = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories" / "lent-turn-S89-97.json"
WORKFLOW_ID = "lent-turn-d1-1"


async def _asked(setup: Fixture) -> tuple[str, dict[str, Any]]:
    """Ada lent her account and sent a message: her id, and the workflow's payload."""
    from tranibor_api.db.models import AgentSessionRecord, Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of
    from tranibor_core import utcnow

    ada = (await _scene(setup))["ada"]
    await lend(setup, ada, ADA_TOKEN)
    now = utcnow()
    async with session_scope() as session:
        org = await session.get(Organization, await org_id(setup))
        user = await session.get(User, ada)
        assert org is not None and user is not None
        # The owner of a space is a member of its organisation (ADR 0348 §3); the scene writes only the user.
        session.add(Membership(org_id=org.id, user_id=ada, role="contributor"))
        await session.flush()
        space = await space_of(session, org, user)
        account = {"provider": "anthropic", "model": "claude-sonnet-5-5", "effort": None, "guard": {}}
        record = AgentSessionRecord(
            org_id=org.id,
            project_id=space.id,
            user_id=ada,
            agent_slug="ask",
            agent_version=1,
            kind="conversation",
            status="open",
            model="platform/standard",
            messages=[],
            turns=1,
            turn_lease_until=now + timedelta(minutes=5),
            expires_at=now + timedelta(hours=1),
            context={"runner_turn": {"turn": 1, "message": "Hi", "at": now.isoformat(), "account": account}},
        )
        session.add(record)
        await session.flush()
        return ada, {"conversation_id": record.id, "number": 1, "project_id": space.id}


async def _outcome(conversation: str) -> dict[str, Any] | None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        result = record.context["runner_turn"].get("result")
        return None if result is None else dict(result["response"])


async def _answer(conversation: str) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.schemas.agent_sessions import AgentSessionTurnResult
    from tranibor_api.services.runner_turns import book_result

    async with session_scope() as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        await book_result(session, record, 1, AgentSessionTurnResult(status="answered", text="Hello"))


async def _serve(payload: dict[str, Any]) -> Any:
    """It heartbeats while it waits, which it can only do as an activity."""
    from temporalio.testing import ActivityEnvironment

    return await ActivityEnvironment().run(lent_account.serve_lent_turn, payload)


@pytest.mark.usefixtures("lending")
async def test_one_pod_is_handed_the_token_and_is_removed_as_soon_as_the_turn_is_over(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.security import verify_run_token
    from tranibor_core import ExecStatus

    _, payload = await _asked(setup)
    conversation = payload["conversation_id"]
    looks = 0

    async def still_running(_: Any) -> ExecStatus:
        """The pod never says it ended: the answer it posted is what ends the wait."""
        nonlocal looks
        looks += 1
        if looks == 2:
            await _answer(conversation)
        return ExecStatus(state="running")

    monkeypatch.setattr(setup.adapters.executor, "status", still_running)
    monkeypatch.setattr(lent_account, "FIRST_POLL_SECONDS", 0.01)
    said = await _serve(payload)

    run_id = f"turn-{conversation}-1"
    (spec,) = setup.adapters.executor.started
    assert spec.run_id == run_id and spec.runner_command == ["serve-turn"]
    assert (spec.subscription_token, spec.subscription_provider) == (ADA_TOKEN, "anthropic")
    assert spec.gateway_key is None and spec.stage_input is None
    assert verify_run_token(spec.run_token).run_id == run_id
    assert spec.env["TRANIBOR_RUN_PLACE"] == "platform"
    assert spec.env["TRANIBOR_RUN_CREDENTIAL"] == "subscription"
    assert setup.adapters.executor.cancelled == [run_id], "the pod, and the Secret with it"
    assert looks == 2 and said == {"state": "answered"}
    assert ADA_TOKEN not in json.dumps([spec.env, spec.model_dump(mode="json"), said, payload], default=str)


@pytest.mark.usefixtures("lending")
@pytest.mark.parametrize("how", ["said-nothing", "not-started", "token-gone"])
async def test_a_turn_without_an_answer_is_closed_and_its_discussion_is_free(
    setup: Fixture, how: str
) -> None:
    ada, payload = await _asked(setup)
    if how == "not-started":
        setup.adapters.executor.start_error = RuntimeError("no node")
    if how == "token-gone":
        await withdraw(setup, ada)
    assert await _serve(payload) == {"state": "failed"}
    outcome = await _outcome(payload["conversation_id"])
    assert outcome is not None and outcome["error"]["code"] == lent_turn.FAILED
    assert (setup.adapters.executor.started == []) is (how != "said-nothing")


@pytest.mark.usefixtures("lending")
async def test_a_turn_that_is_over_starts_nothing(setup: Fixture) -> None:
    _, payload = await _asked(setup)
    await _answer(payload["conversation_id"])
    assert await _serve(payload) == {"state": "over"}
    assert setup.adapters.executor.started == []


@pytest.mark.usefixtures("lending")
async def test_a_pod_that_never_ends_is_removed_after_the_wait(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_core import ExecStatus

    async def running(_: Any) -> ExecStatus:
        return ExecStatus(state="running")

    _, payload = await _asked(setup)
    monkeypatch.setattr(setup.adapters.executor, "status", running)
    monkeypatch.setattr(lent_turn, "WAIT", timedelta(seconds=0.05))
    monkeypatch.setattr(lent_account, "FIRST_POLL_SECONDS", 0.01)
    assert await _serve(payload) == {"state": "failed"}
    assert len(setup.adapters.executor.cancelled) == 1


async def play() -> tuple[dict[str, Any], list[Any], Any]:
    """The workflow against a stub of its activity."""
    from tranibor_orchestrator.testing import workers_by_queue
    from tranibor_orchestrator.workflows.lent_turn import LentTurn
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    asked: list[Any] = []

    @activity.defn(name="serve_lent_turn")
    async def serve_lent_turn(payload: dict[str, Any]) -> dict[str, Any]:
        asked.append(payload)
        return {"state": "answered"}

    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(environment.client, activities=[serve_lent_turn], workflows=[LentTurn]):
            handle = await environment.client.start_workflow(
                "LentTurn",
                {"conversation_id": "d1", "number": 1, "org_id": "o1", "project_id": "p1"},
                id=WORKFLOW_ID,
                task_queue="test",
            )
            result = await handle.result()
            history = await handle.fetch_history()
    finally:
        await environment.shutdown()
    return result, asked, history


async def test_the_workflow_serves_once_on_the_executors_queue_and_its_history_replays() -> None:
    from temporalio.api.enums.v1 import EventType
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    result, asked, history = await play()
    assert result == {"state": "answered"}
    assert asked == [{"conversation_id": "d1", "number": 1, "project_id": "p1"}]
    (scheduled,) = [
        event.activity_task_scheduled_event_attributes
        for event in history.events
        if event.event_type == EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED
    ]
    assert scheduled.task_queue.name == "executor"
    replayer = Replayer(workflows=all_workflows())
    await replayer.replay_workflow(history)
    archived = json.loads(HISTORY.read_text(encoding="utf-8"))
    await replayer.replay_workflow(WorkflowHistory.from_json(WORKFLOW_ID, archived))


if __name__ == "__main__":  # `python -m` from the repository root: records the archived history again
    import asyncio

    async def _record() -> None:
        _, _, history = await play()
        HISTORY.write_text(history.to_json(), encoding="utf-8")

    asyncio.run(_record())
