"""The spec and the plan reach a step's prompt only when its transition declares them (#909, ADR 0077 §4).

`GET /internal/runs/{id}/ticket` served them only to a step that declares them (S40-22b, #890); the prompt
the orchestrator renders embedded them in every step's. A work item whose interpreter started before the
`prompt-documents-declared` marker keeps the old prompt to its end. The workflow plays on Temporal's test
server with the fakes; its history replays and is archived (`PROMPT_DOCUMENTS_DECLARED`).
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from types import SimpleNamespace
from typing import Any

import pytest

from .conftest import Fixture, recording_history, stage_result

pytestmark = pytest.mark.asyncio

HISTORY = (
    pathlib.Path(__file__).resolve().parents[3]
    / "tests"
    / "replay"
    / "histories"
    / "wi-prompt-documents-declared-909.json"
)

SPEC = "The queue drains in order of arrival."
PLAN = "1. Add the ordered drain\n2. Cover it with a test"

THREE_STEPS = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: spec-plan-chat, version: 1 }
initial: inbox
actors:
  writer: { type: agent, role: refine, model: "profile:standard" }
  planner: { type: agent, role: plan, model: "profile:standard" }
  checker: { type: agent, role: verify, model: "profile:standard" }
states:
  inbox: { display: To do }
  specified: { display: Specified }
  planned: { display: Planned }
  done: { display: Done, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
  abandoned: { display: Abandoned, terminal: true }
transitions:
  - { id: t-spec, from: inbox, to: specified, by: writer, outputs: [spec_markdown] }
  - id: t-plan
    from: specified
    to: planned
    by: planner
    inputs: [spec_markdown]
    outputs: [plan_markdown]
  - { id: t-check, from: planned, to: done, by: checker, outputs: [verdict] }
defaults:
  from_any_agent_state: { on_question: needs_human }
  needs_human: { on_answer: resume, on_abandon: abandoned }
"""


def _plan(setup: Fixture, inputs: list[str], *, declared: bool) -> Any:
    from tranibor_orchestrator.activities.stage import StagePlan

    return StagePlan(
        project_id=setup.project_id,
        work_item_id=setup.work_item_id,
        transition_id="t-check",
        role="verify",
        from_state="planned",
        to_state="done",
        actor="checker",
        attempt=1,
        inputs=inputs,
        documents_declared=declared,
    )


async def _prompt(setup: Fixture, plan: Any, agent: Any = None) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import ContextPack
    from tranibor_orchestrator.activities.base import project_bundle
    from tranibor_orchestrator.activities.stage import _render_playbook

    async with session_scope(orgs="*") as session:
        bundle = await project_bundle(session, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.documents = {"spec_markdown": SPEC, "plan_markdown": PLAN}
        return _render_playbook(plan, bundle, item, ContextPack.empty("q"), agent)


async def test_an_undeclared_step_s_prompt_lacks_the_spec_and_the_plan(setup: Fixture) -> None:
    prompt = await _prompt(setup, _plan(setup, ["test_report"], declared=True))
    assert SPEC not in prompt and PLAN not in prompt
    assert "Approved specification" not in prompt and "## Plan" not in prompt


async def test_a_declared_step_s_prompt_has_them(setup: Fixture) -> None:
    prompt = await _prompt(setup, _plan(setup, ["spec_markdown", "plan_markdown"], declared=True))
    assert SPEC in prompt and PLAN in prompt
    only_the_plan = await _prompt(setup, _plan(setup, ["plan_markdown"], declared=True))
    assert PLAN in only_the_plan and SPEC not in only_the_plan


async def test_a_work_item_started_before_the_rule_keeps_both_in_every_prompt(setup: Fixture) -> None:
    prompt = await _prompt(setup, _plan(setup, [], declared=False))
    assert SPEC in prompt and PLAN in prompt


async def test_a_catalogue_agent_reads_a_declared_spec_once(setup: Fixture) -> None:
    """The context block every catalogue agent starts with shows the spec under its heading, and leaves it out
    of its `Input:` sections: declaring it does not put it twice in the prompt."""
    from tranibor_core.agent_catalogue import entry

    developer = entry("developer")
    assert developer is not None
    agent = SimpleNamespace(
        spec=SimpleNamespace(instructions=developer.document["spec"]["instructions"], language=None),
        agent=SimpleNamespace(slug="developer"),
        version=1,
    )
    prompt = await _prompt(setup, _plan(setup, ["spec_markdown", "plan_markdown"], declared=True), agent)
    assert prompt.count(SPEC) == 1 and prompt.count(PLAN) == 1
    assert "## Input: spec_markdown" not in prompt
    undeclared = await _prompt(setup, _plan(setup, [], declared=True), agent)
    assert SPEC not in undeclared and PLAN not in undeclared


async def _start(setup: Fixture, temporal_env: Any) -> Any:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.temporal import interpreter_id

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        definition = await publish_workflow(session, SYSTEM, project, THREE_STEPS)
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id = definition.id
    return await temporal_env.client.start_workflow(
        "WorkflowInterpreter",
        {
            "project_id": setup.project_id,
            "project_slug": setup.project_slug,
            "work_item_id": setup.work_item_id,
            "tracker_key": setup.tracker_key,
        },
        id=interpreter_id("northwind", setup.project_slug, setup.tracker_key),
        task_queue="test",
    )


async def test_the_interpreter_renders_only_what_each_step_declares(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    prompts: dict[str, str] = {}

    def play(stage_input: Any) -> Any:
        prompts[stage_input.transition.id] = stage_input.playbook.prompt or ""
        outputs = {
            "t-spec": {"spec_markdown": SPEC},
            "t-plan": {"plan_markdown": PLAN},
            "t-check": {"verdict": "approve"},
        }[stage_input.transition.id]
        return stage_result("done", outputs=outputs)

    setup.adapters.executor.handler = play
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        result = await asyncio.wait_for(handle.result(), timeout=120)
        history = await handle.fetch_history()
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        HISTORY.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")

    assert result["state"] == "done"
    assert SPEC in prompts["t-plan"], "the plan step declares the spec"
    assert SPEC not in prompts["t-check"] and PLAN not in prompts["t-check"], (
        "the check step declares neither"
    )


async def test_the_archived_history_replays() -> None:
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    archived = json.loads(HISTORY.read_text(encoding="utf-8"))
    await Replayer(workflows=all_workflows()).replay_workflow(WorkflowHistory.from_json("wi", archived))
