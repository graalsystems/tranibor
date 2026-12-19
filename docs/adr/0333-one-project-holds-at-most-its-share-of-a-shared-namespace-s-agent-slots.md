# 0333 — One project holds at most its share of a shared namespace's agent slots

- **Status**: proposed, 2026-12-18 (the runner scaling review of a production instance on 2026-12-18; follows
  [ADR 0332](0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md))
- **Concerns**: the queue of the `agent_sandbox` and `k8s_job` executors (`executor/queue_order.py`,
  `executor/agent_sandbox.py`, `executor/k8s_job.py`); the chart's `runner.maxActivePerProject`
  (`TRANIBOR_RUNNER_MAX_ACTIVE_PER_PROJECT`). Keeps ADR 0332's order; amends the namespace-wide cap of
  [ADR 0013](0013-agent-task-density.md) Decision 1 for a namespace the projects share

## Context

`maxActive` bounds the agent slots of a namespace. Under `agent_sandbox` every project of a release runs in
the release's namespace (the warm pool lives there), so the cap is shared by every project. On 2026-12-17
and 18 a production instance raised `maxActive` from 3 to 20; one project that had opened fifteen runs (its
own findings' triage and plans among them) could still take every slot, and another project's first step
waited behind it. ADR 0332 orders the queue by what a run's work item has reached, not by who it belongs
to: it says which run goes first, not how much of the namespace one project may hold.

## Decision

1. **A share per project.** `runner.maxActivePerProject` (`TRANIBOR_RUNNER_MAX_ACTIVE_PER_PROJECT` on every
   worker) bounds the agent slots one project holds at once in a namespace. `0`, the default, is no share:
   a deployment that says nothing keeps its behaviour. It is the deployment's, never a connector's.
2. **A filter, not an order.** A waiting run whose project holds its share is passed over, and the free slot
   goes to the next run in ADR 0332's order. The runs chosen in one pass count against their project's share
   (`next_in_line(..., held=, per_project=)`), so a project one below its share gets one slot, not every
   free one. ADR 0332's key is unchanged.
3. **Counted from the cluster.** The run's project is a third queue label, `tranibor/project`, on the run's
   Secret, its claim, or its Job (the claim and the Job carried it already). The slots a project holds are
   the claims with a pod (or the Jobs not suspended) of the agent slot that carry its name. A waiting object
   that names no project (a Secret a release before this one wrote) is never passed over: its share cannot
   be counted, and holding it back would hold it forever.
4. **Agents only.** A `job` step counts against `maxActiveJobs` (ADR 0332) and has no share.
5. **With or without a namespace cap.** A share alone (no `maxActive`) queues a project's runs beyond it; the
   others run at once.
6. **No preemption**, as in ADR 0332: a project above its share after the value is lowered keeps its runs;
   its next ones wait.

A waiting run says why: `waiting for a slot (20 of 20 runner slots taken in the namespace; its project holds
8 of its 8)` under `agent_sandbox`, `waiting for a slot (cap 20 per namespace, 8 per project)` under
`k8s_job`. The console shows it beside "Queued" (`queued_reason`, finding #3299; ADR 0332).

## Consequences

- One project's burst no longer starves the others. Size it as a fraction of `maxActive` (8 of 20 on the
  instance that prompted it): a project alone in the namespace still gets its share, never more, even when
  slots are free. That is the price: a lone project waits with slots idle.
- `k8s_job` gains it too, for a `runner.namespacePattern` without `{slug}`; with the default
  `proj-{slug}-runners` each project has its namespace, and `maxActive` already is a project's cap.
- Not done: an order fair between projects within a class (fewest slots held first). The share bounds the
  harm; an order by slots held would change ADR 0332's key, which is one decision for the whole queue.

## Proof

`packages/adapters/tests/test_admission_per_project.py`: the rule (passed over, counted within a pass, the
order unchanged between the others, an object without a project), both executors against their fakes (another
project's run goes through, the share alone without a namespace cap, a job takes no share), and the value
read from the deployment, not a connector; `tests/charts/test_runner_job_cap.py` (the chart value reaches
every worker). Not proved here: a real cluster's queue under load.
