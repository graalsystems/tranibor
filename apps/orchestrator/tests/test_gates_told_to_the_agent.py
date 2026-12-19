# SPDX-License-Identifier: Apache-2.0
"""#3252: a step is told its guarantees, and a retry after a refusal is told why.

A docs writer reported "nothing to document" twice and was refused twice by a guarantee that never takes
its word: the rule was in the gate, not in the agent's task, and the retry carried the same context. Played
on the core alone, as `test_gates_reread_after_wait.py` is: the test registers a guarantee that says what it
checks, as the software-delivery plugin's `docs_updated` does, and the interpreter runs a step it refuses
once.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, stage_result
from .test_interpreter import start

pytestmark = pytest.mark.asyncio

PLUGIN = "told-gates-test"
RULE = "needs_a_line"
SUMMARY = "the change adds a line to the changelog"
DETAIL = "1 file(s) changed outside documentation, 0 documentation file(s) updated: add a changelog line"

WORKFLOW = f"""\
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: told-gates
  version: 1
  description: One step refused once by a guarantee, then let through.
actors:
  writer: {{ type: agent, role: brief, model: "profile:standard" }}
  owner: {{ type: human, group: product-owners, sla_hours: 24 }}
states:
  inbox: {{ display: To do, kind: wait, tracker: {{ status: Todo }} }}
  done: {{ display: Done, terminal: true, tracker: {{ status: Done }} }}
  needs_human: {{ display: Needs a human, kind: wait, tracker: {{ status: Blocked }} }}
  abandoned: {{ display: Abandoned, terminal: true, tracker: {{ status: Cancelled }} }}
transitions:
  - id: t-docs
    from: inbox
    to: done
    by: writer
    gates: [{{ name: {RULE} }}]
    on_fail: {{ to: inbox, max_attempts: 2, escalate_to: needs_human }}
  - id: t-abandon
    from: needs_human
    to: abandoned
    by: owner
    timeout_hours: 168
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
    on_timeout: needs_human
  needs_human:
    on_answer: resume
    on_abandon: abandoned
"""


@pytest.fixture
def world() -> Iterator[dict[str, bool]]:
    """The guarantee reads `line_added`; registered for the test, then forgotten."""
    from tranibor_core.gates import GateContext, GateOutcome, forget, gate

    state = {"line_added": False}

    @gate(RULE, plugin=PLUGIN, summary=SUMMARY, detail=lambda _params: "a changelog line is enough")
    def _rule(ctx: GateContext, params: dict[str, Any]) -> GateOutcome:
        if state["line_added"]:
            return GateOutcome(RULE, True, detail="a line was added")
        return GateOutcome(RULE, False, detail=DETAIL, annotations=["src/job.py"])

    try:
        yield state
    finally:
        forget(PLUGIN)


async def test_a_step_is_told_its_guarantees_and_a_retry_is_told_the_refusal(
    setup: Fixture, temporal_env: Any, worker_factory: Any, world: dict[str, bool]
) -> None:
    await use_workflow(setup, source=WORKFLOW)
    seen: list[Any] = []

    def agent(stage_input: Any) -> Any:
        seen.append(stage_input)
        # The agent only adds the line once it has been told what the guarantee refused.
        previous = stage_input.previous_run
        world["line_added"] = previous is not None and bool(previous.gate_failures)
        return stage_result("No documentation page covers the job, so nothing was changed.")

    setup.adapters.executor.handler = agent
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await start(temporal_env, setup)
            outcome = await handle.result()

    assert outcome["state"] == "done", outcome
    first, second = seen
    for stage_input in (first, second):
        (rule,) = stage_input.transition.gates
        assert (rule.name, rule.summary) == (RULE, SUMMARY)
        assert rule.detail == "a changelog line is enough"
    assert first.previous_run is None
    assert second.previous_run is not None
    (refusal,) = second.previous_run.gate_failures
    assert (refusal.name, refusal.detail, refusal.annotations) == (RULE, DETAIL, ["src/job.py"])
