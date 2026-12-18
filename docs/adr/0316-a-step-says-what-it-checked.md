# 0316 — A step says what it checked: `evidence.checks`, written by whoever checked, shown under the step

- **Status**: proposed, 2026-12-17 (the product owner's review of a real project's journey map, stream S98;
  [issue #3242](https://github.com/graalsystems/tranibor/issues/3242)); accepted when the owner merges it
- **Concerns**: `tranibor_contracts.stage.{Evidence.checks, EvidenceCheck}` and `stage-result.schema.json`;
  `tranibor_runner.dod.{with_code_checks, merge_evidence}`, `tranibor_runner.job`, the agent's `task.md`;
  the console's journey map, step panel and evidence card (`apps/web/src/lib/checks.ts`); builds on
  [ADR 0045](0045-the-provenance-of-a-signal.md) (who established a signal),
  [ADR 0056](0056-a-deterministic-step.md) (a job's facts are measured) and
  [ADR 0181](0181-the-contracts-speak-no-trade.md) (the contracts name no trade)

## Context

A work item's journey map showed "✓ 39 tests pass" under its triager, its spec writer and its planner. None of
them tested anything. The runner runs the repository's test, lint and typecheck commands after every agent step,
whatever the step does, and records their result as named facts (`tests_run`, `tests_failed`, …). The map
printed `tests_run` under any box whose last attempt had it. For a step that changed no file, that number is the
base branch's tests: it says "the repository was healthy", not "this step was verified". The person reading the
map asked why the triager had tested. #3259 stopped the map from showing that count under a step that changed no
code and whose role is not to test; it fixed the symptom for tests only.

The fix cannot be "hide the tests unless the step wrote code" alone. A code agent's "37/37" is right. But a
security agent that ran a scan, a data-quality job that tested rows against rules, an agent that checked a
document against a compliance policy each verified something a person wants to see under the step, and none of
them has tests. Before this ADR they could only write flat `facts` (`critical_vulns: 0`), which the map never
showed and the panel showed as a raw key.

## Decision

1. **`evidence.checks`: a list of what the stage verified, for a person to read.** Each check is
   `{name, label, outcome, passed?, total?, detail?}`: `name` a stable key (`^[a-z][a-z0-9_-]{0,47}$`, unique in
   the list), `label` what was checked in the work item's language, `outcome` one of `passed`, `failed`,
   `warning` (passed with reservations) or `info` (a measure without a verdict), `passed`/`total` when it is
   countable (`passed` ≤ `total`), `detail` the rest in a few words (≤ 160 characters). At most 20. The contract
   names no check: "tests" is not a word of it (ADR 0181).
   - **An agent** writes its own in `.tranibor/result.json`; `task.md` tells every agent how, in one short
     section, and to report only what it checked in this step.
   - **A job** writes them in `.tranibor/job.json` beside its `facts`; like its facts they are **measured**
     (ADR 0056 §5): the platform ran the code that says them. A malformed check fails the job
     (`job_result_invalid`), as a malformed fact does.
   - **Who established it** is `checks.<name>` in `evidence.measured` (ADR 0045): the console says "observed"
     or "declared" beside each, as it does for facts. An agent cannot list itself there.
2. **The runner turns the repository's commands into checks only when the work item's code changed.** Once the
   diff is measured, `with_code_checks` adds `tests` (with `passed`/`total` from the counts), `lint` and
   `typecheck` when they ran and `diff_files` > 0 (measured, never an agent's). On an unchanged tree it adds
   none. The facts stay as they were in both cases: the guarantees that read them keep reading them, and green
   tests on an unchanged tree remain the "already fixed" proof (`already_fixed_proven`). On a name both use, the
   runner's check replaces the agent's (`merge_evidence` merges checks by name, as it merges facts).
3. **The console shows the checks, never a count it cannot attribute.** Under a box of the journey map: the
   checks, the worst outcome first, two at most, then "+n" ("✗ GDPR clauses 11/12  ⚠ Critical vulnerabilities
   +1"). In the step panel and the evidence card: one row per check, its label, outcome, count and detail, with
   its provenance; a runner's check replaces the former fact row of the same name. The runner's three labels are
   translated; every other label is shown as its author wrote it. A result that lists no checks (written
   before this ADR, or by an agent that checked nothing) keeps the rule of #3259: its test count only under a
   step that changed code or whose role is to test.
4. **A check is shown, never gated.** A guarantee reads `facts` (`evidence_facts`), which stay the place for a
   value a gate compares. An agent that wants a check to stop a work item writes the fact too. Gating on checks
   would make the agent's own words decide, which `evidence_facts` with `measured` was built to avoid.

## Not decided here

- **Not running the commands after a step that cannot have changed anything.** #3242 proposed it to save a test
  run per triage, spec and plan step. Two things stand in the way and are left to that issue: a step that may
  write and changed nothing needs its measured tests for the "already fixed" exit, and a read-only step's red
  tests are kept measured for the guarantees that judge them (S59-25). Knowing that no guarantee of the step's
  transitions reads the test facts needs the orchestrator to say so in the stage input: a contract change of
  its own.
- **A check that links to a report** (a scan's full output as an artifact). An agent writes the report as an
  output (ADR 0049) and names it in `detail`.

## Consequences

- The triager's box on a new work item shows nothing under it, or what the triager says it checked; the
  developer's shows "✓ Tests 37/37"; a security agent's shows its scan, a data job its rules.
- Every agent's `task.md` grows by one short section; agents that never verify anything ignore it.
- A plugin's agent or job names its own checks; the console needs no change to show a new trade's.
