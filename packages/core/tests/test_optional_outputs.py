"""Optional outputs on a transition (ADR 0331, amendment of 2026-12-21).

On an operator's production instance, on 2026-12-21, a triage wrote "Closed as a duplicate of X" in its
summary, and the work item went on to its specification: the workflow could not route on `duplicate_of`.
A `when` reading it was refused (`when.unknown_output`), and declaring it in `outputs` made it required, so
a triage that found no duplicate (`null`) failed or was pushed to invent a key. `optional_outputs` declares
a name the step writes when it applies: never required, and read by `when` like any declared output.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts import StageResult, StageStatus, missing_outputs
from tranibor_contracts.workflow import Transition
from tranibor_core import GateContext, ValidationError, WorkflowEngine, evaluate, parse_workflow
from tranibor_core.dsl.when_values import when_values

WORKFLOW = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: triage-closes-duplicates, version: 1 }
initial: inbox
actors:
  triager: { type: agent, role: triage, model: "profile:cheap" }
  specifier: { type: agent, role: spec, model: "profile:standard" }
  platform: { type: system }
states:
  inbox: { display: To triage }
  triaged: { display: Triaged }
  specifying: { display: To specify }
  specified: { display: Specified }
  duplicate: { display: Duplicate, terminal: true, outcome: cancelled }
  done: { display: Done, terminal: true }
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
  - { id: t-to-spec, from: triaged, to: specifying, by: platform }
  - { id: t-spec, from: specifying, to: specified, by: specifier, outputs: [spec_markdown] }
  - { id: t-done, from: specified, to: done, by: platform }
"""


def _parse(text: str) -> tuple[Any, list[str]]:
    try:
        workflow, report = parse_workflow(text, strict=False)
    except ValidationError as exc:
        return None, [issue.code for issue in exc.issues]
    return workflow, [issue.code for issue in report.errors]


@pytest.fixture
def engine() -> WorkflowEngine:
    workflow, errors = _parse(WORKFLOW)
    assert errors == []
    return WorkflowEngine(workflow)


def _triage(engine: WorkflowEngine) -> Transition:
    transition = engine.select_transition("inbox")
    assert transition is not None and transition.id == "t-triage"
    return transition


def _result(outputs: dict[str, Any]) -> StageResult:
    return StageResult(status=StageStatus.DONE, summary="triaged", outputs=outputs)


def _after_triage(engine: WorkflowEngine, last_outputs: dict[str, Any] | None, item: dict[str, Any]) -> str:
    """The transition taken from `triaged`, as the interpreter selects it (ADR 0331): the last stage's answer,
    with the work item's values of the names `item_values_needed` gives."""
    needed = engine.item_values_needed("triaged", "t-triage", last_outputs)
    values = when_values(last_outputs, {name: item[name] for name in needed if name in item})
    chosen = engine.select_transition("triaged", None, values)
    assert chosen is not None
    return str(chosen.id)


# The validator.


def test_a_when_on_an_optional_output_is_accepted() -> None:
    """Before: `when.unknown_output`, as no transition declared `duplicate_of` in `outputs`."""
    _workflow, errors = _parse(WORKFLOW)
    assert "when.unknown_output" not in errors
    assert errors == []


def test_a_when_on_a_name_no_list_declares_is_still_refused() -> None:
    text = WORKFLOW.replace("optional_outputs: [duplicate_of]", "optional_outputs: [duplicate]")
    _workflow, errors = _parse(text)
    assert "when.unknown_output" in errors


def test_the_same_name_in_both_lists_is_refused() -> None:
    text = WORKFLOW.replace("outputs: [size, risk]", "outputs: [size, risk, duplicate_of]")
    _workflow, errors = _parse(text)
    assert "optional_outputs.also_required" in errors


def test_an_optional_output_takes_an_inline_type() -> None:
    declared = "optional_outputs: [duplicate_of]"
    inline = WORKFLOW.replace(declared, f"{declared}\n    output_types: {{ duplicate_of: json }}")
    assert _parse(inline)[1] == []
    file = WORKFLOW.replace(declared, f"{declared}\n    output_types: {{ duplicate_of: pdf }}")
    assert "optional_outputs.file" in _parse(file)[1]


def test_an_optional_output_is_an_output_name() -> None:
    text = WORKFLOW.replace("optional_outputs: [duplicate_of]", "optional_outputs: [Duplicate-Of]")
    workflow, errors = _parse(text)
    assert workflow is None or errors, "a name a `when` could never read is refused"


def test_an_optional_output_may_be_described_in_artifacts() -> None:
    """`artifacts:` describes what a step produces: an optional output is one (ADR 0129)."""
    text = WORKFLOW.replace(
        "transitions:", "artifacts:\n  duplicate_of: { title: Duplicate of, show: facts }\ntransitions:"
    )
    assert "artifacts.undeclared" not in _parse(text)[1]


# What is required.


def test_an_absent_optional_output_is_never_missing(engine: WorkflowEngine) -> None:
    triage = _triage(engine)
    for answer in ({"size": "S", "risk": "low"}, {"size": "S", "risk": "low", "duplicate_of": None}):
        assert missing_outputs(list(triage.outputs), dict(triage.output_types), _result(answer)) == []
        decision = engine.after_stage(triage, _result(answer), attempts=0)
        assert decision.next_state == "triaged" and decision.accepted
        context = GateContext(result=_result(answer), expected_outputs=triage.outputs)
        gate = evaluate("outputs_present", context)
        assert gate.passed, gate.detail
    lacking = engine.after_stage(triage, _result({"duplicate_of": "PROJ-12"}), attempts=0)
    assert lacking.next_state != "triaged", "a required output is still required"


# The engine.


def test_a_duplicate_key_closes_the_work_item(engine: WorkflowEngine) -> None:
    answer = {"size": "S", "risk": "low", "duplicate_of": "PROJ-12"}
    assert _after_triage(engine, answer, {}) == "t-close-duplicate"


def test_no_duplicate_takes_the_default(engine: WorkflowEngine) -> None:
    for answer in ({"size": "S", "risk": "low"}, {"size": "S", "risk": "low", "duplicate_of": ""}):
        assert _after_triage(engine, answer, {}) == "t-to-spec"
    # `null`, as the interpreter holds it: `model_dump(exclude_none=True)` leaves the name out.
    null = _result({"size": "S", "risk": "low", "duplicate_of": None})
    written = null.outputs.model_dump(exclude_none=True)
    assert _after_triage(engine, written, {}) == "t-to-spec"


def test_a_silent_triage_never_reads_an_earlier_duplicate(engine: WorkflowEngine) -> None:
    """The triage may write `duplicate_of`: when it stays silent, an earlier pass's value of the work item
    never stands in for its answer (ADR 0331 §2), and the work item is not even asked for it."""
    answer = {"size": "S", "risk": "low"}
    assert "duplicate_of" in engine.declared_outputs("t-triage")
    assert engine.item_values_needed("triaged", "t-triage", answer) == []
    assert _after_triage(engine, answer, {"duplicate_of": "PROJ-3"}) == "t-to-spec"


def test_the_process_lists_the_optional_output_apart(engine: WorkflowEngine) -> None:
    from tranibor_core.dsl.process import to_process

    steps = {step["id"]: step for step in to_process(engine.wf)}
    assert steps["t-triage"]["outputs"] == ["size", "risk"]
    assert steps["t-triage"]["optional_outputs"] == ["duplicate_of"]


def test_the_artifact_flow_names_the_step_that_may_write_it(engine: WorkflowEngine) -> None:
    from tranibor_core.dsl.flow import artifact_flow

    flow = {entry["name"]: entry for entry in artifact_flow(engine.wf)}
    assert flow["duplicate_of"]["origin"] == "step"
    assert flow["duplicate_of"]["produced_by"] == ["t-triage"]


def test_two_steps_of_a_group_never_write_the_same_optional_output() -> None:
    """Steps that start together (ADR 0330): the next step would read whichever ended last."""
    group = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: reviews, version: 1 }
actors:
  platform: { type: system }
  reviewer: { type: agent, role: review, model: "profile:standard" }
  security_reviewer: { type: agent, role: review, model: "profile:standard" }
states:
  documented: { display: Documented }
  secured: { display: Secured }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-review, from: documented, to: secured, by: reviewer, outputs: [review_markdown, note] }
  - id: t-security-review
    from: documented
    to: secured
    by: security_reviewer
    outputs: [security_review_markdown]
    optional_outputs: [NAME]
  - { id: t-ship, from: secured, to: done, by: platform }
parallel:
  - { from: documented, steps: [t-review, t-security-review], join: secured }
"""
    assert _parse(group.replace("NAME", "security_note"))[1] == []
    assert "parallel.output_clash" in _parse(group.replace("NAME", "note"))[1]
