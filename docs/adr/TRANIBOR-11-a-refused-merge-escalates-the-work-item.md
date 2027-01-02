# TRANIBOR-11 — A refused merge escalates the work item instead of failing the interpreter

- **Status**: proposed, 2026-12-31 (TRANIBOR-11, found while working on TRANIBOR-7)
- **Concerns**: the interpreter's merge (`interpreter_parts/system.py` `_merge`, `interpreter_parts/refusals.py`
  `merge_refusal`, marker `merge-refusal-escalates`); the wire types `HeadMoved` and `MergeUnpinned`
  (`tranibor_core.step_effects`); the `enqueue_merge` activity's messages (`source_control.py`). Builds on
  [ADR 0171](0171-what-is-merged-is-what-was-judged.md) (what is merged is what was judged),
  [ADR 0275](0275-a-work-item-changes-any-of-its-projects-repositories.md) §7 (`PartiallyMerged`) and
  [ADR 0315](0315-a-merge-refused-on-a-conflict-follows-the-workflow-and-the-next-step-resolves-it.md).

## Context

`enqueue_merge` raises typed, non-retryable refusals. The interpreter handled two of them: `MergeConflict`
(it follows `on_fail`, ADR 0315) and `PartiallyMerged` (it escalates, ADR 0275 §7). The two others,
`HeadMoved` (the pull request's head is not the commit the gates judged, ADR 0171 §7) and `MergeUnpinned`
(the connector or the forge cannot name a commit), were re-raised: the interpreter failed, the console showed
the work item dead, and nothing moved until a person started it again. A moved head is an ordinary event (a
push racing the merge, a bot's commit); an unpinned merge is a connector condition a person must fix. Every
other typed refusal of the platform already escalates (`NoBranch`, `StartRefused`, the configuration
refusals, `PartiallyMerged`).

A work item parked by an escalation does not end: its interpreter stays running in the escalation state with
its resume point stored. `mark_agent_ready` therefore does not restart it. The gesture that works is
"Replay the stage" (`rerun_stage`): the interpreter returns to the merge transition's state, closes the open
request as superseded and gives the transition one more attempt, whose gates judge the head as it stands.

## Decision

1. **`HeadMoved` and `MergeUnpinned` escalate.** `_merge` tries `merge_refusal` after `_partially_merged`;
   `_refusal_escalates` does the rest: `engine.escalate` goes to the transition's `on_fail.escalate_to`, else
   the `on_question` state, and a `kind="approval"` request asks the question with `reason` `head_moved` or
   `merge_unpinned`. One mapping of wire type to reason lives in `refusals.py` (`MERGE_REFUSALS`); a future
   refusal of the same kind (a sign-off refusal) is one more entry.
2. **Why escalation, and not back to the approval step or `on_fail`.** A moved head needs a person so that
   the gates judge the new head, and a bot that keeps pushing would otherwise loop. `MergeUnpinned` is
   deterministic: an automatic retry refuses the same way forever.
3. **No target keeps today's behaviour.** A merge transition whose escalation would land on its own `from`
   state still fails the interpreter with the activity's error, as for the other refusals.
4. **Replay safety.** The branch is behind `workflow.patched("merge-refusal-escalates")`, asked only once the
   error's type matches and the target is not the transition's `from` (the order `_refusal_escalates`
   enforces). No archived history holds a `HeadMoved` failure; `tests/replay/histories/
   wi-merge-head-moved-escalates-TRANIBOR-11.json` records the new path.
5. **The messages say the right gesture.** The two "nothing merged" messages of `enqueue_merge` say "Replay the
   stage", not "Start the work item again (`mark_agent_ready`)", and so does the request's question. The
   `PartiallyMerged` message has the same stale advice and is left as it is (reported as a finding).
6. **The wire types live in `tranibor_core.step_effects`**, beside `NO_BRANCH`, `PARTIALLY_MERGED` and
   `MERGE_CONFLICT`, because the orchestrator may not import the plugin. Their values are unchanged.

## Consequences

- This **supersedes** the sentence of [ADR 0315](0315-a-merge-refused-on-a-conflict-follows-the-workflow-and-the-next-step-resolves-it.md)
  saying that a `HeadMoved` "still stops the interpreter", and amends item 7 of ADR 0171.
- A pull request can now sit in `needs_human` with an open request instead of a failed workflow.
- Rollback: revert the change. A work item already parked with the marker in its history hits
  non-determinism on replay if it passed through the new branch, so resolve or restart those first. No data,
  schema or contract changes.
- Not covered: sign-off refusals (no such error type exists), automatic re-judging of the new head, other
  `enqueue_merge` failures.
