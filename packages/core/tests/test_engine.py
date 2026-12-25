"""DSL engine: deterministic selection and what follows a stage."""

from __future__ import annotations

import pytest
from tranibor_contracts import Evidence, StageResult, StageStatus
from tranibor_core import GateOutcome, WorkflowEngine, load_template, parse_workflow
from tranibor_core.gates import ASKS_A_PERSON

#: A transition a carrier takes (`via:`), as no shipped workflow has any more (S58-29).
CARRIED = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: carried, version: 1 }
actors:
  platform: { type: system }
states:
  open: { display: Open, kind: wait }
  merged: { display: Merged }
  live: { display: Live, terminal: true, production: true }
  needs_human: { display: Needs a human, kind: wait }
transitions:
  - { id: t-merge, from: open, to: merged, by: platform, does: merge_pr }
  - { id: t-live, from: merged, to: live, via: release_train, train: { env: prod } }
defaults:
  from_any_agent_state: { on_question: needs_human }
"""


@pytest.fixture
def simple() -> WorkflowEngine:
    return WorkflowEngine(load_template("default-simple"))


@pytest.fixture
def auto() -> WorkflowEngine:
    return WorkflowEngine(load_template("full-auto"))


def done(summary: str = "fait") -> StageResult:
    return StageResult(
        status=StageStatus.DONE,
        summary=summary,
        evidence=Evidence(tests_passed=True, tests_run=10),
    )


def test_select_transition_is_deterministic(simple: WorkflowEngine) -> None:
    for _ in range(5):
        assert simple.select_transition("inbox").id == "t-refine"
        assert simple.select_transition("ready").id == "t-implement"
        assert simple.select_transition("pr_open").id == "t-merge"


def test_select_transition_prefers_explicit_outcome(auto: WorkflowEngine) -> None:
    assert auto.select_transition("pr_open").id == "t-merge"
    assert auto.select_transition("pr_open", "t-merge").id == "t-merge"
    # The repairer starts from `fixing_ci`, where `t-merge` sends a red CI (#284): there it is the only
    # candidate, chosen with or without a result; from `pr_open`, it never was.
    assert auto.select_transition("fixing_ci").id == "t-fix-ci"
    assert auto.select_transition("fixing_ci", "ci_failed").id == "t-fix-ci"


def test_select_transition_skips_repair_roles_by_default(auto: WorkflowEngine) -> None:
    """`fix_ci` and `address_review` only fire on an explicit result."""
    transition = auto.select_transition("pr_open")
    assert auto.agent_of(transition) is None  # t-merge is carried by the system


def test_select_transition_none_on_terminal(simple: WorkflowEngine) -> None:
    assert simple.select_transition("merged") is None
    assert simple.is_terminal("merged")


def test_actor_kinds(simple: WorkflowEngine) -> None:
    assert simple.actor_kind(simple.select_transition("inbox")) == "agent"
    assert simple.actor_kind(simple.select_transition("awaiting_spec_approval")) == "human"
    assert simple.actor_kind(simple.select_transition("verifying")) == "system"


def test_after_stage_moves_forward(simple: WorkflowEngine) -> None:
    t = simple.select_transition("ready")
    decision = simple.after_stage(t, done(), attempts=0, gate_outcomes=[GateOutcome("scope_respected", True)])
    assert decision.next_state == "in_progress"
    assert not decision.retried


def test_after_stage_retries_then_escalates(simple: WorkflowEngine) -> None:
    t = simple.select_transition("ready")
    failed = StageResult(status=StageStatus.FAILED, summary="crash", reason="agent_error")
    first = simple.after_stage(t, failed, attempts=0)
    assert first.next_state == "ready" and first.retried
    second = simple.after_stage(t, failed, attempts=1)
    assert second.next_state == "ready" and second.retried
    third = simple.after_stage(t, failed, attempts=2)
    assert third.next_state == "needs_human" and third.escalated


def test_after_stage_blocking_gate_retries(simple: WorkflowEngine) -> None:
    t = simple.select_transition("ready")
    decision = simple.after_stage(
        t, done(), attempts=0, gate_outcomes=[GateOutcome("scope_respected", False, detail="2 fichiers")]
    )
    assert decision.retried
    assert "scope_respected" in decision.reason


def test_a_verdict_that_asks_a_person_is_never_retried(simple: WorkflowEngine) -> None:
    """No agent can add a CI to a project: neither `on_fail`'s step nor another attempt is tried."""
    t = simple.select_transition("ready")
    asks = GateOutcome("ci_green", False, detail="no check", annotations=[ASKS_A_PERSON])
    for decision in (
        simple.after_stage(t, done(), attempts=0, gate_outcomes=[asks]),
        simple.after_gates(t, [asks], attempts=0),
    ):
        assert decision.next_state == "needs_human" and decision.escalated and not decision.retried
        assert "no check" in decision.reason


def test_after_stage_pending_gate_waits(simple: WorkflowEngine) -> None:
    t = simple.select_transition("ready")
    decision = simple.after_stage(
        t, done(), attempts=0, gate_outcomes=[GateOutcome("ci_green", False, pending=True)]
    )
    assert decision.next_state == "ready"
    assert "pending" in decision.reason


def test_a_failed_guarantee_of_a_system_transition_says_why(auto: WorkflowEngine) -> None:
    """The reason is the timeline's only word on a platform step (S100-06): the guarantee's name alone left a
    person with "failing gates: action_succeeded" and nothing to act on."""
    transition = auto.select_transition("pr_open")
    refused = GateOutcome("action_succeeded", False, detail="acme/post: forbidden\n  (not turned on)")
    long = GateOutcome("ci_green", False, detail="x" * 1000)
    silent = GateOutcome("signed", False)
    reason = auto.after_gates(transition, [refused, long, silent], attempts=99).reason
    assert "failing gates: action_succeeded (acme/post: forbidden (not turned on)), ci_green (xxx" in reason
    assert reason.count("x") < 450 and "signed" in reason and "signed (" not in reason


def test_needs_human_uses_defaults(simple: WorkflowEngine) -> None:
    t = simple.select_transition("ready")
    result = StageResult(status=StageStatus.NEEDS_HUMAN, summary="question", reason="question")
    assert simple.after_stage(t, result, attempts=0).next_state == "needs_human"


def test_budget_exceeded_routes_to_default_state(simple: WorkflowEngine) -> None:
    t = simple.select_transition("ready")
    result = StageResult(status=StageStatus.FAILED, summary="budget", reason="budget")
    assert simple.after_stage(t, result, attempts=0).next_state == "needs_human"


def _without_defaults(engine: WorkflowEngine, *attrs: str) -> WorkflowEngine:
    wf = engine.wf.model_copy(deep=True)
    assert wf.defaults is not None and wf.defaults.from_any_agent_state is not None
    for attr in attrs:
        setattr(wf.defaults.from_any_agent_state, attr, None)
    return WorkflowEngine(wf)


def test_budget_exceeded_never_retries(simple: WorkflowEngine) -> None:
    """S27-01: without `on_budget_exceeded`, a budget stop goes to `on_question` — never to a retry,
    which would mint a fresh key at the full stage budget."""
    engine = _without_defaults(simple, "on_budget_exceeded")
    t = engine.select_transition("ready")
    decision = engine.after_budget_exceeded(t, "key spent")
    assert decision.next_state == "needs_human"
    assert decision.escalated and not decision.retried
    assert decision.reason == "budget: key spent"


def test_budget_exceeded_without_any_default_escalates(simple: WorkflowEngine) -> None:
    engine = _without_defaults(simple, "on_budget_exceeded", "on_question")
    t = engine.select_transition("ready")
    assert engine.after_budget_exceeded(t).next_state == "needs_human"  # `escalate_to` of t-implement
    sans_retry = t.model_copy(update={"on_fail": None})
    assert engine.after_budget_exceeded(sans_retry).next_state == "ready"  # its own `from`


def test_a_subscription_stop_escalates_only_where_nothing_runs_by_itself(simple: WorkflowEngine) -> None:
    """S89-23, ADR 0264 §8: a stage its person's subscription stopped goes to the question state first.
    Without one, it takes `escalate_to` when a person acts there (`needs_human`), and holds where it started
    when an agent's step leaves that state (`refining`, `t-refine-again`): nothing refuses that run, as a
    reservation refuses a run over budget, and it would start at once on the same sign-out or limit."""
    t = simple.select_transition("ready")
    assert t.on_fail is not None and t.on_fail.escalate_to == "needs_human"
    to_an_agent = t.model_copy(update={"on_fail": t.on_fail.model_copy(update={"escalate_to": "refining"})})
    assert simple.after_subscription_stopped(to_an_agent, "subscription_limit").next_state == "needs_human"

    engine = _without_defaults(simple, "on_question")
    decision = engine.after_subscription_stopped(t, "subscription_limit: resets 3pm")
    assert (decision.next_state, decision.escalated, decision.retried) == ("needs_human", True, False)
    assert decision.reason == "subscription_limit: resets 3pm"
    held = engine.after_subscription_stopped(to_an_agent, "subscription_login_required")
    assert (held.next_state, held.escalated, held.retried) == ("ready", True, False)
    sans_retry = t.model_copy(update={"on_fail": None})
    assert engine.after_subscription_stopped(sans_retry, "subscription_limit").next_state == "ready"


def test_after_human_approval_and_rejection(simple: WorkflowEngine) -> None:
    t = simple.select_transition("awaiting_spec_approval")
    assert simple.after_human(t, approved=True).next_state == "ready"
    assert simple.after_human(t, approved=False).next_state == "refining"


def test_after_the_train_a_stored_version_boarded() -> None:
    engine = WorkflowEngine(parse_workflow(CARRIED, strict=False)[0])
    t = engine.select_transition("merged")
    assert engine.actor_kind(t) == "train"
    assert engine.after_carrier(t, ok=True).next_state == "live"
    rollback = engine.after_carrier(t, ok=False)
    assert rollback.escalated and rollback.next_state == "needs_human"


def test_migration_requires_known_state(simple: WorkflowEngine) -> None:
    other = load_template("advanced")
    assert simple.can_migrate_to(other, "in_progress") == "in_progress"
    with pytest.raises(ValueError, match="does not exist"):
        simple.can_migrate_to(other, "deployed_prod_only_here")
    assert simple.can_migrate_to(other, "gone", {"gone": "verified_prod"}) == "verified_prod"


def test_max_attempts(simple: WorkflowEngine) -> None:
    assert simple.max_attempts(simple.select_transition("ready")) == 2
    assert simple.max_attempts(simple.select_transition("pr_open")) == 3
