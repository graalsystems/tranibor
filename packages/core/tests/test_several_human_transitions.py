"""A waiting state may declare several human transitions, and the engine offers them all (#2110, ADR 0320)."""

from __future__ import annotations

from tranibor_core import WorkflowEngine, parse_workflow

AWARD_OR_NOT = """apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: award-or-not
  version: 1
  inputs:
    type: object
    properties:
      supplier: { type: string }
      no_award_reason: { type: string }
initial: tiered
actors:
  buyer: { type: human, group: buyers }
  committee: { type: human, group: purchasing-committee }
  scorer: { type: agent, role: triage, model: "profile:standard" }
states:
  tiered: { display: Tiered }
  awaiting_buyer: { display: The buyer decides, kind: wait }
  awarded: { display: Awarded, terminal: true }
  not_awarded: { display: Not awarded, terminal: true }
  escalated: { display: Escalated, terminal: true }
transitions:
  - { id: t-route, from: tiered, to: awaiting_buyer, by: scorer, outputs: [tier] }
  - id: t-award
    from: awaiting_buyer
    to: awarded
    by: buyer
    task: { title: Award, form: { type: object, properties: { supplier: { type: string } } } }
  - id: t-no-award
    from: awaiting_buyer
    to: not_awarded
    by: buyer
    task: { title: No award, form: { type: object, properties: { no_award_reason: { type: string } } } }
  - { id: t-escalate, from: awaiting_buyer, to: escalated, by: buyer, when: { tier: committee } }
  - { id: t-overrule, from: awaiting_buyer, to: awarded, by: committee }
"""


def test_the_validator_accepts_several_human_transitions_out_of_one_state() -> None:
    workflow, report = parse_workflow(AWARD_OR_NOT)
    assert report.errors == []
    assert not [issue for issue in report.warnings if "awaiting_buyer" in issue.message]
    assert workflow.metadata.name == "award-or-not"


def test_the_engine_offers_every_human_transition_of_the_actor_whose_condition_holds() -> None:
    """`t-overrule` is the committee's: the buyer's request never offers it."""
    workflow, _ = parse_workflow(AWARD_OR_NOT)
    engine = WorkflowEngine(workflow)
    first = engine.select_transition("awaiting_buyer")
    assert first is not None and first.id == "t-award"
    assert [t.id for t in engine.human_choices("awaiting_buyer", first)] == ["t-award", "t-no-award"]
    committee = {"tier": "committee"}
    assert [t.id for t in engine.human_choices("awaiting_buyer", first, committee)] == [
        "t-award",
        "t-no-award",
        "t-escalate",
    ]
