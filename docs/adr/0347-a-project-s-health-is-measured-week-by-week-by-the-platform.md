# 0347 — A project's health is measured week by week, by the platform, from its own records

- **Status**: proposed, 2026-12-21 (asked after the hand audit of an operator's production project on 2026-12-20)
- **Concerns**: `GET /projects/{id}/metrics/health` (`getProjectHealth`, `ProjectHealth` and its parts in
  `openapi.yaml`, a `contract-change`), `tranibor_api.services.project_health`, the MCP door's `project_overview`
  (its `health` section), the console's project overview (`ProjectHealthCard`); reads what
  [ADR 0106](0106-a-workflow-chooses-its-next-step-from-the-agent-s-answer.md),
  [ADR 0121](0121-a-decision-is-a-step-recorded-and-measured.md) §6,
  [ADR 0181](0181-the-contracts-speak-no-trade.md),
  [ADR 0308](0308-a-work-item-may-wait-for-others-and-the-board-says-what-to-do-next.md) §6,
  [ADR 0331](0331-a-transition-s-when-reads-the-work-item-s-values.md) and
  [ADR 0343](0343-a-small-finding-is-held-and-filed-with-others-as-one-digest.md) already record

## Context

On 2026-12-20 an operator's production project was audited by hand: 194 work items, 78 % of them born of
agents' findings rather than planned; 62 % of those findings cancelled; they cost 154 dollars over 853 runs,
against 122 dollars over 373 runs for the 41 planned work items; and one person carried every human decision.
Since then the platform added a triage of findings, a digest of small findings (ADR 0343) and automatic
approvals by `when` (ADR 0331). Nobody can tell whether they lowered the load without redoing the audit by
hand, and the REST API did not even expose a count of human decisions. That is a measure every project of every
trade needs, not a script for one project.

## Decision

1. **One measure, computed by the platform from its own database**, per ISO week (UTC, Monday to Monday) over
   the last `weeks` (default 8, at most 26), the current week included and marked `complete: false`, then the
   whole window (`overall`). Demonstration imports (ADR 0216) are left out: nothing measured them.
2. **Origin of the work items born in the week.** A work item two findings or more were filed into is a
   `digest` (ADR 0343); one a finding was filed into, or whose initiator is `finding:`, is a `finding`; otherwise
   the initiator's kind (ADR 0077 §2) says: `person`, `mcp`, `tracker`, `trial` → `person`; `schedule`,
   `trigger`, `subscriber`, `machine`, `a2a` → `automation`; `work_item` → `derived`; anything else → `other`.
3. **Outcome of the work items that ended in the week**, read from their terminal state's declared outcome:
   `success` is **delivered**, `declined` is declined, `cancelled` is cancelled. Two cases are read as
   cancelled whatever the state declares: the workflow's abandon state (`defaults.needs_human.on_abandon`, which
   the stock workflows leave at the default outcome, `success`), and a work item stopped (its last move carries
   the reason `stopped`, ADR 0308 §6) or closed outside a terminal state. The console's state badge still reads
   the abandon state as its workflow declares it; this measure does not count an abandon as a delivery.
   `open_at_end` is the backlog the week closed on: born before its end, not ended by then.
4. **Human decisions** are the requests (`human_requests`) a person decided in the week: every kind
   (`approval`, `task`, `question`, `scope_change`, `capability`; an escalation's answer is one of them), by
   kind, per delivered work item, with the count of distinct people and the share of the busiest one. Never
   named: the answer carries no address. A request closed as moot (`decision.superseded`, whoever is named) or
   closed by the platform (`the platform`, `tranibor`, `platform`, `simulation`, `system:*`) is nobody's.
5. **Decisions the platform took in a person's place**: a move from `S` to `T` where the work item's workflow
   version has a step of a `system` actor guarded by a `when` from `S` to `T` (ADR 0106, ADR 0331), `S` also
   offers a step of a `human` actor, and no person decided one of `S`'s human steps between the work item's
   entry into `S` and the move. The `state_changed` event does not name its transition; the workflow and the
   requests do, and the same `from → to` a person approved is not counted (the ADR 0331 pattern declares both).
6. **Cost, runs, gate failures, retries and lead time.** Spend is the project's cost lines that name a work
   item, in the week, also split by the origin of that work item; runs are those started in the week; a retry
   is a run whose `attempt` is above 1; a gate failure is a `gate.outcome` journal line neither passed nor
   pending. Each is given in total and per delivered work item (`null` when none was delivered). Lead time is
   from creation to the first entry into a delivering state, median and p90 (nearest rank), over the work items
   delivered in the week.
7. **Drift.** The last complete week is set against the (up to) four complete weeks before it, on three
   measures: the share of ended work items not delivered, the cost per delivered work item, the human decisions
   per delivered work item. The baseline sums numerators and denominators (it never averages ratios). A measure
   that rose by more than 25 % `drifts`; one with nothing to divide by on either side is left out.
8. **What may not be read is counted in nothing.** A work item the caller may not read (ADR 0114) is left out
   of every number, its runs, costs and decisions with it, and `withheld` says how many. The route is read
   under the project's read permission (`ProjectCtx`: a project the caller holds no role on does not exist for
   them), under the request's row-level security. The reads are a fixed number of statements whatever the rows.
9. **Trade-agnostic (ADR 0181).** The measure reads outcomes, terminal states, the abandon default, actor kinds,
   `when`, initiators and finding links: never a state's name, a label or a stage role of a given workflow.
10. **Three surfaces.** `GET /projects/{id}/metrics/health?weeks=8`; the MCP door's `project_overview` gains a
    `health` section (its last four weeks in a few numbers, what drifts, `withheld`) and one line of text — no
    new tool, so neither the door's catalogue nor Ask's lists move; a card on the console's project overview.

## Consequences

- Whether a policy change lowered the load is read on the card the week after, for any project, in any trade.
- The REST API now says how many decisions people took, and how many the platform took for them.
- A move a person made by hand outside a request (the tracker, `control_work_item`) is not a human decision: it
  has no request. When it happens to match a step of point 5, it is read as the platform's; recording the
  transition on the event (below) removes that misreading.

## Not decided here, and the next step

- **A weekly digest through the project's notification channel** (S94's Teams channel), with the drift as its
  signal: a scheduled job per project that posts the last complete week and, when a measure drifts, says which.
  Left out of this change to keep it reviewable; it reads `project_health` as is.
- **Recording the transition on the `state_changed` event**, which would make point 5 a read rather than an
  inference; it changes what the interpreter sends, and needs a replayed history.
- Prometheus series of these measures, and a cost per delivered work item by agent or workflow.
