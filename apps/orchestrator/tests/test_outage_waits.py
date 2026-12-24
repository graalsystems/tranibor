"""A service the platform depends on is unreachable for longer than an activity's retries: the work item
waits for it and goes on by itself; past the window it fails, its person is told, and a restart works.

Before, five tries over some thirty seconds ended the interpreter for good."""

from __future__ import annotations

import json
import pathlib
from typing import Any

import httpx
import pytest
from sqlalchemy import exc as sql
from temporalio.client import WorkflowFailureError
from tranibor_adapters.errors import NotReachableError, UpstreamError
from tranibor_orchestrator.outage import SOMETHING, unreachable_service
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history
from .test_interpreter import start
from .test_subscription_never_retries import _asked

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
MARKER = "infrastructure-outage-waits"
ARCHIVED = "wi-outage-waited-for.json"


def _down(setup: Fixture, times: int, error: Exception) -> list[int]:
    """The executor's `start` fails `times` times with `error`, then works."""
    calls: list[int] = []
    start_run = setup.adapters.executor.start

    async def flaky(spec: Any) -> Any:
        calls.append(1)
        if len(calls) <= times:
            raise error
        return await start_run(spec)

    setup.adapters.executor.start = flaky
    return calls


async def _item(setup: Fixture) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(WorkItem, setup.work_item_id)


async def _notices() -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(PersonalNotice).where(PersonalNotice.kind == "work_stopped"))
        return list(rows.scalars())


async def _wait_through(temporal_env: Any, handle: Any, state: str) -> None:
    """`_wait_state`, moving the test server's clock: the wait between two tries is a timer."""
    for _ in range(400):
        if (await handle.query("status"))["state"] == state:
            return
        await temporal_env.sleep(30)
    raise AssertionError(f"never reached `{state}`: {await handle.query('status')}")


async def _held_by_a_person(setup: Fixture) -> None:
    """The work item was started by a member of the organisation."""
    from sqlalchemy import select
    from tranibor_api.db.models import Membership, Project, User, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        user = (
            await session.execute(select(User).where(User.email == "sam@example.com"))
        ).scalar_one_or_none()
        if user is None:
            user = User(email="sam@example.com", display_name="Sam")
            session.add(user)
            await session.flush()
            session.add(Membership(org_id=project.org_id, user_id=user.id, role="developer"))
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.initiated_by = "person:sam@example.com"


async def test_an_outage_is_waited_out(setup: Fixture, temporal_env: Any, worker_factory: Any) -> None:
    """Twelve failed starts, more than two rounds of the activity's five tries: the stage still runs."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await use_workflow(setup)
    calls = _down(setup, 12, httpx.ConnectError("connection refused"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_through(temporal_env, handle, "awaiting_spec_approval")
        assert len(calls) == 13
        status = await handle.query("status")
        assert status["waiting_on"] is None
        item = await _item(setup)
        assert item.failure is None, "the wait is cleared once the service answers"
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert MARKER in _asked(json.loads(history.to_json())["events"])
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / ARCHIVED
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_the_wait_is_said_on_the_work_item(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    said: list[dict[str, Any] | None] = []
    await use_workflow(setup)
    _down(setup, 7, UpstreamError("kubernetes", "503", status_code=503))
    real_load = setup.adapters.executor.start

    async def watch(spec: Any) -> Any:
        item = await _item(setup)
        said.append(item.failure)
        return await real_load(spec)

    setup.adapters.executor.start = watch
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_through(temporal_env, handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    waits = [failure for failure in said if failure]
    assert waits and waits[0]["waiting"] is True and waits[0]["service"] == "the cluster's API"
    assert waits[0]["until"] > waits[0]["at"]


async def test_past_the_window_it_fails_tells_its_person_and_restarts(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    await use_workflow(setup)
    await _held_by_a_person(setup)
    working = setup.adapters.executor.start
    _down(setup, 100_000, httpx.ConnectTimeout(""))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        with pytest.raises(WorkflowFailureError):
            await handle.result()
        item = await _item(setup)
        assert item.failure and not item.failure.get("waiting")
        assert "stayed unreachable for 6 hours" in item.failure["message"]
        [notice] = await _notices()
        assert notice.payload["title"] == "Your work stopped on an error"
        assert notice.payload["url"].endswith(f"/items/{setup.work_item_id}")

        setup.adapters.executor.start = working  # the service is back: the person restarts
        handle = await start(temporal_env, setup)
        await _wait_through(temporal_env, handle, "awaiting_spec_approval")
        assert (await _item(setup)).failure is None
        await handle.signal("control", {"action": "stop"})
        await handle.result()


async def test_a_stop_ends_the_wait(setup: Fixture, temporal_env: Any, worker_factory: Any) -> None:
    await use_workflow(setup)
    _down(setup, 100_000, httpx.ConnectError("connection refused"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        for _ in range(200):
            if (await handle.query("status"))["waiting_on"]:
                break
            await temporal_env.sleep(5)
        await handle.signal("control", {"action": "stop"})
        result = await handle.result()
    assert result["stopped"] is True
    assert (await _item(setup)).failure is None


async def test_another_failure_still_ends_the_interpreter_at_once(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    await use_workflow(setup)
    calls = _down(setup, 100_000, ValueError("a bug"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        with pytest.raises(WorkflowFailureError):
            await handle.result()
    assert len(calls) == 5


@pytest.mark.parametrize(
    ("error", "service"),
    [
        (httpx.ConnectError("x"), SOMETHING),
        (httpx.ReadTimeout("x"), SOMETHING),
        (ConnectionResetError(), SOMETHING),
        (UpstreamError("litellm", "x", status_code=502), "the model gateway"),
        (UpstreamError("github", "x", status_code=429), "the source control"),
        (sql.OperationalError("select 1", {}, ConnectionError()), "the database"),
        (UpstreamError("litellm", "x", status_code=400), None),
        (UpstreamError("kubernetes", "x", status_code=403), None),
        (NotReachableError("teams", "x", status_code=503), None),
        (sql.IntegrityError("insert", {}, ValueError()), None),
        (ValueError("x"), None),
        (KeyError("x"), None),
    ],
)
async def test_what_is_an_outage(error: Exception, service: str | None) -> None:
    assert unreachable_service(error) == service
