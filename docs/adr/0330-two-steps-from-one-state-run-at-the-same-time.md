# 0330 — Two steps from one state run at the same time

- **Status**: proposed, 2026-12-18 (S101-05; the plan named it 0323, a number taken on the default branch
  meanwhile)
- **Concerns**: `packages/contracts` (`workflow.schema.json`'s `parallel`, `ParallelGroup`; the workflow
  graph's `parallel` edge flag in `openapi.yaml`), `packages/core` (`dsl/parallel.py`: the validator's
  `parallel.*` rules and the decision at the join; `dsl/edition.py`, `dsl/graph.py`), `apps/orchestrator`
  (the interpreter's `ParallelMixin`, `workflow.patched` id `parallel-steps`), `apps/web` and
  `packages/cli` (the journey, the map, the live flow)
- **Builds on**: [0057](0057-fan-out-and-join.md) (a fan-out to child work items, which this is not),
  [0106](0106-a-workflow-chooses-its-next-step-from-the-agent-s-answer.md) (`when`),
  [0181](0181-the-contracts-speak-no-trade.md) (step effects, `repairs:`)

## Context

A software work item measured on 2026-12-17 (plan `PLAN-2026-12-18-ticket-lead-time.md`) went through a
code review (`documented → reviewed`) and then a security review (`reviewed → secured`), three to five
minutes each, one after the other, in every round of changes. The two reviews read the same change and
neither reads the other's result: running them side by side saves one of them per round.

A state had one step at a time. The interpreter selects one transition, plays it, and moves the work item
where its decision says. `review.agents` on a transition looked like a way to name a second reviewer, and
the validator says it never runs (ADR 0101). A fan-out (ADR 0057) opens child work items, each with its
own workflow, owner and audit: far too heavy for two checks of one change.

## Decision

1. **A workflow declares a group at its top level**:

   ```yaml
   parallel:
     - from: documented
       steps: [t-review, t-security-review]
       join: secured
   ```

   `steps` names two to four transitions by `id`, each from `from` to `join`, each carried by an agent or a
   job. A group is explicit rather than deduced from two transitions sharing `from` and `to`: such a pair
   already meant "alternatives" (the first is taken), and a published workflow does not change meaning.
2. **Each step keeps everything it had**: its actor, `inputs`, `outputs`, gates, `on_fail`,
   `on_changes_requested`, attempts and identical-failure rule. Each is its own run, prepared, started,
   awaited, booked and judged by the same code as a step alone (`_run_stage`), the runs at the same time.
3. **The join**: the work item moves to `join` once every step passed (its result accepted, its gates
   green). Otherwise the **first step, in the order of `steps`, that did not pass decides**, with the
   decision it would have taken alone: its `on_changes_requested`, its `on_fail`, its escalation, its
   question, or "pending gates" back to `from`. The order is the workflow's, so the outcome never depends
   on which run ended first.
4. **A step that fails does not stop the others**: they finish. Cancelling would throw away what they
   already spent, and the remarks of the other review, which the fixing step reads; a cancel is also a
   person's gesture in the run model (ADR 0142), and the steps are short. The cost of a failing group is
   the longest step, the same as a passing one.
5. **The steps that passed are not kept**: when the work item comes back to `from` (after a fix, after a
   retry in place), every step runs again. After a fix, each review checks the new change; a retry in
   place re-running a step that passed is the price of a rule with no memory to carry across a
   `continue_as_new`.
6. **Outputs**: two steps of a group may not write an output of the same name (`parallel.output_clash`).
   Namespacing them was the alternative; refusing keeps every reader (`when`, the next step's `inputs`,
   the console) unchanged, and the workflow renames one (`security_verdict`). After the group, the
   outputs a `when` reads are all the steps', in the group's order.
7. **A step of a group is never conditional**: no `when`, no `repairs` (the group starts whole or not at
   all), no `publish` (the versions a step was accepted with are one value per work item today). No
   other transition without `when` may leave `from`, nor an "already fixed" exit (it follows one step
   alone): either would compete with the group (`parallel.competing_default`,
   `parallel.already_fixed_exit`).
8. **What the steps would share** is held per step: each step's outputs and run are read as its gates are
   asked; a request a step that did not decide opened (a question, an escalation) is closed as superseded
   with "the work item follows `<step>`", so no inbox waits on an answer nobody reads (a scope change
   stands on its own); and a step of a group never suspends its sandbox across a question (ADR 0016's
   suspension is one slot per work item): the answer runs the group again, as for an executor that cannot
   suspend. A run a person stopped pauses the work item wherever the group sends it.
9. **The work item's state while both run is `from`**: its page lists both runs; `current_run` stays
   the most recent one (the API is unchanged); the live board shows one run per card and keeps the card
   running until every run has ended (`packages/contracts/fixtures/live/09-two-runs-in-flight.json`);
   the journey draws the group as one box carrying both steps' runs, and the map says the second step
   runs "at the same time", from the graph's `parallel` flag on the steps' edges.
10. **Budgets and admission**: each step is a run with its own run budget, and `prepare_stage` mints each
    key at what the work item has left: two runs of a group may together spend past the work item's
    budget by up to what one of them spends, as a run started just under it could before. Each run waits
    for a runner slot like any other (`max_active`): with one free slot, the steps run one after the
    other, no slower than before.
11. **Behind the `parallel-steps` patch marker**, asked only when the selected step belongs to a group:
    no history before it holds a workflow that declares one, and every recorded history replays
    unchanged. `tests/replay/histories/wi-parallel-steps-*-S101-05.json` are the first two that do.

## Consequences

- A review round of the measured workflow takes the longer of the two reviews, not their sum, once the
  project's workflow declares the group; the shipped templates keep their order until a project adopts it.
- A group of agents that both write the work item's branch would race on it: the validator cannot tell a
  reviewer from an implementer, and the documentation says a group is for steps that read the same work.
- The interpreter's status query still names one `current_run`; the runs table is the truth.
