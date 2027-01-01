"""A triage that finds a duplicate closes its work item; one that finds none goes on (ADR 0331, amendment of
2026-12-21).

On an operator's production instance, on 2026-12-21, a triage wrote "Closed as a duplicate of X" in its
summary and the work item went on to its specification: `duplicate_of` could be neither required (a triage
that finds none writes `null`) nor read by a `when` without being declared. `optional_outputs` declares it.
Real interpreter, fakes, Temporal's test server; the history replays and is archived for the next changes.

Not proved here: a real agent's triage, and the console's drawing of an optional output.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import pytest

from .conftest import Fixture, recording_history, stage_result

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"

TRIAGE = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: triage-closes-duplicates, version: 1 }
initial: inbox
actors:
  triager: { type: agent, role: triage, model: "profile:cheap" }
  platform: { type: system }
states:
  inbox: { display: To triage }
  triaged: { display: Triaged }
  duplicate: { display: Duplicate, terminal: true, outcome: cancelled }
  accepted: { display: Accepted, terminal: true }
transitions:
  - id: t-triage
    from: inbox
    to: triaged
    by: triager
    outputs: [size, risk]
    optional_outputs: [duplicate_of]
    gates: [outputs_present]
  - id: t-close-duplicate
    from: triaged
    to: duplicate
    by: platform
    when: { duplicate_of: { not_in: [""] } }
  - { id: t-accept, from: triaged, to: accepted, by: platform }
"""


def _triage(answer: dict[str, Any]) -> tuple[Any, list[Any]]:
    """The triage's answer; the list records the stage inputs it was handed."""
    seen: list[Any] = []

    def play(stage_input: Any) -> Any:
        seen.append(stage_input)
        return stage_result("triaged", outputs=answer)

    return play, seen


async def _run(setup: Fixture, temporal_env: Any, worker_factory: Any, history: str | None = None) -> Any:
    from temporalio.worker import Replayer
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.temporal import interpreter_id
    from tranibor_orchestrator.extension_parts import all_workflows

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        definition = await publish_workflow(session, SYSTEM, project, TRIAGE)
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id = definition.id
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await temporal_env.client.start_workflow(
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
            outcome = await asyncio.wait_for(handle.result(), timeout=60)
            recorded = await handle.fetch_history()
            await Replayer(workflows=all_workflows()).replay_workflow(recorded)
            if history and recording_history():
                target = HISTORIES / history
                text = json.dumps(json.loads(recorded.to_json()), indent=1) + "\n"
                target.write_text(text, encoding="utf-8")
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        return outcome, dict(item.documents or {})


async def test_a_duplicate_key_closes_the_work_item(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    play, seen = _triage({"size": "S", "risk": "low", "duplicate_of": "PROJ-12"})
    setup.adapters.executor.handler = play
    history = "wi-optional-output-closes-a-duplicate.json"
    outcome, documents = await _run(setup, temporal_env, worker_factory, history)
    assert outcome["state"] == "duplicate"
    assert len(seen) == 1, "the triage ran once"
    transition = seen[0].transition
    assert transition.outputs == ["size", "risk"]
    assert transition.optional_outputs == ["duplicate_of"], "the stage input tells the runner it is optional"
    assert documents.get("duplicate_of") == "PROJ-12", "stored like a declared output, for the next steps"


@pytest.mark.parametrize("answer", [{"duplicate_of": None}, {}], ids=["null", "left-out"])
async def test_no_duplicate_goes_on(
    setup: Fixture, temporal_env: Any, worker_factory: Any, answer: dict[str, Any]
) -> None:
    """`null` or nothing: neither required (no repair, no failed `outputs_present`) nor matched."""
    play, seen = _triage({"size": "S", "risk": "low", **answer})
    setup.adapters.executor.handler = play
    outcome, documents = await _run(setup, temporal_env, worker_factory)
    assert outcome["state"] == "accepted"
    assert len(seen) == 1, "accepted at the first pass, never sent back for the optional output"
    assert "duplicate_of" not in documents


@pytest.mark.parametrize(
    ("answer", "final"),
    [({"duplicate_of": "PROJ-12"}, "duplicate"), ({"duplicate_of": None}, "accepted"), ({}, "accepted")],
    ids=["key", "null", "left-out"],
)
async def test_the_local_engine_routes_the_same(setup: Fixture, answer: dict[str, Any], final: str) -> None:
    """The in-memory engine of `make demo` and `tranibor dev simulate` (ADR 0331 §4's local mode)."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_orchestrator.local import run_local

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        # With the bare `outputs_present`: the local mode hands it the declared outputs, as the interpreter
        # does (#3515; before, it failed here and the step was sent back).
        definition = await publish_workflow(session, SYSTEM, project, TRIAGE)
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id = definition.id
    play, seen = _triage({"size": "S", "risk": "low", **answer})
    setup.adapters.executor.handler = play
    trace = await run_local(setup.project_id, setup.work_item_id)
    assert trace.final_state == final, trace.summary()
    assert trace.steps[0].transition == "t-triage" and len(seen) == 1
    assert seen[0].transition.optional_outputs == ["duplicate_of"]
