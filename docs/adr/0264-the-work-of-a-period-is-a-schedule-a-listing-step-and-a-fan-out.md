# 0264 — The work of a period is a schedule, a listing step and a fan-out; its proposals are one batch

- **Status**: proposed, 2026-12-02 (plan [PLAN-2026-12-02-desk-work](../plan/PLAN-2026-12-02-desk-work.md),
  decision D4, story S92-04)
- **Concerns**: no new mechanism; `SpawnSpec.max_children` (`packages/contracts/src/tranibor_contracts/workflow.py`,
  `workflow.schema.json`) and the batch key of
  [ADR 0261](0261-one-person-decides-a-batch-of-proposed-actions-each-line-stays-its-own-action.md); an example
  workflow; builds on [ADR 0056](0056-a-deterministic-step.md) (a deterministic step),
  [ADR 0057](0057-fan-out-and-join.md) (fan-out and join), [ADR 0113](0113-a-workflow-starts-from-a-trigger.md)
  (a workflow starts from a trigger) and [ADR 0199](0199-a-fan-outs-children-are-the-platforms.md) (a fan-out's
  children are the platform's)

## Context

Much of a support desk's work is the work of a period: each month, one request for the month and one child
request per line of it (a customer, a supplier, a person), each child prepared by an agent, the whole decided by
a person. The plan asked first whether the core already does it. It does, by composition (checked on `main` at
`b0817bc`):

- **One request per period.** A project's `schedules` (`ScheduleConfig`,
  `packages/contracts/src/tranibor_contracts/project.py`) open one work item per cron window, keyed by the
  window's start (`schedule_key`, `apps/orchestrator/src/tranibor_orchestrator/activities/schedules.py:49`): a
  second firing of the same window finds the key and opens nothing. `{window}` in a field becomes the window's
  start date (`window_fields`).
- **The period's lines, computed, not written by a model.** A `job` step (ADR 0056, `JobActor`) runs a command
  that may call the connector operations its actor names, and writes its outputs in `.tranibor/job.json`; a list
  output is a value of the work item. The lines are counted by code, so an agent cannot drop or invent one.
- **One child per line.** A system transition's `spawn:` (ADR 0057, `SpawnSpec`,
  `apps/orchestrator/src/tranibor_orchestrator/activities/children.py`) opens one child work item per element of
  `outputs.<name>`, keyed `<parent>.<rank>`, in the platform whatever the project's tracker (ADR 0199), and waits
  for all of them; the join writes `documents.children` on the parent. Each child has its own agent run, budget,
  audit and inbox entry.

Two things are missing:

- **More than 100 lines.** `max_children` is at most 100 (`workflow.py:484`, `workflow.schema.json`); a period of
  120 lines is refused at the fan-out and follows `on_fail`.
- **The children's proposals as one decision.** Each child's agent proposes its own governed actions, decided
  one by one; nothing gathers a period's sixty proposals into one table. ADR 0261 decides that.

## Decision

1. **No new mechanism for a period.** The work of a period is written as a schedule, a `job` that lists the
   period's lines through a deterministic tool, a `spawn:` over that list, the children's workflow, and a join.
   The documentation carries the example below; no "period" object enters the contract.

   ```yaml
   # project: one work item per month, opened on the 1st at 06:00 UTC
   schedules:
     - name: monthly
       cron: "0 6 1 * *"
       title: Month opened {window}
       fields: { opened: "{window}" }
       workflow: period
   # workflow `period`
   actors:
     - { name: lister, type: job, role: list the period's lines, command: [list-lines, --opened, "{{ fields.opened }}"],
         tools: [{ connector: records, tools: [list_period_lines] }] }
     - { name: platform, type: system }
   transitions:
     - { from: opened, to: listed, by: lister, outputs: [lines] }
     - id: t-each-line
       from: listed
       to: prepared
       by: platform
       spawn:
         workflow: one-line
         for_each: outputs.lines
         title: "{{ item.label }}"
         fields: { line: "{{ item }}" }
         max_children: 100
       on_fail: { to: listed, max_attempts: 1, escalate_to: too_many_lines }
   ```

   Each child's agent prepares its line and proposes its write; the proposals wait in one batch (2).

2. **A period's proposals are one batch.** By ADR 0261 §1, an action of a fan-out child takes its parent's key:
   the period's proposals are one table, decided under one authentication, each line its own action. The
   parent's status says how many children wait for a decision.

3. **The bound on children is raised to 500, the default stays 20.** `max_children` accepts up to 500 (a
   `contract-change` PR); the parent still re-reads its children every 30 minutes and the join's
   `documents.children` is written once. A longer period is split by the listing step (by entity, by letter),
   each part its own parent.

4. **The period worked on is the listing step's to compute.** `{window}` is the start of the firing window
   (the 1st of December for the run that prepares November): the job derives the period it lists from it,
   deterministically. A calendar in business days (the 3rd business day before the month's end) is ADR 0265's.

## Consequences

- A period's work runs today on any project, with the bound of 100 lines; S92-04 adds the example, its test on
  fakes, and the raised bound.
- The children's cost is theirs (ADR 0057): the parent's budget does not cover them, so a period's cost is the
  sum the spend screen shows per work item.
- Agents never count the lines: the list is a job's measured output (ADR 0056 §5).

## Alternatives rejected

- **A "period" object in the contract.** It would duplicate the schedule's window and the fan-out's children.
- **An agent that lists the lines.** A model can drop a line or invent one; the job's list is measured.
- **One schedule per line.** A schedule opens one item per window; a line per schedule would mean editing the
  project for every new customer.
- **A child agent per line (`request_agent`, ADR 0107 §5, S50-03).** Not built, and a child run of the same work
  item has no work item of its own to be followed, budgeted and decided.
