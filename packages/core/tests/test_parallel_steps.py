"""Steps that start together from one state (S101-05, ADR 0330): the DSL's rules and the decision at the join.

The interpreter's behaviour is proven in `apps/orchestrator/tests/test_parallel_steps.py`; here, what the
validator refuses, where the work item goes once every step has ended, and that a rename keeps the group.
"""

from __future__ import annotations

import pytest
from tranibor_contracts import Workflow
from tranibor_core import Decision, ValidationError, parse_workflow
from tranibor_core.dsl.edition import edit
from tranibor_core.dsl.parallel import after_parallel, parallel_steps

DOC = """
apiVersion: tranibor/v1
kind: Workflow
metadata: {{ name: reviews, version: 1 }}
actors:
  platform: {{ type: system }}
  reviewer: {{ type: agent, role: review, model: "profile:standard" }}
  security_reviewer: {{ type: agent, role: review, model: "profile:standard" }}
  responder: {{ type: agent, role: implement, model: "profile:standard" }}
  lead: {{ type: human, group: maintainers }}
states:
  documented: {{ display: Documented }}
  secured: {{ display: Secured }}
  addressing_review: {{ display: Addressing the review }}
  done: {{ display: Done, terminal: true }}
  needs_human: {{ display: Needs a human, kind: wait }}
transitions:
  - id: t-review
    from: documented
    to: secured
    by: {review_by}
    outputs: [review_markdown, verdict]
    on_changes_requested: {{ to: addressing_review, max_attempts: 2, escalate_to: needs_human }}
  - id: t-security-review
    from: documented
    to: {security_to}
    by: security_reviewer
    outputs: [security_review_markdown, {security_verdict}]
    on_changes_requested: {{ to: addressing_review, max_attempts: 2, escalate_to: needs_human }}
{extra_transitions}
  - id: t-address
    from: addressing_review
    to: documented
    by: responder
    on_fail: {{ to: addressing_review, max_attempts: 2, escalate_to: needs_human }}
  - {{ id: t-ship, from: secured, to: done, by: platform }}
  - {{ id: t-drop, from: needs_human, to: done, by: lead }}
parallel:
  - {{ from: {group_from}, steps: {steps}, join: secured }}
"""

DEFAULTS = {
    "review_by": "reviewer",
    "security_to": "secured",
    "security_verdict": "security_verdict",
    "extra_transitions": "",
    "group_from": "documented",
    "steps": "[t-review, t-security-review]",
}


def _document(**changes: str) -> str:
    return DOC.format(**{**DEFAULTS, **changes})


def _codes(**changes: str) -> list[str]:
    try:
        _workflow, report = parse_workflow(_document(**changes), strict=False)
    except ValidationError as refused:
        return [i.code for i in refused.issues]
    return [i.code for i in report.errors]


def _workflow() -> Workflow:
    workflow, _ = parse_workflow(_document())
    return workflow


def test_a_review_and_a_security_review_side_by_side_are_valid() -> None:
    assert _codes() == []


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"security_verdict": "verdict"}, "parallel.output_clash"),
        ({"security_to": "done"}, "parallel.step_route"),
        ({"review_by": "lead"}, "parallel.step_actor"),
        ({"steps": "[t-review, t-nowhere]"}, "parallel.step_unknown"),
        ({"group_from": "limbo"}, "parallel.state_unknown"),
        (
            {"extra_transitions": "  - { id: t-skip, from: documented, to: done, by: platform }"},
            "parallel.competing_default",
        ),
    ],
)
def test_the_validator_refuses(changes: dict[str, str], code: str) -> None:
    assert code in _codes(**changes)


def test_a_conditional_step_is_refused() -> None:
    conditional = _document().replace(
        "    by: security_reviewer\n", "    by: security_reviewer\n    when: { verdict: approve }\n"
    )
    _workflow, report = parse_workflow(conditional, strict=False)
    assert "parallel.step_conditional" in [i.code for i in report.errors]


def test_a_conditional_exit_beside_the_group_is_kept() -> None:
    """A `when` exit of the same state is taken when it holds, the group otherwise (ADR 0106)."""
    beside = "  - { id: t-skip, from: documented, to: done, by: platform, when: { verdict: approve } }"
    assert _codes(extra_transitions=beside) == []


@pytest.mark.parametrize(
    "steps",
    ["[t-review]", "[t-review, t-review]", "[a, b, c, d, e]"],
)
def test_the_contract_bounds_the_steps(steps: str) -> None:
    assert any(code.startswith("schema.") for code in _codes(steps=steps))


def test_a_selected_step_starts_its_whole_group_in_the_group_s_order() -> None:
    workflow = _workflow()
    security = next(t for t in workflow.transitions if t.id == "t-security-review")
    found = parallel_steps(workflow, security)
    assert found is not None
    group, steps = found
    assert group.join == "secured"
    assert [t.id for t in steps] == ["t-review", "t-security-review"]
    alone = next(t for t in workflow.transitions if t.id == "t-address")
    assert parallel_steps(workflow, alone) is None


def test_every_step_passed_joins() -> None:
    workflow = _workflow()
    group, steps = parallel_steps(workflow, workflow.transitions[0]) or (None, [])
    assert group is not None
    passed = [(t, Decision(t.to, reason=f"{t.id} ok", accepted=True)) for t in steps]
    decided, decision = after_parallel(group, passed)
    assert decision.next_state == "secured" and decision.accepted
    assert "t-review: t-review ok" in decision.reason and "t-security-review" in decision.reason
    assert decided is steps[0]


def test_the_first_step_that_did_not_pass_decides_in_the_group_s_order() -> None:
    workflow = _workflow()
    group, (review, security) = parallel_steps(workflow, workflow.transitions[0]) or (None, [])
    assert group is not None
    changes = Decision("addressing_review", retried=True, reason="failing gates: outputs_in")
    question = Decision("needs_human", reason="the agent asks a person to arbitrate")
    approved = Decision("secured", reason="ok", accepted=True)
    assert after_parallel(group, [(review, approved), (security, changes)]) == (security, changes)
    assert after_parallel(group, [(review, changes), (security, question)]) == (review, changes)
    # Pending gates send the work item back where it started, not accepted: the group runs again.
    pending = Decision("documented", reason="pending gates: ci_green")
    assert after_parallel(group, [(review, pending), (security, approved)]) == (review, pending)


def test_renaming_a_state_renames_it_in_the_group() -> None:
    renamed = edit(_document(), [{"op": "rename_state", "from": "documented", "to": "written"}]).yaml
    workflow, report = parse_workflow(renamed)
    assert report.errors == []
    assert workflow.parallel is not None and workflow.parallel[0].from_ == "written"
    joined = edit(_document(), [{"op": "rename_state", "from": "secured", "to": "reviewed"}]).yaml
    workflow, _ = parse_workflow(joined)
    assert workflow.parallel is not None and workflow.parallel[0].join == "reviewed"


def test_the_graph_marks_the_steps_that_run_together() -> None:
    from tranibor_core.dsl import to_graph

    nominal = {e["id"]: e for e in to_graph(_workflow())["edges"] if e["kind"] == "nominal"}
    assert nominal["t-review"]["parallel"] is True
    assert nominal["t-security-review"]["parallel"] is True
    assert "parallel" not in nominal["t-address"]
