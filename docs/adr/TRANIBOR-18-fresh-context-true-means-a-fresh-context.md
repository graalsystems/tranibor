# TRANIBOR-18 — `fresh_context: true` means a fresh context

- **Status**: accepted, 2027-01-01 (TRANIBOR-18)
- **Concerns**: the stage input's `previous_run` (`PreviousRun.changed_inputs`) and the non-serialised
  `StageInput.input_digests` (`packages/contracts`, `stage-input.schema.json`); `activities/previous_run.py`
  and `activities/stage.py` of the orchestrator; the runner's `previous_run.py`; the `reviewer` actors of
  eight shipped workflows. Amends [ADR 0329](0329-a-review-round-re-checks-what-changed.md) §2.

## Context
`AgentActor.fresh_context` reached the plan and nothing read it. Every step that ran again was handed its last
`done` run on the same transition, or by the same actor on another: its outputs, the commit it judged, and the
advice to "start from what it concluded instead of from zero". For a step that judges or writes a document
(a specification, a plan) that is the wrong anchor: the branch did not change, the document did. A second
specification review repeated its first conclusions and missed a gap the same agent found with no former
answer; a writer moved back to its step returned the former text unchanged. The reference said
`fresh_context: true` "starts without the previous runs' context". It did not.

## Decision
1. **The flag is honoured.** A step whose actor declares `fresh_context: true` gets no former outputs, no
   `delivery.previous_run_head` and no advice to start from a former conclusion. It keeps the verdicts
   (`gate_failures`) of a guarantee that refused its last `done` run (a guarantee that refused it refuses the
   same retry, #3252), and every declared input (`human_feedback`, what a person refused, included), which
   travel as documents. Without a refusal, its `previous_run` is absent.
2. **A step that is not fresh is told which declared inputs changed.** `prepare_stage` hashes (SHA-256 of the
   canonical JSON) each input the step reads, and stores the map in the dict kept in `Run.stage_input`
   (`input_digests`). The next run reads the previous run's map and sets `previous_run.changed_inputs` to the
   inputs whose digest differs, or that the previous run did not hold (another transition of the same actor).
   The task then says these inputs changed and must be read again, and still gives `git diff <head>..HEAD`.
   A previous run recorded before the digests makes no claim: `changed_inputs` is absent and the text is
   today's. Inputs the platform rewrites on every pass (`merge_conflict`, CI logs, `human_feedback`) are listed
   each time, which is correct: they did change.
3. **Code reviewers keep ADR 0329.** The `reviewer` of `dev-feature`, `dev-fix`, `hotfix`, `refactoring`,
   `advanced`, `full-auto`, `dev-simple` and `dev-complex` reviews a code diff and drops `fresh_context`
   (their `metadata.version` goes up by one). The judges of a document (`critic`, `spec_reviewer`,
   `security_reviewer`, `secops`, `compliance`, `checker`, `scanner`) keep it, so they now start fresh. A
   writer moved back to its step gets a fresh look by declaring the flag.
4. **Cost is measured, not assumed** (below).

### Where the digests live
`Run.stage_input` is read back as a `StageInput` (`extra=forbid`) by `GET /input` (the runner's own door),
`outcome`, `run_key` and `execution`. A bare extra key would have failed every run. `StageInput.input_digests`
is therefore a field with `exclude=True`: the model accepts it, and no serialisation (`model_dump`,
`model_dump_json`, the API response) writes it. `prepare_stage` adds it to the stored dict only, not to the
model and not to the dict the activity returns, so no runner and no Temporal history holds it. Tests:
`packages/contracts/tests/test_stage_input_changed_inputs.py`,
`apps/orchestrator/tests/test_previous_run_fresh_context.py`.

## Alternatives rejected
- **A new DSL key ("fresh, but with the delta").** Two keys for one question of how much of the past a step
  sees, and every shipped workflow to migrate. Rejected: the flag already says "fresh"; the delta is given to the
  steps that do not declare it, and a code reviewer that wants it drops the flag.
- **Honour the flag and add no `changed_inputs`.** Simpler, but a step that is not fresh and judges a document
  would still be told to judge "what changed" from a branch that did not change. Rejected: that is the second
  half of the defect.
- **Digests in a new column of `runs`.** Needs a migration and an expand/contract rollout for a value only
  `prepare_stage` writes and `previous_run_from` reads. Rejected for the stored dict, made safe by the
  non-serialised `StageInput.input_digests` (see "Where the digests live").
- **Versioning the work item's documents** to compute what changed. The exact answer, but a storage and API
  change far beyond this defect. Rejected here; digests answer the only question asked (changed or not).
- **Dropping `fresh_context` from every reviewer.** Keeps the ADR 0329 delta everywhere, and leaves the
  document judges anchored on their first answer, which is the observed failure. Rejected: only the code
  reviewers, whose second pass is a small diff, drop it.

## Consequences
- **Deploy runner images before the orchestrator.** `PreviousRun` is `extra=forbid`: a runner built before
  `changed_inputs` refuses a stage whose previous run has some (loud, as for the other fields). The
  orchestrator is the only writer of the field. `input_digests` does not have this problem.
- Fresh reviewers lose the ADR 0329 delta; the eight code reviewers above do not.
- Threat model: no new trust boundary. The digests are hashes of the item's own documents; a previous run's
  outputs stay framed as agent-written data.
- Rollback: revert the PR. Stored digests are inert; a code rollback keeps the contract field (revert the other
  commits first) because older code that re-validates the stored dict would refuse the key.
- Not done: a new DSL key ("fresh but with the delta"); versioning of documents; two copies of the flag outside
  this change (`tests/testkit/.../train_templates/advanced.yaml`,
  `templates/software-delivery-governed/workflows/governed-delivery.yaml`).

## Measurement
The question: what does a second-pass review cost with and without a previous run? The query, read-only, on a
deployment's database:

```sql
SELECT (stage_input -> 'previous_run') IS NOT NULL AS had_previous_run,
       count(*)                                      AS runs,
       avg((tokens ->> 'tokens_in')::numeric + (tokens ->> 'tokens_out')::numeric) AS avg_tokens,
       avg(cost_usd)                                 AS avg_cost_usd,
       avg(extract(epoch FROM ended_at - started_at)) AS avg_seconds
FROM runs r
WHERE r.stage_role = 'review' AND r.ended_at IS NOT NULL
  AND EXISTS (SELECT 1 FROM runs p
              WHERE p.work_item_id = r.work_item_id AND p.actor = r.actor
                AND p.id <> r.id AND p.ended_at < r.started_at AND p.result ->> 'status' = 'done')
GROUP BY 1;
```

**No figure is given.** The sandbox this change was written in has no database of stored runs (no database
URL, no network), so the query was not run: there are 0 runs counted, not a small sample. The cost of
dropping a former answer is therefore unmeasured here. The query is in this ADR so that a person with access
can fill the table in; the code reviewers, whose second pass is the case ADR 0329 measured (about 16 minutes a
round on 2026-12-17), keep their delta in the meantime.
