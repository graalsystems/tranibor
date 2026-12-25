"""`ProjectProvisioning` (S47-23): the template's steps run in order, then the project is finished.
Its history replays (`tests/replay`), and the replay suite refuses a workflow that has none."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from temporalio import activity

HISTORIES = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
HISTORY = HISTORIES / "provisioning-S47-23.json"
#: A step that runs out of attempts, then `finish_provisioning` names the failed steps it persisted (#1053).
FAILED_HISTORY = HISTORIES / "provisioning-failed-step-1053.json"
WORKFLOW_ID = "prov-replay"
PAYLOAD = {
    "project_id": "project-1",
    "project_slug": "replay",
    "org": "org-1",
    "inputs": {"owner": "acme"},
}
STEPS = [
    {"name": "github.ensure_labels", "params": {}},
    {"name": "github.ensure_webhooks", "params": {"events": ["issues", "pull_request"]}},
]


async def play(
    *, failing: str | None = None, finished: dict[str, Any] | None = None
) -> tuple[dict[str, Any], dict[str, list[Any]], Any]:
    """The workflow against stub activities: its result, what each activity was asked, its history.

    `failing` names a step whose activity always raises; `finished` is what `finish_provisioning` answers.
    """
    from temporalio.exceptions import ApplicationError
    from tranibor_orchestrator.testing import workers_by_queue
    from tranibor_orchestrator.workflows.provisioning import ProjectProvisioning
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    asked: dict[str, list[Any]] = {"load": [], "step": [], "finish": []}

    @activity.defn(name="load_template_steps")
    async def load_template_steps(payload: dict[str, Any]) -> dict[str, Any]:
        asked["load"].append(payload)
        return {"steps": STEPS, "manifest": {}, "missing": False}

    @activity.defn(name="run_provision_step")
    async def run_provision_step(payload: dict[str, Any]) -> dict[str, Any]:
        asked["step"].append(payload)
        if payload["step"] == failing:
            raise ApplicationError("the forge refused", non_retryable=True)
        return {"status": "succeeded", "step": payload["step"]}

    @activity.defn(name="finish_provisioning")
    async def finish_provisioning(payload: dict[str, Any]) -> dict[str, Any]:
        asked["finish"].append(payload)
        return dict(finished or {})

    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(
            environment.client,
            activities=[load_template_steps, run_provision_step, finish_provisioning],
            workflows=[ProjectProvisioning],
        ):
            handle = await environment.client.start_workflow(
                "ProjectProvisioning", PAYLOAD, id=WORKFLOW_ID, task_queue="test"
            )
            result = await handle.result()
            history = await handle.fetch_history()
    finally:
        await environment.shutdown()
    return result, asked, history


async def test_every_step_runs_in_order_and_the_project_is_finished() -> None:
    result, asked, _ = await play()
    assert result == {"completed": ["github.ensure_labels", "github.ensure_webhooks"], "failed": None}
    assert [payload["step"] for payload in asked["step"]] == [step["name"] for step in STEPS]
    assert asked["step"][1]["params"] == {"events": ["issues", "pull_request"], "owner": "acme"}, (
        "the step's own params and the project's inputs reach the activity together"
    )
    assert all(
        payload["resume"] is True and payload["project_id"] == "project-1" for payload in asked["step"]
    )
    assert asked["finish"] == [{"project_id": "project-1"}], "finished once, after the last step"


async def test_the_failed_step_is_the_workflows_and_the_persisted_ones_are_failed_steps() -> None:
    """`finish_provisioning`'s list of failed steps replaced the workflow's own `failed` (#1053): the
    result said a list where the `status` query said a step name."""
    result, asked, _ = await play(
        failing="github.ensure_labels",
        finished={"status": "failed", "failed": ["github.ensure_labels"]},
    )
    assert result == {
        "completed": [],
        "failed": "github.ensure_labels",
        "failed_steps": ["github.ensure_labels"],
        "status": "failed",
    }
    assert [payload["step"] for payload in asked["step"]] == ["github.ensure_labels"], (
        "stopped at the failure"
    )
    assert asked["finish"] == [{"project_id": "project-1"}]


async def test_the_archived_failed_step_history_replays() -> None:
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    archived = json.loads(FAILED_HISTORY.read_text(encoding="utf-8"))
    await Replayer(workflows=all_workflows()).replay_workflow(
        WorkflowHistory.from_json(WORKFLOW_ID, archived)
    )


async def test_the_archived_history_replays() -> None:
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    _, _, history = await play()
    replayer = Replayer(workflows=all_workflows())
    await replayer.replay_workflow(history)
    archived = json.loads(HISTORY.read_text(encoding="utf-8"))
    await replayer.replay_workflow(WorkflowHistory.from_json(WORKFLOW_ID, archived))


if __name__ == "__main__":  # `python -m` from the repository root: records the archived history again
    import asyncio

    async def _record() -> None:
        _, _, history = await play()
        HISTORY.write_text(history.to_json(), encoding="utf-8")
        _, _, failed = await play(
            failing="github.ensure_labels",
            finished={"status": "failed", "failed": ["github.ensure_labels"]},
        )
        FAILED_HISTORY.write_text(failed.to_json(), encoding="utf-8")

    asyncio.run(_record())
