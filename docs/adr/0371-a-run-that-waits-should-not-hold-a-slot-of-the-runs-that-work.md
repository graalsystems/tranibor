# 0371 — A run that waits should not hold a slot of the runs that work

- **Status**: accepted, 2026-12-27 (proposed 2026-12-24; follows [ADR 0008](0008-idempotence-and-run-id.md) and
  [ADR 0332](0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md);
  beside [ADR 0379](0379-a-run-beyond-its-organisation-s-limit-of-agents-waits-for-a-place.md))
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

What landed since the first version of this record (24 December) leaves the problem whole:

- a run beyond its organisation's limit waits with no activity open (ADR 0379): that wait never took a slot, and is
  no part of this one. A run that has its place, then waits for the executor, does;
- a run whose machine is lost ends its wait at the next polls, as a run of the platform's failure: `await_run` sees
  it, on whichever queue it runs;
- the interpreter waits for an unreachable service instead of ending, and a Temporal timeout counts as one. This
  one changes how the queue can be introduced (below).

## Decision

1. **A run is followed on a queue of its own.** `await_run` is scheduled on `executor-wait`, with a bound of its own,
   `TRANIBOR_WORKER_MAX_CONCURRENT_WAITS` (200 per process; `concurrency.waits` in the chart). The other activities
   keep the `executor` queue and its 20 slots. A trial and an eval case are followed there too, and so is a run
   resumed after a person's answer.
2. **The process that serves `executor` serves it**, whatever it was told (`queues.queues_served`): no deployment, no
   `--queues`, no label and no network rule changes, and the pods that follow a run are the ones allowed to ask the
   executor about it.
3. **The start says where its run is followed.** `start_run` and `resume_run`, played by a worker of the `executor`
   queue, answer `wait_queue`; the workflow schedules `await_run` there, and on `executor` when nothing is
   answered. So the wait goes to the new queue only once a worker that serves it exists, and the two releases this
   record first asked for (serve, then schedule) are one.
4. **No `workflow.patched`.** The queue is read from an activity's recorded answer, so a recorded history schedules
   what it did; and a replay compares an activity's type and id, not its queue. The release before replays a history
   of this one, which a marker would have refused it: an interpreter goes on wherever its next task lands.
5. **A wait nobody takes comes back to `executor`.** The interpreter gives it ten minutes to be taken
   (`FOLLOWED_WITHIN`, a schedule-to-start timeout, which Temporal applies to each try). Past them it is a timeout
   like those the interpreter already waits out: the next try is on the declared queue. That is what a rollback needs,
   and what a bound of waits all taken needs.
6. **A run still in the queue is read every 5 s, not every second.** The first version said that its result cannot
   arrive before it starts. It can: a person who stops a queued run writes one (ADR 0142), and a run may start and end
   between two polls of the executor. Both are now seen within 5 s. A run at work is read every second, as
   ADR 0328 decided.

## Consequences

- Runs that wait, or work, no longer stop another project's from starting, nor a stop from being carried out. What
  bounds the runs at once is `waits` x `executor` replicas, 400 by default, and what the executor takes.
- **The database pool does not grow.** A followed run holds a connection for the milliseconds of a read, not for its
  length. Measured on PostgreSQL with 200 runs followed in one process (a loaded development machine, a fake
  executor): 57 % of a core when their rows are read every second, as for runs at work, 23 % every 5 s, as in the queue;
  20 to 25 MiB more memory. Their reads do bunch up: at the worst moment they held 14 or 15 of the pool's 15
  connections, each for milliseconds. An installation with more than about a hundred runs *at work* per replica adds
  `executor` replicas rather than raise the bound.
- **A rollout needs no order.** Interpreter's workers first: the former executor answers nothing, the wait stays on
  `executor`. Executor first: the former interpreter does not read the answer.
- **A rollback to a release that waits out a timeout (0.34.8 or later) loses no run**: one that was followed on the new
  queue is followed again about ten minutes later, is not started twice, and its queue bound starts over. A rollback
  further back ends those work items after the ten minutes: let the runs in flight end first. A trial or an eval case in
  flight has no such second try: after a rollback it fails at its own time limit.
- Past the bound of waits, one more run is followed on `executor` after ten minutes: the former behaviour, no worse.
- Still true: no series counts the slots of a queue, and other long activities (an image build, a check's pod, a turn on
  a lent account) still take one of the 20.

## Alternatives rejected

- **No new queue: a slot supplier that does not count `await_run`** (the SDK's `CustomSlotSupplier`). It needs neither a
  workflow change nor a fallback. But a slot is reserved before the task is known, so a bound on the waits would stop the
  queue's polls, hence the starts, once reached: the same fault further on.
- **No activity while a run is queued**, a workflow timer and a short poll instead. It costs history events for each
  wait, and a run at work still needs its activity. To be reopened if the waits weigh on the pool.
- **Raising `concurrency.activities`** on `executor`. The starts and the stops still share the bound with the waits,
  and each of them does hold a connection: the pool would have to follow.
