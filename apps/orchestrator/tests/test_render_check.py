# SPDX-License-Identifier: Apache-2.0
"""`RenderCheck` (S97-04, ADR 0309 §6): a revision is opened by one pod of the platform that is no run, the
job image `render-check` built FROM the runner, with a token for its own name, no gateway key and no
subscription; the pod is removed once it answered or its time is up, and a check it left without an answer is
`not_checked`. No image mapped means no pod at all. Its history replays (`tests/replay`)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from temporalio import activity
from tranibor_orchestrator.activities import render_check

from .conftest import Fixture

HISTORY = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories" / "render-check-S97-04.json"
WORKFLOW_ID = "render-check-r1"
IMAGE = "registry.example/tranibor-render-check@sha256:" + "d" * 64


@pytest.fixture
def mapped(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A deployment whose operator maps the `render-check` job image."""
    from tranibor_orchestrator.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_JOB_IMAGES", json.dumps({"render-check": IMAGE}))
    reset_settings_cache()
    yield
    monkeypatch.undo()
    reset_settings_cache()


async def _asked(setup: Fixture) -> dict[str, str]:
    """A person's page revision whose check runs, in the fixture's organisation: the workflow's payload."""
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        owner = User(email="ada@northwind.test", display_name="Ada")
        session.add(owner)
        await session.flush()
        head = ArtifactHead(
            org_id=project.org_id, owner_user_id=owner.id, name="Sales", layout="page", origin="conversation"
        )
        session.add(head)
        await session.flush()
        row = ArtifactRecord(
            org_id=project.org_id,
            head_id=head.id,
            name="Sales",
            version=1,
            type="html",
            kind="document",
            media_type="text/html",
            digest="sha256:" + "0" * 64,
            size=10,
            content="<p>Sales</p>",
            run_id="conversation",
            checks={"status": "running", "attempt": 0, "turn": 0},
        )
        session.add(row)
        await session.flush()
        return {"check_id": str(row.id), "org_id": str(project.org_id), "project_id": setup.project_id}


async def _checks(check_id: str) -> dict[str, Any]:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(ArtifactRecord, check_id)
        assert row is not None and row.checks is not None
        return dict(row.checks)


def _pod_says(setup: Fixture, monkeypatch: pytest.MonkeyPatch, check_id: str) -> None:
    """The fake executor's pod posts what it saw while it runs, as the runner does."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import render_checks
    from tranibor_contracts import RenderCheck

    executor: Any = setup.adapters.executor
    real = executor.start

    async def start(spec: Any) -> Any:
        said = RenderCheck.model_validate(
            {"status": "failed", "findings": [{"kind": "overflow", "message": "wide"}]}
        )
        async with session_scope() as session:
            await render_checks.settle(session, check_id, said)
        return await real(spec)

    monkeypatch.setattr(executor, "start", start)


async def _in_activity(payload: dict[str, Any]) -> Any:
    """It heartbeats while it waits, which it can only do as an activity."""
    from temporalio.testing import ActivityEnvironment

    return await ActivityEnvironment().run(render_check.check_render, payload)


@pytest.mark.usefixtures("mapped")
async def test_one_pod_of_the_job_image_opens_the_revision_with_a_token_for_its_name_and_is_removed(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.security import verify_run_token

    payload = await _asked(setup)
    _pod_says(setup, monkeypatch, payload["check_id"])
    said = await _in_activity(payload)

    (spec,) = setup.adapters.executor.started
    run_id = f"render-{payload['check_id']}"
    assert (spec.run_id, spec.runner_image, spec.runner_command) == (run_id, IMAGE, ["render-check"])
    assert verify_run_token(spec.run_token).run_id == run_id
    assert spec.gateway_key is None and spec.subscription_token is None and spec.stage_input is None
    assert (spec.cpu, spec.memory) == ("2", "3Gi")
    assert setup.adapters.executor.cancelled == [run_id]
    assert said == {"state": "answered"}
    checks = await _checks(payload["check_id"])
    assert checks["status"] == "failed" and checks["findings"][0]["kind"] == "overflow"


@pytest.mark.usefixtures("mapped")
@pytest.mark.parametrize(("how", "reason"), [("said-nothing", "SILENT"), ("not-started", "NOT_STARTED")])
async def test_a_pod_that_says_nothing_or_never_starts_leaves_the_check_not_checked(
    setup: Fixture, how: str, reason: str
) -> None:
    from tranibor_core import render_check as core

    payload = await _asked(setup)
    if how == "not-started":
        setup.adapters.executor.start_error = RuntimeError("no node")
    assert await _in_activity(payload) == {"state": "not_checked"}
    checks = await _checks(payload["check_id"])
    assert (checks["status"], checks["reason"]) == ("not_checked", getattr(core, reason))


async def test_without_a_job_image_no_pod_is_started_and_the_check_says_why(setup: Fixture) -> None:
    from tranibor_core.render_check import NO_CHECKER

    payload = await _asked(setup)
    assert await render_check.check_render(payload) == {"state": "not_checked"}
    assert setup.adapters.executor.started == []
    checks = await _checks(payload["check_id"])
    assert (checks["status"], checks["reason"]) == ("not_checked", NO_CHECKER)


@pytest.mark.usefixtures("mapped")
async def test_a_check_that_is_over_starts_nothing_when_replayed(setup: Fixture) -> None:
    payload = await _asked(setup)
    assert await render_check.check_render({**payload, "check_id": "absent"}) == {"state": "over"}
    _ = await _in_activity(payload)
    assert await render_check.check_render(payload) == {"state": "over"}, "replayed"
    assert len(setup.adapters.executor.started) == 1


async def play() -> tuple[dict[str, Any], list[Any], Any]:
    """The workflow against a stub of its activity."""
    from tranibor_orchestrator.testing import workers_by_queue
    from tranibor_orchestrator.workflows.render_check import RenderCheck
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    asked: list[Any] = []

    @activity.defn(name="check_render")
    async def check_render(payload: dict[str, Any]) -> dict[str, Any]:
        asked.append(payload)
        return {"state": "answered"}

    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(environment.client, activities=[check_render], workflows=[RenderCheck]):
            handle = await environment.client.start_workflow(
                "RenderCheck",
                {"check_id": "r1", "org_id": "o1", "project_id": "p1"},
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
    assert result == {"state": "answered"} and asked == [{"check_id": "r1", "project_id": "p1"}]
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


@pytest.mark.usefixtures("mapped")
@pytest.mark.parametrize(
    ("waits", "said"),
    [
        (
            ["ContainerCreating"],
            "the check's container had not started: its image was most likely still being",
        ),
        (["ContainerCreating", None], None),
    ],
    ids=["still pulling", "started since"],
)
async def test_a_check_whose_image_was_still_being_pulled_says_so(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, waits: list[str | None], said: str | None
) -> None:
    """#3531: the pod's container never started when the time ran out; the cause is in the revision."""
    from tranibor_core.domain import ExecStatus
    from tranibor_core.render_check import SILENT

    payload = await _asked(setup)
    executor: Any = setup.adapters.executor
    seen = list(waits)
    looks = 0

    async def status(ref: Any) -> ExecStatus:
        nonlocal looks
        looks += 1
        return ExecStatus(state="failed" if looks == len(waits) else "running")

    async def image_wait(ref: Any) -> str | None:
        return seen.pop(0)

    monkeypatch.setattr(executor, "status", status)
    monkeypatch.setattr(executor, "image_wait", image_wait, raising=False)

    assert await _in_activity(payload) == {"state": "not_checked"}
    reason = (await _checks(payload["check_id"]))["reason"]
    assert reason.startswith(said) if said else reason == SILENT


async def test_the_api_that_gives_up_first_reports_what_the_workers_noted(setup: Fixture) -> None:
    """Ask's wait is shorter than the pod's: the API settles "said nothing", and the noted cause stands."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import render_checks
    from tranibor_core.render_check import SILENT

    payload = await _asked(setup)
    async with session_scope() as session:
        await render_checks.note_wait(session, payload["check_id"], "pulling")
    async with session_scope() as session:
        await render_checks.settle(session, payload["check_id"], render_checks.not_checked(SILENT))
    assert (await _checks(payload["check_id"]))["reason"] == "pulling"
