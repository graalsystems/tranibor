# 0379 — A run beyond its organisation's limit of agents at work waits for a place

- **Status**: proposed, 2026-12-24 (S110-10; amends the concurrency part of
  [ADR 0027](0027-noisy-neighbours-at-admission-and-quota.md) §1; follows
  [ADR 0332](0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md),
  [ADR 0333](0333-one-project-holds-at-most-its-share-of-a-shared-namespace-s-agent-slots.md) and
  [ADR 0340](0340-the-console-shows-the-runs-capacity-and-who-holds-it.md))
- **Concerns**: `tranibor_core.admission`, the orchestrator's `prepare_stage` and `ask_for_a_place`
  (`activities/agent_places.py`), the workflows that prepare a run (`workflows/places.py`),
  `runs.place_asked_at`, `GET /platform/capacity`

## Context

ADR 0027 bounds an organisation's concurrent runs at admission. The only answer an admission has is a refusal,
and a refusal is final by design: `prepare_stage` turns it into a non-retryable `admission_refused`, the
interpreter ends and the work item is marked dead. That is right for a suspended organisation or a spent
month. It is wrong for "five agents already work": the work item is destroyed for having come at a busy
minute, and a person has to restart it by hand.

The count was wrong too. An extension counted the runs `queued` or `running` whatever they were: a run that
only waited, a `job` step (which holds a job's slot, ADR 0332) and a `decision` step (which holds none) all
took from the agents.

## Decision

1. **A limit is not a refusal.** An extension declares a number, not a check:
   `declare_concurrency_limit(name, limit)`, where `limit(org)` answers how many agents of the organisation
   may work at once, or `None`. The smallest declared limit holds; it is asked again at each look, so that
   a change counts at once. The refusals (`declare_admission`) are unchanged: what they refuse is refused,
   at the limit or not, and before the wait.
2. **The run waits with nothing prepared.** `prepare_stage` looks for a place before it reserves a budget. With
   none, its whole transaction is rolled back, and the run's row is written alone: `queued`, its
   `queued_reason`, when it was first queued (`started_at`) and when it last asked (`place_asked_at`). No key
   row, no reservation, no stage input. The answer is `waiting`; the workflow asks for a place, then prepares
   the same run again: the same attempt, the same id.
3. **What holds a place** is an agent's run from its preparation to its end (`services/agent_places.py`, the
   one definition): not a run that waits for a place, not a `job` or `decision` step, not a run whose sandbox
   sleeps while a person answers (its row is closed by the result that asked, ADR 0143), not a run on its work
   owner's own machine (ADR 0262). A resumed run is at work at once, over the limit if need be, as it is
   over the executor's cap.
4. **The order is ADR 0332's**: the class of the work item, then the time the run was queued. A run that has
   not asked for ten minutes is passed over: its interpreter died, and the first in line must be one that
   can take the place.
5. **One place, one run.** The place is taken under a lock of the organisation (`pg_advisory_xact_lock`), as
   the last thing before the row is written and committed. Of two runs that both saw the last place, the
   second finds it taken, and waits; what it had reserved is rolled back.
6. **The wait has no end of its own.** `ask_for_a_place` is one short look that fails with a retryable error;
   the wait is Temporal's retry of it, every 15 seconds (60 far in the line). It takes no worker slot and
   writes one line of history, however long it lasts. `queue_timeout_minutes` bounds a run that waits in the
   executor's queue, whose key and reservation are held; it does not start before the run has its place.
   Here nothing is held, and ending the wait would cost an attempt, or the work item, for having been
   patient: the fault this decision removes. A person stops the run, or the limit is raised;
   `TraniborRunWaitingForSlot` fires after fifteen minutes, as for any wait.
7. **The limit moves while runs wait.** Zero: no agent starts, and the reason says so. Lowered below the
   agents at work: none is stopped, and the next one starts when enough have ended. Raised or removed: the
   next look passes.
8. **A run refused after its wait leaves no run**, as any refused stage (its organisation was suspended
   meanwhile, no budget is left): its row goes, and the journal keeps that it was queued. A run whose
   interpreter died while it waited is closed.

It shows as any queued run does: `queued_reason` ("waiting for a place in its organisation (5 of 5 agents at
work; 2 queued before it)") wherever a run is shown, `queued` and `oldest_queued_at` in the capacity card, the
wait series of `/metrics`. `GET /platform/capacity` adds `queued_by_organisation_limit`, the part of `queued`
held back by this limit, because raising `maxActive` does nothing for it.

## Alternatives rejected

- **The executor's queue enforces it**, beside `maxActive` and `maxActivePerProject`. Its order, its reasons and
  its timeout would come for free. But a run reaches that queue with its budget reserved and its key minted; the
  queue counts what is in one namespace, and an organisation's projects may have one each (`k8s_job`), or run
  on an executor with no queue (`local`, `tekton`, `aca`); and its caps are soft, two workers may admit one run
  too many. A run held back by its organisation at the head of a shared queue would also have to be stepped
  over at each poll by every other organisation's.
- **One long activity that waits.** A worker runs a bounded number of activities: twenty waiting runs would stop
  every other activity of the queue.
- **The refusal made retryable.** Each try would prepare the stage, reserve and roll back; the interpreter's
  retry policy ends after five; and nothing would order the runs among themselves.
- **Only activities change, no workflow.** `await_run`'s bounds are set by the workflow from the run's
  budget: a longer wait would end as a queue timeout and count as an attempt.

## Consequences

- An extension that still refuses beyond a number keeps refusing: nothing changes for it until it declares its
  limit. On a core older than this one, `declare_concurrency_limit` does not exist: an extension that supports
  both looks for it.
- A run prepared and queued at the executor holds its organisation's place although its sandbox has not started.
  Without that, two runs could pass the limit between their preparation and their start. No place is lost by
  it (the cluster had no slot to give), but inside one organisation a run already prepared stays ahead of a work
  item further along that came later.
- A run left open by an interpreter that was terminated from outside holds its place until its row is closed,
  as it held a place of the count before.
- While a release rolls out, an interpreter still played by a worker of the previous one does not know the word
  `waiting`: its work item is marked dead, as the refusal did, and a person restarts it. The window is the
  rollout, for an organisation at its limit.
- `runs` gains one nullable column; no data step.
