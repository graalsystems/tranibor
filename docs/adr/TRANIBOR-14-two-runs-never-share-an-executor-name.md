# TRANIBOR-14 — Two runs never share an executor name

- **Status**: accepted, 2026-12-31 (TRANIBOR-14)
- **Concerns**: `tranibor_adapters.executor.run_name`, and the `start` of `agent_sandbox`, `k8s_job`, `tekton`, `aca`
  and `local_docker`; builds on [ADR 0008](0008-idempotence-and-run-id.md) where it concerns replay

## Context

`start` derived the name of a run's object by cutting the run id, and the cut removed what tells two runs apart. A
run id is `<work item id>-<transition id>-<attempt>`, the work item id being 36 characters. On `agent_sandbox`,
`k8s_job` and `tekton` (`run-` and 63), a transition of 21 characters or more lost its attempt: attempts 1 and 2 of
`t-check-corrected-spec` were one claim, the second `start` adopted the first's claim, and the run failed in two
seconds with `invalid_result`. On `aca` (32) every run of a work item was one job; on `local_docker` (60), ids above
47 characters collided. Lowercasing (and `_` to `-`) also merged `A-1` and `a-1`.

## Decision

1. **One function, `run_name(run_id, *, prefix, limit)`, for every executor.** While `prefix + run_id` fits and the id is
   lowercase letters and digits joined by single dashes, the name is that string: a run that never collided keeps its
   name. Otherwise it is `prefix + head + "-" + digest`: `digest` is 12 hex digits of `sha256` of the original id, `head`
   the id lowered, with other characters turned to `-`, runs of `-` collapsed, cut to what remains and stripped of
   trailing `-`. The name is at most `limit` long, a valid DNS label and free of `--` (ACA refuses it). It is unique up
   to a 48-bit digest, and a clash is refused on the sandbox (3). Prefixes and limits stay each executor's own.
2. **A stored `executor_ref` is never recomputed.** `status`, `cancel`, `suspend`, `resume`, `renew` and `logs` use
   `ref.name` as stored; the orchestrator is unchanged. Accepted gap: a `start` that created an object under the old
   name and crashed before `executor_ref` was stored, replayed after the deploy, makes a second object under the new
   name (only for ids whose name changes: 60+ characters on the Kubernetes executors, an uppercase letter, `_` or `--`,
   every ACA run, `local_docker` ids above 47 characters). On ACA that triggers a second job; on the sandbox the claim's
   `shutdownTime` bounds the orphan. Not tested against a real cluster.
3. **`agent_sandbox` refuses an object of another run, and does not adopt it.** Before adopting a claim, or queueing,
   rewriting or `PUT`ting a Secret, `start` reads the `tranibor/run-id` label; a value present and different (both sides
   through `label_value`) raises `ConfigurationError` before anything is created, patched or overwritten. The same id,
   or no label (older objects), is adopted as before, so `start` stays replayable. `k8s_job`, `tekton`, `aca` and
   `local_docker` keep adopting by name (reported as a finding).
4. **The 63-character guard stays.** The run id is a label value (pods are selected by it), so `refuse_a_long_run_id`
   still refuses, before anything is created, an id above 63 characters on the three Kubernetes executors. With a
   36-character work item id and a one-digit attempt that is a transition of 25 characters or more: "whatever the
   length" stops there on the sandbox, Job and PipelineRun. The transitions this fixes are those of 21 to 24
   characters. ACA and `local_docker` have no such guard and are unique at any length.

## Threat model

- Asset: the run token in the run's Secret, and the sandbox that holds it. Boundary: one namespace, many runs, one
  orchestrator writing in it. Entry point: the run id, built from work item and workflow data.
- Hostile case: two run ids that map to one name, by accident (before) or by construction (a workflow author chooses
  transition ids). Answer: unique names, and refusal when the object found carries another run's id.
- Accepted: the digest is 48 bits; a clash is refused, not adopted. The plain and digest forms are not disjoint (an id of
  the shape `<head>-<12 hex>` could equal another run's digest name), which needs an attempt of 12 digits.

## Consequences

Names that fit and are plain lowercase do not change. Other names change once, for new runs. Rollback: revert; runs under
digest names keep working, as their names are stored.
