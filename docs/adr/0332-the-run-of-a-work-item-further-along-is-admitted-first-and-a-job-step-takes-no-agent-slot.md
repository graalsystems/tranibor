# 0332 — The run of a work item further along is admitted first, and a job step takes no agent slot

- **Status**: proposed, 2026-12-18 (S101-02; the lead-time review of a production work item on 2026-12-17,
  [the plan](../plan/PLAN-2026-12-18-ticket-lead-time.md))
- **Concerns**: the queue of the `agent_sandbox` and `k8s_job` executors (`executor/agent_sandbox.py`,
  `executor/k8s_job.py`, `executor/queue_order.py`); `StageJobSpec.admission` and `StageJobSpec.slot`
  (`tranibor_core.admission_order`); `start_run` (`activities/execution.py`, `admission_of`); the chart's
  `runner.maxActiveJobs` (`TRANIBOR_RUNNER_MAX_ACTIVE_JOBS`). Amends the arrival order of
  [ADR 0013](0013-agent-task-density.md) Decision 1 and of [ADR 0053](0053-agent-sandbox-as-built.md)'s queue;
  keeps its amendment of 2026-12-17 (a suspended sandbox takes no slot, a resumed one is not queued, #3298,
  #3300); builds on [ADR 0056](0056-a-deterministic-step.md) (the `job` actor)

## Context

A production instance runs `agent_sandbox` with `TRANIBOR_RUNNER_MAX_ACTIVE=3` per namespace. Beyond the
cap a run waits as its Secret alone (or as a suspended Job under `k8s_job`), and the status polls admit
the waiting runs in arrival order. On 2026-12-17, in one 15-minute window, fifteen runs of one project
were in flight for three slots. A ticket's release-notes step lasted 15.6 min for five model requests:
it waited behind the triage and the plan of six "finding" work items the agents had opened themselves.
The ticket's next state was its approval, so a person waited too.

Arrival order is fair to runs, not to work: a work item past its plan or past a person's approval holds
work in progress (a branch, a reviewer's attention, a person waiting), and every minute its next step
waits is lead time; a finding nobody asked for yet holds none of that. And a deterministic `job` step
(ADR 0056: a command, no model) took one of the three agent slots too, though it holds no model session
and usually lasts seconds.

## Decision

1. **Three classes.** `start_run` gives each run, when it starts it, one admission class
   (`tranibor_core.admission_order`), from three facts of its work item's **current pass** (since
   `recurred_at`, C1):
   - `further-along`: a person approved something of the work item (an `approval` or a `task` request
     decided with `approved: true`), or a run of the work item already succeeded (it is past its first
     step);
   - `other`: every other run, a work item's first step or a replay of a failed first step;
   - `finding`: the work item was opened by an agent as a finding (`initiated_by` is `finding:<id>`, or a
     `findings` row names it as `created_work_item_id`), and no person approved anything of it yet. A
     finding a person approved is real work again, and is `further-along`; a finding past its triage is
     still a finding.

   A question answered, a capability granted or a rejection is no approval. The rule is deliberately a
   count of facts, not a rank derived from the workflow's states: a workflow's states have no order the
   platform can compare across workflows (backward transitions, branches), and "has a run of it
   succeeded" is exactly "past its first step" whatever the workflow.

2. **The executor admits the first class first, first come first served within a class.** The queue is
   sorted by (class, queued time), where the queued time is the object's `creationTimestamp` (a replayed
   start rewrites the object and keeps it). A free slot goes to the first waiting run in that order; a run
   that starts while a slot is free but a run ranked before it waits is queued behind it, so a new run
   never jumps a waiting one of a better class (nor of its own class). Starvation of the `finding` class is
   possible under a sustained load of better classes, and accepted: a finding is work nobody asked for
   yet, and the work that does move frees slots as it ends.

3. **Carried as labels on the run's objects in the cluster.** `tranibor/admission` and `tranibor/slot` on
   the run's Secret and its SandboxClaim (`agent_sandbox`), on the Job (`k8s_job`). A label rather than a
   field of the executor's own state, because the queue is read from the cluster by every worker of the
   deployment: two workers order the same queue the same way with no shared memory, and the class a run
   started with stays with it. A label rather than an annotation, so an operator can list them
   (`kubectl get secrets -l tranibor/admission=finding`). Written under the new name only: no selector of a
   previous release reads them. An object without them (made by a release before this one, during a rolling
   upgrade) is an agent's run of class `other`: it is never ranked before a run that has a class.

   The order is computed in ONE place, `tranibor_adapters.executor.queue_order`: `admission_key` (class rank,
   queued time), `admission_order`, `next_in_line` and `ranked_before` (folded into `next_in_line` by ADR 0333), which both executors call. A later
   rule that bounds what may be admitted (a cap per project or organisation, a quota refusal shown on the
   run) filters the waiting runs before `next_in_line`, under a key of its own; it does not change the
   priority's key or its labels.

4. **No preemption.** A run admitted keeps its slot: a Job is never suspended again, a claim never
   deleted to make room. A resumed sandbox (ADR 0053, amendment of 2026-12-17) is still not sent through
   admission: a person who answered never waits behind the queue, whatever class waits there.

5. **A `job` step has its own cap.** `StageJobSpec.slot` is `job` for a `job` step, `agent` for every other
   run. The executor counts each slot against its own cap: `max_active` for the agents
   (`TRANIBOR_RUNNER_MAX_ACTIVE`, `runner.maxActive`), `max_active_jobs` for the jobs
   (`TRANIBOR_RUNNER_MAX_ACTIVE_JOBS`, `runner.maxActiveJobs`). A job never waits behind the agents and
   never takes one of their slots, and an agent never waits behind a job. The classes order each slot's
   queue alike. `0` is no ceiling for that slot, and is the jobs' default: a job is short and holds no
   model session, and a deployment that says nothing keeps its agents' cap as it was. The `single-node` and
   `all-in-one` profiles, sized for four runner pods, become `maxActive: 3` and `maxActiveJobs: 1`. The jobs'
   cap is the deployment's: a `runtime` connector does not set it (ADR 0172).

## Consequences

- A ticket's last steps no longer queue behind the findings' triage: on the 2026-12-17 window the release
  notes (`further-along`) would have taken the first free slot, the six findings the last ones.
- A job step on a busy namespace starts at once (with no jobs' cap) or behind other jobs only.
- A run's status says what it waits for: "waiting for a slot (N of M runner slots taken …; K queued before
  it)", "job slots" for a job, where K counts the runs ranked before it in its own slot.
  The console shows it: the orchestrator keeps the latest message on the run (`queued_reason`) while it is
  queued, and the run's API, the activity stream, the runs page and the work item's runs serve it beside
  "Queued" (finding #3299, `docs/concepts.md`).
- The cap stays soft (ADR 0013): two workers may admit in the same window and exceed a slot's cap by one.
- Not decided here: a priority a project or a person sets by hand; an age that promotes a waiting
  finding; a cap per project or per organisation inside a namespace (another ADR, layered as Decision 3
  says).

## Proof

`packages/adapters/tests/test_admission_order.py` (both executors, against their fakes: the order by class,
first come first served within one, no jump on start, no preemption, a resumed sandbox still not queued, the
jobs' own cap, an object without labels), `apps/orchestrator/tests/test_admission_order.py` (the class from
the database: first step, past a step, finding, approval of the current pass only, the label on the Job),
`tests/charts/test_runner_job_cap.py` and `tests/charts/test_single_node_profile.py` (the chart value). Not
proved here: a real cluster's queue under load.
