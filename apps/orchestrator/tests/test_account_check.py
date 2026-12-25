"""`AccountCheck` (S89-96, ADR 0306): a person's AI account is asked whether it answers by one pod of the
platform, which is handed their token for its Secret alone, is waited for, and is removed whatever happened; a
check it left without an answer is closed `failed`. Its history replays (`tests/replay`)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from temporalio import activity
from tranibor_core import account_check
from tranibor_orchestrator.activities import lent_account

from .conftest import Fixture
from .kits.lent_subscription import ADA_TOKEN, lend, lending, org_id, withdraw  # noqa: F401
from .test_placement import _scene

HISTORY = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories" / "account-check-S89-96.json"
WORKFLOW_ID = "account-check-c1"
CHECK = "c1"


async def _asked(setup: Fixture) -> tuple[str, dict[str, str]]:
    """Ada lent her account and asked for a check: her id, and the workflow's payload."""
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.lent_subscriptions import account_row
    from tranibor_api.services.spaces import space_of
    from tranibor_core import utcnow

    ada = (await _scene(setup))["ada"]
    await lend(setup, ada, ADA_TOKEN)
    async with session_scope() as session:
        org = await session.get(Organization, await org_id(setup))
        user = await session.get(User, ada)
        assert org is not None and user is not None
        # The owner of a space is a member of its organisation (ADR 0348 §3); the scene writes only the user.
        session.add(Membership(org_id=org.id, user_id=ada, role="contributor"))
        await session.flush()
        space = await space_of(session, org, user)
        row = await account_row(session, org.id, ada, "anthropic")
        row.check_id, row.check_state, row.checked_at = CHECK, "running", utcnow()
        return ada, {"check_id": CHECK, "org_id": org.id, "project_id": space.id}


async def _state() -> tuple[str | None, str | None]:
    from sqlalchemy import select
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (await session.execute(select(LentAccount).where(LentAccount.check_id == CHECK))).scalar_one()
        return row.check_state, row.stopped_reason


def _pod_says(setup: Fixture, monkeypatch: pytest.MonkeyPatch, verdict: str) -> None:
    """The fake executor's pod posts its answer while it runs, as the runner does."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import lent_checks

    executor: Any = setup.adapters.executor
    real = executor.start

    async def start(spec: Any) -> Any:
        async with session_scope() as session:
            await lent_checks.settle(session, CHECK, verdict, [])
        return await real(spec)

    monkeypatch.setattr(executor, "start", start)


@pytest.mark.usefixtures("lending")
async def test_one_pod_of_the_platform_is_handed_the_token_for_its_secret_and_removed(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.security import verify_run_token

    _, payload = await _asked(setup)
    _pod_says(setup, monkeypatch, "ok")
    said = await lent_account.check_account(payload)

    (spec,) = setup.adapters.executor.started
    assert spec.run_id == "check-c1" and spec.runner_command == ["check-subscription"]
    assert (spec.subscription_token, spec.subscription_provider) == (ADA_TOKEN, "anthropic")
    assert spec.gateway_key is None and spec.stage_input is None
    assert verify_run_token(spec.run_token).run_id == "check-c1"
    assert spec.env["TRANIBOR_RUN_PLACE"] == "platform"
    assert spec.env["TRANIBOR_RUN_CREDENTIAL"] == "subscription"
    assert spec.env["TRANIBOR_RUN_PROVIDER"] == "anthropic"
    assert setup.adapters.executor.cancelled == ["check-c1"], "the pod, and the Secret with it"
    assert said == {"state": "answered"} and await _state() == ("ok", None)
    assert ADA_TOKEN not in json.dumps([spec.env, spec.model_dump(mode="json"), said, payload], default=str)


@pytest.mark.usefixtures("lending")
@pytest.mark.parametrize("how", ["said-nothing", "not-started"])
async def test_a_pod_that_says_nothing_or_never_starts_leaves_a_failed_check(
    setup: Fixture, how: str
) -> None:
    _, payload = await _asked(setup)
    if how == "not-started":
        setup.adapters.executor.start_error = RuntimeError("no node")
    assert await lent_account.check_account(payload) == {"state": "failed"}
    assert await _state() == ("failed", None), "and nothing is said of the account"


@pytest.mark.usefixtures("lending")
async def test_a_pod_that_never_ends_is_removed_after_the_wait(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_core import ExecStatus

    async def running(_: Any) -> ExecStatus:
        return ExecStatus(state="running")

    _, payload = await _asked(setup)
    monkeypatch.setattr(setup.adapters.executor, "status", running)
    monkeypatch.setattr(account_check, "WAIT", timedelta(seconds=0.05))
    monkeypatch.setattr(lent_account, "POLL_SECONDS", 0.01)
    assert await _in_activity(payload) == {"state": "failed"}
    assert setup.adapters.executor.cancelled == ["check-c1"]


async def _in_activity(payload: dict[str, Any]) -> Any:
    """It heartbeats while it waits, which it can only do as an activity."""
    from temporalio.testing import ActivityEnvironment

    return await ActivityEnvironment().run(lent_account.check_account, payload)


@pytest.mark.usefixtures("lending")
async def test_a_check_that_is_over_or_whose_account_is_gone_starts_nothing(setup: Fixture) -> None:
    ada, payload = await _asked(setup)
    await withdraw(setup, ada)
    assert await lent_account.check_account(payload) == {"state": "over"}
    assert await _state() == ("failed", None)
    assert await lent_account.check_account(payload) == {"state": "over"}, "replayed"
    assert setup.adapters.executor.started == []


async def play() -> tuple[dict[str, Any], list[Any], Any]:
    """The workflow against a stub of its activity."""
    from tranibor_orchestrator.testing import workers_by_queue
    from tranibor_orchestrator.workflows.account_check import AccountCheck
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    asked: list[Any] = []

    @activity.defn(name="check_account")
    async def check_account(payload: dict[str, Any]) -> dict[str, Any]:
        asked.append(payload)
        return {"state": "answered"}

    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(environment.client, activities=[check_account], workflows=[AccountCheck]):
            handle = await environment.client.start_workflow(
                "AccountCheck",
                {"check_id": CHECK, "org_id": "o1", "project_id": "p1"},
                id=WORKFLOW_ID,
                task_queue="test",
            )
            result = await handle.result()
            history = await handle.fetch_history()
    finally:
        await environment.shutdown()
    return result, asked, history


async def test_the_workflow_asks_once_on_the_executors_queue_and_its_history_replays() -> None:
    from temporalio.api.enums.v1 import EventType
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    result, asked, history = await play()
    assert result == {"state": "answered"} and asked == [{"check_id": CHECK, "project_id": "p1"}]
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
