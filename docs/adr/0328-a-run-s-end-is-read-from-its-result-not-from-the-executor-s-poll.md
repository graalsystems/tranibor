# 0328 — A run's end is read from its result, not from the executor's poll

- **Status**: proposed, 2026-12-18 (S101-03)
- **Concerns**: `await_run` (`activities/execution.py`, `_until_a_result`), the orchestrator setting
  `run_result_poll_seconds` (`TRANIBOR_RUN_RESULT_POLL_SECONDS`), the interpreter's settling of a run
  (`interpreter_parts/stages.py`, marker `diff-collected-beside-the-spend`), the `tracker` queue's worker;
  the measure in [the S101 plan](../plan/PLAN-2026-12-18-ticket-lead-time.md)

## Context

A real work item of a production project (2026-12-17, 14 runs) changed state 15 to 107 s after each of its runs
ended. Read from the interpreters' Temporal histories, the runs' `ended_at` and the state changes of the same
project (129 runs, 10 to 18 December), the lag splits into three parts:

| Part | Median | p90 | What it is |
|:--|--:|--:|:--|
| the run's `ended_at` → `await_run` returns | 42.6 s | 57.2 s | the activity sleeps `heartbeat_seconds` (60 s) between two polls of the executor; the runner's result, posted before its pod ends, waits for the next one |
| `await_run` returns → `mirror_state` starts | 8.7 s | 19.5 s | `collect_spend` (0.7 s), `record_run_outcome` (0.5 s), `collect_run_artifacts` (4.5 s), `evaluate_gates` (3.6 s), one after the other |
| `mirror_state` → the state change | 1.3 s | 4.0 s | the state written with the tracker's mirror |
| **total** | **52.0 s** | **72.4 s** | |

Two findings are structural:

1. **The end of a run was only seen by the executor's poll.** `await_run` read the run's row and asked the executor
   once per `heartbeat_seconds`: one pace for three needs (the heartbeat Temporal checks, the cost of asking the
   executor, and noticing the end). The end was written by the API the moment the runner posted it.
2. **The settling runs on a starved worker.** `collect_run_artifacts`, `evaluate_gates` and `mirror_state` are on the
   `tracker` queue, whose worker the chart sizes at 500m CPU and which also runs the trackers' reconciliation loops.
   In production that worker was CPU-throttled in 80 to 92 % of its scheduling periods all day (cAdvisor's
   `container_cpu_cfs_throttled_periods_total`), and its activities spent most of their time before their first call
   to the forge: 9.7 of the 11.5 s of one `collect_run_artifacts`, 4 of the 6.4 s of the `evaluate_gates` after it
   (the worker's own request log). The same bundle load takes 0.5 to 0.7 s on the `executor` worker, unthrottled.

## Decision

1. **`await_run` reads the run's result between two polls of the executor.** Every `run_result_poll_seconds` (1 s by
   default) it reads whether the run's row holds a result (one indexed read, not the project's bundle, not the
   executor); a result written ends the sleep, and the loop returns it as it always did. The executor is still asked
   every `heartbeat_seconds`, and that ask still ends a run that posts nothing (a pod failed, a run lost). JSON `null`
   is no result. `0` turns the read off. No workflow command changes: the activity's input and outcome are the same.
2. **The run's diff is collected beside its spend and outcome.** `collect_run_artifacts` (`tracker`) starts with
   `collect_spend` then `record_run_outcome` (`executor`): neither reads what the other writes, and the gates, which
   read both, still start once both are done. Behind the marker `diff-collected-beside-the-spend`; a history recorded
   before it replays the sequence it holds. A run a person stopped never has its diff collected, as before.
3. **The settling worker is sized like the others where it lags.** The deployment guide says so; the chart's default
   is not changed by this record, since an installation that overrides it (as the one measured does) would not see it.

No gate is weakened: the gates judge the same commit, read the same facts (the source control's count of the diff
replaces the runner's before they run), and every activity stays idempotent.

## Consequences

- The detection part falls from about 43 s to under a second. Replayed on the 129 measured runs, the projection is a
  median of 9.0 s (10.6 s with the first remedy alone), 57 % of the runs under 10 s; the rest is the starved worker.
  Production timing is proven only once a release carries the change.
- An executor worker with N runs in flight makes N small reads a second on the database: 40 runs, 40 reads of one row
  by its key.
- What is left of the lag is the `tracker` worker's CPU and the two forge reads each of `collect_run_artifacts` and
  `evaluate_gates` make (an installation token and the branch's head are fetched again by each activity).

## Alternatives discarded

- **A signal from the API to the interpreter.** The interpreter waits on an activity, not on a signal: cancelling
  `await_run` on a signal changes every recorded history's commands, and the activity would still have to read the
  result it was told about. The read gives the same second without touching the workflow.
- **A shorter `heartbeat_seconds`.** It also sets how often the executor's API is asked for every run in flight (the
  sandbox claim, the sandbox, the pod's log) and how often the live log tail is copied: a 1 s pace would multiply that
  load sixty times to learn something the database already holds.
- **`evaluate_gates` beside `collect_run_artifacts`.** The gates read the facts the diff collection writes
  (`diff_files`, `diff_lines` in `evidence.facts`): side by side, a gate could judge the runner's count instead of the
  source control's.
- **PostgreSQL `LISTEN`/`NOTIFY`.** A dedicated connection per worker and a second path to keep correct, for less than
  a second's gain over the read.
