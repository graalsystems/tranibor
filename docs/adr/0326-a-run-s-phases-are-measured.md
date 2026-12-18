# 0326 — A run's phases are measured

- **Status**: proposed, 2026-12-18 (the review of a production work item on 2026-12-17, plan
  [PLAN-2026-12-18-ticket-lead-time](../plan/PLAN-2026-12-18-ticket-lead-time.md), story S101-01)
- **Concerns**: `runs.admitted_at`, `runs.ready_at`, `runs.settled_at` (migration `b9e5009f7bca`); `ExecStatus.admitted_at`
  (`tranibor_core.domain`) and the executors that queue (`agent_sandbox`, `k8s_job`, the offer to a person's runner);
  `tranibor_core.run_phases`; the orchestrator's `activities/run_phases.py` (the admission, no API import),
  `settle_finished_runs` in `activities/interpretation.py` and their callers (`stage.py`, `job.py`, `decision.py`,
  `execution.py`, `tracker.py`); the internal routes `POST
  /internal/runs/{id}/egress-token` and `GET /internal/runs/{id}/input`; the `Run`, `RunPhases` and `TimelineEntry`
  schemas of the API contract; the run's page and the work item's timeline; the subscription meter
  (`tranibor_runner.subscription_meter`, ADR 0304 §1) and `_book_subscription` (ADR 0264 §7)

## Context

A real work item of a production project took 2 h 37 from its triage to its check on dev. Read from its runs, 14
agent steps took 81.5 min end to end. But a run's `started_at` is written when the run is **created**
(`prepare_stage`), before the executor admits it: `agent_sandbox` and `k8s_job` hold a run beyond `max_active` (a
Secret labelled `queued`, a suspended Job) and admit it at a later status poll. The release-notes step "lasted"
15.6 min for five model requests: fifteen runs of the project were in flight in that window for three slots. A
triage of the same window took 11.4 min, a plan 24 min. Nothing in a run's record told a wait from work, and the
remedies differ: more slots, or a priority (S101-02), for a wait; a smaller prompt or a cheaper model for work.

The work item's state also moved 15 to 107 s after each run's `ended_at`, 12.3 min over the work item; S101-03 cuts
that lag, and needs a measure of it per run. `runs.decided_at` (#552) is close but not that measure: it is written
only by a state change, so a failed run that the interpreter retries keeps it empty until a later state change, and
the migration that added it backfilled it from `ended_at`.

And runs on a lent subscription (`credential: subscription`) reported `requests: 0` and no tokens, so their turns
could not be counted.

## Decision

1. **Five instants.** A run records:
   - `queued_at`: its creation. It is the row's `started_at`, which **keeps its meaning** and its name: every
     duration read so far (a work item's `totals.duration_s`, a remote agent's declared cost, the metrics) still
     reads it. The API serves both, equal. No column is added for it (`Run.queued_at` is a synonym).
   - `admitted_at`: the executor gave it a slot. The executor says when (`ExecStatus.admitted_at`): `agent_sandbox`
     the creation of the run's SandboxClaim (the instant of the poll that makes it, then the claim's
     `creationTimestamp`); `k8s_job` the Job's `status.startTime`, which Kubernetes sets when it starts a Job and
     again when it resumes a suspended one; the offer to a person's runner (ADR 0262 §6) its claim. An executor
     without the `queue` capability admits a run as it starts it: `admitted_at = queued_at`. One with a queue that
     says no instant is admitted at the first status that is out of the queue (running, over, or `pending` without
     a reason to wait). Written once by the orchestrator, at `start_run` or at an `await_run` poll.
   - `ready_at`: the run's runner first called the platform. The runner's first two calls are its egress token
     (when the deployment uses one, ADR 0115) and its input; the API writes `ready_at` at whichever comes first,
     with a conditional update, so a resumed sandbox's second runner keeps the first instant. It is the earliest
     signal every executor shares (a pod's readiness is not: an outpost has none, and `agent_sandbox`'s
     `assigned-at` precedes the runner's start by its boot).
   - `ended_at`: unchanged.
   - `settled_at`: the run's outcome was applied to its work item. Written, for every run of the work item that is
     over and not settled yet, when the interpreter mirrors a new state (in the transaction that writes
     `decided_at`), when it prepares the work item's next run (the retry that replaces a failed one, a decision
     step), and when it records its own failure. Written once.
   Decision steps (ADR 0121) run in the orchestrator: their `queued_at`, `admitted_at` and `ready_at` are one
   instant. Nothing is backfilled: the instants of a run before this decision stay null.
2. **Four phases.** `tranibor_core.run_phases.phases_of` gives the durations between consecutive instants:
   `waited_s` (queued → admitted), `start_s` (admitted → ready), `work_s` (ready → ended), `settle_s` (ended →
   settled). Each is null when one of its two instants is unknown, never zero. Instants come from two clocks (the
   API server's for a claim, the platform's for the rest) and from polls seconds apart: an admission read after the
   runner already called is moved back to that call, none is earlier than `queued_at`, and no phase is negative.
3. **Served and shown.** `GET /runs/{id}`, the lists of a work item's and a project's runs, and the run entries of
   the timeline serve the instants and `phases` (contract `Run`, `RunPhases`, `TimelineEntry.phases`). The run's
   page says them under its duration, and the work item's timeline under each run: "waited 12 min for a runner
   slot · started in 20 s · worked 3 min · settled in 45 s"; a part not measured is not said.
4. **A subscription run counts its round trips.** The vendor's CLI ends each turn with a `result` message whose
   `num_turns` counts "model round-trips within one turn". The runner's subscription meter journals it beside the
   turn's tokens (`model.usage`, `{"models": …, "requests": n}`); `_book_subscription` writes their sum as the
   run's `tokens.requests` and adds it to the work item's `totals.requests` under the gateway runs' rule (a work
   item counts its calls only while every run of it told them). Cost stays 0. A run whose CLI said nothing keeps
   its requests unknown.

## Why the subscription runs said nothing

The tokens: the meter that reads them from the CLI (S89-94, #3177, ADR 0304 §1) shipped with release 0.32.10; a
run of an earlier runner image journals no `model.usage` line, and its booking writes `unmeasured: true` with
zeros. The production instance moved to 0.32.10 on 2026-12-17, the day the work item was reviewed; this decision
does not re-read those runs to say which side of the upgrade each was on. The requests: no code wrote them for a
subscription run — the booking removed `requests` on purpose, as unknown — which a reader of the totals took for
zero. Point 4 writes them.

## Consequences

- S101-02 orders the queue on a measure (`waited_s` per class of work item), and S101-03 reads `settle_s`.
- A work item's `duration_s` still includes the waits; a dashboard that wants work time sums `work_s`.
- `num_turns` counts the main agent's round trips as the CLI reports them; it is the vendor's count, journaled by
  a runner that may run on a person's machine, so it is bounded like the tokens (`MAX_COUNT`) and only a number
  crosses.
- Rows from before the migration have null instants and null phases; nothing guesses them.

## Alternatives not taken

- **Redefine `started_at` as the admission.** It would change the meaning of a field every reader, report and
  total already relies on, silently, for runs on either side of the upgrade.
- **Reuse `decided_at` as `settled_at`.** It is the interpreter's restart marker (#552): writing it at a retry
  would change which attempt a restarted interpreter reads back, and its history was backfilled.
- **The pod's readiness as `ready_at`.** Not every executor has a pod (outposts, docker, local), and a ready pod is
  not a started runner.
