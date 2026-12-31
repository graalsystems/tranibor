# 0400 — A step that changed no file runs the repository's commands only when a guarantee reads them

- **Status**: proposed, 2026-12-30 (a production project's runs, measured on 2026-12-22)
- **Concerns**: the gate seam (`tranibor_core.gates.gate(code_checks=)`, `reads_code_checks`,
  `declaration_reads_code_checks`); the software-delivery plugin's `already_fixed_proven` and
  `coverage_delta_min`; the stage input's `transition.checks_unread` (`stage-input.schema.json`,
  `activities/stage_gates.checks_unread_of`); the runner's checks after an agent's turn
  (`Runner._read_or_changed`, the journal's `dod.commands_skipped`). Builds on
  [ADR 0056](0056-a-deterministic-step.md) (the measured facts),
  [ADR 0316](0316-a-step-says-what-it-checked.md) (what a step says it checked) and
  [ADR 0329](0329-a-review-round-re-checks-what-changed.md) (what a step changed is measured).

## Context

After an agent's turn the runner runs the repository's test, lint and typecheck commands. It does so for
every step that cloned a repository, whatever the step did. The rule dates from the first workflow, where
every step wrote code; a triage, a specification, a plan, a review or a check of a deployment write none.

Measured on a production project on 2026-12-22, on a work item that changed two lines (ten runs, 2 h 01 of
agents end to end, 2.41 USD of model):

- the review's agent worked 75 seconds of a run of 7.9 minutes, the triage's 80 seconds of 7.5 minutes, the
  check of the deployment 25 seconds of 6.9 minutes; the journal is silent for about six minutes after each
  agent's result, then the result is posted;
- the review's result carries `tests_run: 1960` under `measured`, with `changed_code`, `changed_tests` and
  `changed_docs` all false: the runner ran the suite on a tree the step did not touch;
- of the workflow's transitions, one is held to a guarantee that reads those facts (`evidence_present`, on
  the tester's). No guarantee of the six other agent steps reads them.

The review's result is the one read in full; the five other steps show the same silent minutes and are
held to no guarantee that reads a check. If each ran the suite as the code says, the same commands ran on
the same commit once per step after the developer's, then in the CI, and nothing read six of those runs:
about forty minutes of the work item, and as many of the sandbox's CPU.

`S59-05` already says a step that changed no file is not asked to repair red checks: they are "measured and
reported". This decision is about the measuring itself.

## Decision

1. **A gate says whether it reads what the repository's commands measured** (`gate(..., code_checks=True)`):
   `tests_passed`, `tests_run`, `tests_failed`, `tests_skipped`, `tests_not_run`, `lint`, `typecheck`. The
   core's `evidence_present` does; the software-delivery plugin's `already_fixed_proven` and
   `coverage_delta_min` do. A declaration whose parameters name one of those facts reads them too
   (`evidence_facts` with `must_be_true: [tests_passed]`). A gate nobody registered is taken to read them.
2. **The orchestrator tells the runner when no guarantee of the step reads them**
   (`transition.checks_unread`, written only when true). A workflow that cannot be read, or a transition
   that is not found, keeps the commands.
3. **The runner then leaves the three commands out when the step changed no file** of the repository since
   it started (the run directory does not count), and journals `dod.commands_skipped`. The project's fact
   commands (`dod.facts`) still run. `lint` and `typecheck` are reported `skipped`, and the test facts are
   absent: never green. A step that changed a file runs them as before and is sent back to repair them as
   before; so does a step the base merge left conflicts to (ADR 0315).
4. **Nothing else changes.** A step held to `evidence_present` runs the commands whether it wrote or not: a
   tester that only runs the suite still measures it. `already_fixed_proven` still reads tests the platform
   ran on an unchanged tree.

## Consequences

- A review, a triage, a specification or a plan that writes nothing ends when its agent ends. On the
  measured workflow, six agent steps of a small work item lose the commands (two of them run together).
- **A step no longer fails for tests that were red before it.** A step that ended `done` with red tests
  failed with reason `tests` unless its workspace was read-only (ADR 0119); a step that changed nothing and
  whose guarantees read no check now measures no test. The step that wrote the tree, the tester's guarantee
  and the CI's still refuse a red change.
- **What a step says it checked (ADR 0316) no longer lists the platform's tests on such a step.** A
  review's card showed "Tests 1960" for a suite the review did not ask for. The card of the step that ran
  them keeps them.
- **Such a step no longer waits for the CI on account of tests it could not run.** A step that ends `done`
  with `tests_not_run`, in a workflow that holds `ci_green` elsewhere, waits for the CI of its pull request
  before its verdict counts (ADR 0312, S99-05). A step that ran no command claims no test, so it has none
  left for the CI to complete: its own guarantees decide at once. The transition that declares `ci_green`
  still waits for it and still refuses a red one.
- **A plugin's gate that reads those facts must say so.** One that does not, on a step that changes no file,
  is refused for a fact that is absent: loud, and fixed by `code_checks=True` at registration. The three
  gates of this repository that read them are named by a test each.
- A runner built before the field refuses a stage input that carries it, as for every field added to the
  stage input: the runner's image is released with the orchestrator's.

## Not decided here

- A step that changed only documentation still runs the three commands.
- The commands still run once per step that wrote, not once per commit: a result measured on a commit is
  not carried to a later step on the same tree.
- A step run by a prompt (ADR 0080), a job (ADR 0056) or a hosted agent keeps its checks as they are.
- The dependencies a sandbox downloads again at each run are another cost, not touched here.
