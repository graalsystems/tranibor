# 0320 — A wait state offers every human transition out of it

- **Status**: accepted, 2026-12-17 (the product owner's choice of option (a) for finding #2110)
- **Concerns**: `packages/core` (`WorkflowEngine.human_choices`), `apps/orchestrator` (the interpreter's
  human wait, `workflow.patched` id `human-transitions-offered`), `packages/contracts` (`HumanDecision.transition_id`,
  `DecisionRequest.transition_id`, the `choices` of a human request's payload), `apps/api` (`postDecision`),
  `apps/web` (the decision bar)
- **Amends**: [0153](0153-a-human-step-may-be-addressed-to-a-person.md) (what a human step's request carries)

## Context

A workflow may declare several human transitions out of one wait state: `procurement`'s `offer-comparison`
lets the buyer award (`t-award-buyer` → `awarded`) or close without an award (`t-no-award-buyer` → `not_awarded`).
The validator accepted it. The interpreter opened one request, for the first human transition the engine
selects, with that transition's form; a decision could not say which transition it took, and a task completed
with the second transition's fields was refused (422 "not in the task's form"). The second transition could
never be taken, and read like a guarantee (#2110, `tests/e2e/test_m8_procurement.py`).

Two answers were possible: (a) offer every human transition, or (b) refuse a second one in the validator and
have authors write one task with a decision field, then platform transitions with `when` on it. The product
owner chose (a): it keeps the workflow as its author wrote it, and each way out keeps its own form and
attestation.

## Decision

1. **The request offers every way out.** When the selected transition is a human one, the request also carries
   `payload.choices`: every transition declared from the state that the same human actor carries and whose
   `when` holds on the last step's outputs, in the workflow's order (the selected one first), each with its
   `transition_id`, `to`, `kind` (`task` or `approval`) and its own `title`, `instructions`, `form`, `attest` (a task) or `summary`,
   `gives_up` (an approval). The request's own kind, transition and top-level payload stay the first's.
2. **The decision names the transition it takes.** `POST /work-items/{id}/decisions` takes an optional
   `transition_id`; a `complete` is checked against that choice's form and attestation, a choice's kind says
   whether it is completed or approved, a workflow policy on the gesture judges the transition taken, and the
   interpreter receives it in `HumanDecision.transition_id`. A transition the request does not offer is 422.
   A decision that names none, or names the request's own, takes the first: every door that does not know the
   choices (an older client, a draft) keeps its meaning. A send-back (`reject`) names no transition and
   follows the first's `on_reject`.
3. **Running work items replay unchanged.** The interpreter asks `workflow.patched("human-transitions-offered")`
   only for a state with more than one human transition: a history recorded before it replays its single
   request and its first transition.
4. **The validator keeps accepting** several human transitions out of a state; it adds no rule.

## Consequences

- The console's decision bar lets the person pick a choice and shows its form.
- `procurement`'s "close without an award" ending can be reached; the e2e bench takes it.
- A decision draft (ADR 0163) names no transition: it fills the first choice's form.
- A transition another human actor carries out of the same state is not offered: the request is addressed to
  the first transition's actor (ADR 0153), and a choice is answered under that addressee's rights. Offering
  transitions of several actors in one wait is not decided here.
