# 0371 — A run that waits should not hold a slot of the runs that work

- **Status**: proposed, 2026-12-24 (follows [ADR 0008](0008-idempotence-and-run-id.md) and
  [ADR 0332](0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md))
- **Concerns**: the `executor` task queue, `await_run`, the interpreter's scheduling of activities, the chart's
  `orchestrator` sub-chart

## Context

One activity, `await_run`, follows a run from the moment it is started to its result. It stays open for the
whole of it, and that includes the time the run waits for a runner slot, up to `QUEUE_MAX_MINUTES` (six
hours), before the run's own budget begins.

It is scheduled on the `executor` queue, with `prepare_stage`, `start_run`, `cancel_run`, `collect_spend`,
`record_run_outcome`, `decide` and the pods of sessions, builds and checks. A worker takes
`worker_max_concurrent_activities` activities per queue (20), and the chart runs two `executor` replicas: 40
slots, shared by all of them.

So, with 40 runs followed, waiting or running alike:

- no further run is prepared or started until one ends. The executor's own queue, where a run is ordered by
  how far its work item is (ADR 0332), never holds more than what those 40 slots let in;
- `cancel_run` and `collect_spend` wait behind the runs that wait;
- nothing says so: no series counts the activity slots of a queue.

A waiting run is not free either: `await_run` reads its run's row every second
(`TRANIBOR_RUN_RESULT_POLL_SECONDS`) and asks the executor every 60 s, over a pool of 15 database
connections per process.

## Decision proposed

1. **The wait gets a queue of its own.** `await_run` is scheduled on `executor-wait`, served by the same
   `executor` pods with a slot bound of its own, high (200 per replica as a start: an idle wait costs a
   coroutine, not a CPU). The other activities keep the `executor` queue and its 20 slots.
2. A run that is only queued is read less often: its result cannot arrive before it has started, so the
   one-second read of its row is for running runs.
3. Later, if waits still weigh on the pool: no activity at all while a run is queued, a workflow timer and a
   short poll instead. It costs history events, hence its own decision.

## Why it is not done with this record

The queue of an activity is where its task waits for a worker. Moving `await_run` needs every `executor`
worker to serve the new queue before the first workflow schedules on it, and keeps to serve it after a
rollback, or those waits are picked up by nobody. That is a change of deployment (the workers' `--queues`,
the network rules that select a queue's pods, the pool's sizing warning) with an upgrade order, not a local
patch. It takes two releases: serve first, schedule next, behind `workflow.patched`.

## Until then

An operator whose runs queue raises the `executor` queue's bound,
`orchestrator.queues[name=executor].concurrency.activities`, with its database pool
(`global.database.pool`): each followed run holds one slot.
