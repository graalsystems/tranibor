"""Where a transition's `when` reads its values (S101-06, ADR 0331): the last stage's answer first, the work
item's values for the names that answer does not hold, and nothing for a name found in neither."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_core import WorkflowEngine
from tranibor_core.dsl import parse_workflow
from tranibor_core.dsl.when_values import MAX_TEXT_VALUE, is_a_when_value, item_values_needed, when_values

#: Its approved state is not named `pr_approved`: a platform step into a `pr_` state opens a pull request (the
#: name's effect, #175), a step effect of the `software-delivery` plugin, which the core alone refuses.
WORKFLOW = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: pull-request-route, version: 1 }
initial: inbox
actors:
  triager: { type: agent, role: triage, model: "profile:cheap" }
  reviewer: { type: agent, role: review, model: "profile:standard" }
  platform: { type: system }
  maintainers: { type: human, group: maintainers }
states:
  inbox: { display: To triage }
  triaged: { display: Triaged }
  awaiting_pr_approval: { display: Pull request to approve, kind: wait }
  approved: { display: Approved }
  sent_back: { display: Sent back }
  integrated: { display: Merged, terminal: true }
transitions:
  - { id: t-triage, from: inbox, to: triaged, by: triager, outputs: [size, risk] }
  - { id: t-review, from: triaged, to: awaiting_pr_approval, by: reviewer, outputs: [verdict, done] }
  - { id: t-again, from: awaiting_pr_approval, to: sent_back, by: platform, when: { done: false } }
  - { id: t-auto, from: awaiting_pr_approval, to: approved, by: platform, when: { risk: low, size: S } }
  - { id: t-approve-pr, from: awaiting_pr_approval, to: approved, by: maintainers }
  - { id: t-back, from: sent_back, to: triaged, by: platform }
  - { id: t-merge, from: approved, to: integrated, by: platform }
"""


@pytest.fixture
def engine() -> WorkflowEngine:
    workflow, _ = parse_workflow(WORKFLOW)
    return WorkflowEngine(workflow)


def _route(engine: WorkflowEngine, last_outputs: dict[str, Any] | None, item: dict[str, Any]) -> str | None:
    """The transition taken from the pull request, as the interpreter selects it: the work item asked only
    for the names `item_values_needed` gives."""
    needed = engine.item_values_needed("awaiting_pr_approval", "t-review", last_outputs)
    values = when_values(last_outputs, {name: item[name] for name in needed if name in item})
    chosen = engine.select_transition("awaiting_pr_approval", None, values)
    return chosen.id if chosen else None


def test_the_triage_risk_routes_the_pull_request(engine: WorkflowEngine) -> None:
    review = {"verdict": "approve", "done": True}
    assert _route(engine, review, {"risk": "low", "size": "S"}) == "t-auto"
    assert _route(engine, review, {"risk": "high", "size": "S"}) == "t-approve-pr"
    assert _route(engine, review, {"risk": "low", "size": "M"}) == "t-approve-pr"
    assert _route(engine, review, {"size": "S"}) == "t-approve-pr", "a missing value never matches"


def test_without_the_work_item_s_values_the_review_s_answer_alone_never_routes_on_risk(
    engine: WorkflowEngine,
) -> None:
    """ADR 0106 as it was: the last stage's answer alone. The low-risk route was unreachable."""
    chosen = engine.select_transition("awaiting_pr_approval", None, {"verdict": "approve", "done": True})
    assert chosen is not None and chosen.id == "t-approve-pr"


def test_a_name_the_last_step_declares_is_its_answer_alone(engine: WorkflowEngine) -> None:
    """The review declares `done` and stays silent: an earlier `done: false` of the work item never stands in
    for it (ADR 0106 §3); the work item is asked for `risk` and `size` only."""
    assert engine.item_values_needed("awaiting_pr_approval", "t-review", {"verdict": "approve"}) == [
        "risk",
        "size",
    ]
    assert (
        _route(engine, {"verdict": "approve"}, {"done": False, "risk": "high", "size": "S"}) == "t-approve-pr"
    )


def test_the_last_stage_s_answer_wins_over_the_work_item_s_value() -> None:
    assert when_values({"risk": "high"}, {"risk": "low", "size": "S"}) == {"risk": "high", "size": "S"}
    assert when_values(None, None) is None
    assert when_values(None, {"summary": "x" * (MAX_TEXT_VALUE + 1)}) is None


def test_nothing_is_asked_of_the_work_item_when_the_last_step_holds_every_name(
    engine: WorkflowEngine,
) -> None:
    """A workflow whose `when` reads only its last stage's answer selects as before, with no read."""
    workflow, _ = parse_workflow(WORKFLOW)
    exits = workflow.transitions_from("awaiting_pr_approval")
    assert item_values_needed(exits, {"done", "risk", "size"}, None) == []
    assert item_values_needed(exits, set(), {"done": True, "risk": "low", "size": "S"}) == []
    assert engine.item_values_needed("integrated", "t-review", None) == []


def test_a_step_the_workflow_no_longer_has_declares_nothing(engine: WorkflowEngine) -> None:
    assert engine.declared_outputs("t-renamed") == []
    assert engine.declared_outputs(None) == []
    assert engine.declared_outputs("t-triage") == ["size", "risk"]


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        ("low", True),
        (0.8, True),
        (3, True),
        (False, True),
        ("", False),
        ("  ", False),
        ("x" * (MAX_TEXT_VALUE + 1), False),
        (float("nan"), False),
        (float("inf"), False),
        (["low"], False),
        ({"level": "low"}, False),
        (None, False),
    ],
)
def test_a_when_value_is_a_single_value(value: Any, kept: bool) -> None:
    assert is_a_when_value(value) is kept
