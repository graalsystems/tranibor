# SPDX-License-Identifier: Apache-2.0
"""A workflow declares that an output is published to an audience when its step ends (S95-12, ADR 0295 §14):
what the document alone can refuse, and which decisions of the engine mean "the step was accepted"."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator
from tranibor_contracts import StageResult, StageStatus, Transition, Workflow, load_schema
from tranibor_core import parse_workflow
from tranibor_core.dsl import WorkflowEngine
from tranibor_core.dsl.edition import edit
from tranibor_core.dsl.publications import Audience, audiences_of
from tranibor_core.errors import ValidationError
from tranibor_core.gates import GateOutcome

WORKFLOW = """\
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: monthly-report, version: 1, description: "A report a person approves" }
actors:
  writer: { type: agent, role: refiner, model: profile:standard }
  approver: { type: human, group: maintainers, sla_hours: 48 }
  clock: { type: system }
states:
  todo: { display: "To write", kind: work }
  written: { display: "Written", kind: wait }
  filed: { display: "Approved", kind: work }
  done: { display: "Filed", kind: terminal, terminal: true }
defaults: { from_any_agent_state: { on_question: written } }
transitions:
  - id: write
    from: todo
    to: written
    by: writer
    outputs: [report, deck, grade]
    output_types: { deck: pptx }
    on_fail: { to: todo, max_attempts: 2, escalate_to: done }
    # what the readers get
    publish:
      report: { to: [project, { group: "finance-readers" }] }
  - id: approve
    from: written
    to: filed
    by: approver
    on_reject: todo
  - { id: file, from: filed, to: done, by: clock }
artifacts:
  grade: { type: level, scale: verdict }
"""


def _codes(text: str) -> list[str]:
    try:
        _workflow, report = parse_workflow(text, strict=False)
    except ValidationError as error:
        return [issue.code for issue in error.issues]
    return [issue.code for issue in report.errors]


def _with(key: str, publish: dict[str, Any]) -> str:
    """The workflow whose transition `key` alone publishes `publish`."""
    document = yaml.safe_load(WORKFLOW)
    for transition in document["transitions"]:
        transition.pop("publish", None)
        if transition["id"] == key:
            transition["publish"] = publish
    return yaml.safe_dump(document, sort_keys=False)


def _step(text: str, key: str) -> Transition:
    workflow = Workflow.model_validate(yaml.safe_load(text))
    return next(t for t in workflow.transitions if t.key == key)


def test_an_output_is_published_to_a_project_a_group_and_the_organisation() -> None:
    assert _codes(WORKFLOW) == []
    everyone = {"to": ["organisation", {"group": "{project}-readers"}, "project", "project"]}
    text = _with("approve", {"report": everyone, "deck": {"to": ["project"]}})
    assert _codes(text) == [], "a person's step publishes what was produced before it"
    assert audiences_of((_step(text, "approve").publish or {})["report"], "atlas") == [
        Audience("org"),
        Audience("group", "atlas-readers"),
        Audience("project"),
    ]


@pytest.mark.parametrize(
    ("key", "publish", "code"),
    [
        ("write", {"minutes": {"to": ["project"]}}, "publish.undeclared"),
        ("approve", {"minutes": {"to": ["project"]}}, "publish.undeclared"),
        # the platform's own step has no output of its own and nobody approved anything there
        ("file", {"report": {"to": ["project"]}}, "publish.undeclared"),
        ("write", {"grade": {"to": ["project"]}}, "publish.type"),
        ("approve", {"attachments": {"to": ["project"]}}, "publish.type"),  # handed to the ticket
        ("approve", {"diff": {"to": ["project"]}}, "publish.type"),
        ("write", {"report": {"to": [{"group": "{team}-readers"}]}}, "publish.group"),
        ("write", {"report": {"to": [{"group": "  "}]}}, "publish.group"),
    ],
)
def test_what_the_document_alone_refuses(key: str, publish: dict[str, Any], code: str) -> None:
    assert code in _codes(_with(key, publish))


@pytest.mark.parametrize(
    "publish",
    [
        {"report": {"to": [{"user": "ada@northwind.dev"}]}},
        {"report": {"to": ["ada@northwind.dev"]}},
        {"report": {"to": ["public"]}},
        {"report": {"to": []}},
        {"report": {}},
        {},
    ],
)
def test_a_person_the_outside_and_nobody_are_no_audience(publish: dict[str, Any]) -> None:
    """Refused by the model and by the schema alike: what an editor checks is what the platform checks."""
    text = _with("write", publish)
    assert _codes(text) != []
    assert list(Draft202012Validator(load_schema("workflow.schema.json")).iter_errors(yaml.safe_load(text)))


def test_the_schema_takes_the_declaration() -> None:
    validator = Draft202012Validator(load_schema("workflow.schema.json"))
    assert [error.message for error in validator.iter_errors(yaml.safe_load(WORKFLOW))] == []


def test_publishing_before_the_approval_is_said() -> None:
    _workflow, report = parse_workflow(WORKFLOW, strict=False)
    assert "publish.before_approval" in [issue.code for issue in report.warnings]
    _workflow, report = parse_workflow(_with("approve", {"report": {"to": ["project"]}}), strict=False)
    assert "publish.before_approval" not in [issue.code for issue in report.warnings]
    document = yaml.safe_load(_with("approve", {"report": {"to": ["project"]}}))
    document["transitions"][2]["by"] = "approver"  # a second person: what the first approved is approved
    _workflow, report = parse_workflow(yaml.safe_dump(document, sort_keys=False), strict=False)
    assert "publish.before_approval" not in [issue.code for issue in report.warnings]


def test_a_workflow_without_the_key_is_stored_as_it_was() -> None:
    workflow = Workflow.model_validate(yaml.safe_load(_without()))
    assert "publish" not in workflow.model_dump_json(by_alias=True, exclude_none=True)


def _without() -> str:
    document = yaml.safe_load(WORKFLOW)
    del document["transitions"][0]["publish"]
    return yaml.safe_dump(document, sort_keys=False)


def test_an_edit_of_the_console_keeps_the_declaration() -> None:
    """The console edits a workflow by grafts in its text: `publish` and its comment stay as written, also
    when the step itself is edited."""
    edited = edit(
        WORKFLOW,
        [
            {"op": "set_transition", "id": "write", "field": "timeout_hours", "value": 4},
            {"op": "rename_state", "from": "written", "to": "drafted"},
        ],
    ).yaml
    assert "# what the readers get" in edited
    assert _step(edited, "write").publish == _step(WORKFLOW, "write").publish
    assert _step(edited, "write").timeout_hours == 4


# -- which decisions mean the step was accepted ---------------------------------------------------------


def _result(status: StageStatus = StageStatus.DONE, reason: str | None = None) -> StageResult:
    outputs = {"report": "# Report", "deck": None, "grade": "approve"}
    return StageResult.model_validate(
        {"status": status, "summary": "written", "reason": reason, "outputs": outputs}
    )


def test_only_an_accepted_result_and_an_approval_are_accepted() -> None:
    """A question sends the ticket to `written`, the very state the step leads to: the state alone does not
    say that the result was accepted."""
    engine = WorkflowEngine(Workflow.model_validate(yaml.safe_load(WORKFLOW)))
    write, approve = _step(WORKFLOW, "write"), _step(WORKFLOW, "approve")

    def after(result: StageResult, *outcomes: GateOutcome) -> Any:
        return engine.after_stage(write, result, 0, list(outcomes), require_outputs=False)

    assert after(_result()).accepted
    question = after(_result(StageStatus.NEEDS_HUMAN, "which period?"))
    assert (question.next_state, question.accepted) == ("written", False)
    assert not after(_result(StageStatus.FAILED, "crashed")).accepted
    assert not after(_result(), GateOutcome("outputs_present", False)).accepted
    assert not after(_result(), GateOutcome("outputs_present", False, pending=True)).accepted
    assert not engine.after_stage(write, _result(), 0, []).accepted, "a declared output is missing"
    assert engine.after_human(approve, True).accepted
    assert not engine.after_human(approve, False).accepted
