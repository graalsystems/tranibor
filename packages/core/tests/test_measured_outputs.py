"""The outputs the platform measures on a step, read by `when` (S101-04, ADR 0329 §1).

`changed_code`, `changed_tests` and `changed_docs` are measured by the runner from git and handed to a
transition's `when` as outputs of the step. An agent can neither write nor suppress them, and a workflow
reads them without declaring them, and may not declare them.
"""

from __future__ import annotations

from typing import Any

from tranibor_contracts import Evidence, StageResult, StageStatus
from tranibor_core import ValidationError, WorkflowEngine, parse_workflow
from tranibor_core.dsl.measured import (
    MEASURED_OUTPUTS,
    carries_measured_outputs,
    outputs_with_measured,
    stage_outputs,
    stored_outputs,
)

ROUND = """
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: round, version: 1 }
initial: addressing
actors:
  responder: { type: agent, role: implement }
  platform: { type: system }
states:
  addressing: { display: Addressing }
  addressed: { display: Addressed }
  implemented: { display: Coded, terminal: true }
  documented: { display: Documented, terminal: true }
transitions:
  - { id: t-address, from: addressing, to: addressed, by: responder }
  - { id: t-back, from: addressed, to: documented, by: platform, when: { changed_code: false } }
  - { id: t-retest, from: addressed, to: implemented, by: platform }
"""


def _result(outputs: dict[str, Any] | None = None, **facts: bool) -> StageResult:
    return StageResult(
        status=StageStatus.DONE,
        summary="done",
        outputs=outputs or {},
        evidence=Evidence(facts=dict(facts) or None, measured=sorted(f"facts.{name}" for name in facts)),
    )


def _codes(text: str) -> list[str]:
    try:
        _workflow, report = parse_workflow(text, strict=False)
    except ValidationError as exc:
        return [i.code for i in exc.issues]
    return [i.code for i in report.errors]


def test_the_measured_outputs_are_the_three_kinds() -> None:
    assert MEASURED_OUTPUTS == ("changed_code", "changed_tests", "changed_docs")


def test_a_workflow_reads_a_measured_output_without_declaring_it() -> None:
    workflow, report = parse_workflow(ROUND)
    assert report.valid, report.errors
    engine = WorkflowEngine(workflow)
    docs_only = stage_outputs(_result(changed_code=False, changed_tests=False, changed_docs=True))
    code = stage_outputs(_result(changed_code=True, changed_tests=False, changed_docs=False))
    assert engine.select_transition("addressed", outputs=docs_only).id == "t-back"  # type: ignore[union-attr]
    assert engine.select_transition("addressed", outputs=code).id == "t-retest"  # type: ignore[union-attr]
    assert engine.select_transition("addressed", outputs=None).id == "t-retest"  # type: ignore[union-attr]


def test_no_step_may_declare_a_measured_output() -> None:
    declared = ROUND.replace(
        "{ id: t-address, from: addressing, to: addressed, by: responder }",
        "{ id: t-address, from: addressing, to: addressed, by: responder, outputs: [changed_code] }",
    )
    assert "outputs.measured" in _codes(declared)
    assert "outputs.measured" not in _codes(ROUND)


def test_an_agent_s_value_under_a_measured_name_is_dropped() -> None:
    lying = _result({"changed_code": False, "note": "x"}, changed_code=True)
    assert stage_outputs(lying) == {"note": "x", "changed_code": True}
    # Written without being measured (a runner older than ADR 0329): not read at all.
    unmeasured = _result({"changed_code": False})
    assert carries_measured_outputs(unmeasured)
    assert stage_outputs(unmeasured) is None


def test_a_fact_not_marked_measured_or_not_a_boolean_is_not_read() -> None:
    assert outputs_with_measured({}, {"changed_code": False}, []) is None
    assert outputs_with_measured({}, {"changed_code": "false"}, ["facts.changed_code"]) is None


def test_a_result_without_them_is_read_as_before() -> None:
    plain = _result({"verdict": "approve"})
    assert not carries_measured_outputs(plain)
    assert stage_outputs(plain) == {"verdict": "approve"}


def test_a_stored_result_is_read_the_same_way() -> None:
    lying = _result({"changed_code": False, "note": None}, changed_code=True, changed_docs=False)
    assert stored_outputs(lying.model_dump(mode="json", by_alias=True)) == {
        "changed_code": True,
        "changed_docs": False,
    }
    assert stored_outputs(None) is None
    assert stored_outputs({"outputs": "not a mapping", "evidence": []}) is None
