# 0329 — A review round re-checks what changed

- **Status**: proposed, 2026-12-18 (a real project's review rounds, measured on 2026-12-17; issue #3306)
- **Concerns**: the measured outputs `changed_code`, `changed_tests`, `changed_docs`
  (`tranibor_contracts.delivery.CHANGED_OUTPUTS`, `change_kind`, `changed_kinds`; `tranibor_core.dsl.measured`);
  the runner's publication (`_measure_changed_kinds`, the `end_commit` report); the interpreter's selection
  (`StagesMixin._outputs_of`, marker `measured-outputs-for-when`) and `load_context`; the DSL validator
  (`outputs.measured`); the stage input's `previous_run` and `delivery.previous_run_head`
  (`stage-input.schema.json`, `activities/previous_run.py`, the runner's `previous_run.py`); the request of a
  work item whose reviews ran out (`HumansMixin`, marker `send-back-after-changes-requested`,
  `request_wording.send_back_payload`); story S101-04 of
  [the plan of 2026-12-18](../plan/PLAN-2026-12-18-ticket-lead-time.md). Builds on
  [ADR 0106](0106-a-workflow-chooses-its-next-step-from-the-agent-s-answer.md) (`when` on outputs) and
  [ADR 0315](0315-a-merge-refused-on-a-conflict-follows-the-workflow-and-the-next-step-resolves-it.md) (a step
  input the platform prepares).

> **Amended by [ADR TRANIBOR-18](TRANIBOR-18-fresh-context-true-means-a-fresh-context.md)**: a step whose actor declares
> `fresh_context: true` gets no `previous_run` outputs and no `previous_run_head` (only a refusing guarantee's
> verdicts); any other step is also told which declared inputs changed (`previous_run.changed_inputs`).

## Context

A production project's development workflow reviews a change after it is coded, tested and documented. A
review that asks for changes sends the work item to a responder, then back through the tests, the
documentation and the review: `addressing_review → implemented → tested → documented → reviewed`. Measured on
2026-12-17, one round cost about 16 minutes (address 3.6, test 5.0, docs 1.8, review 3.0, plus the settling
lags); another work item made three rounds and 30 runs. Three things made a round cost what it cost:

1. **The tests and the documentation ran again whatever the fix touched.** A fix that renamed a word in a
   README was tested for five minutes. The workflow could not say otherwise: `when` (ADR 0106) reads what an
   agent answers, and what a fix changed is not something to take on an agent's word.
2. **The second review started from zero.** It did not know what it had asked nor what changed since; it
   read the whole change again and could ask for something new instead of checking its remarks.
3. **After the last round, only the abandon was offered** (#3306). The review's `on_changes_requested` spent,
   the work item escalated to `needs_human`, and its request read "Approve the move to Abandoned?". Its
   **Send back** left the work item where it was and asked again. A maintainer who agreed with the review had
   to publish a workflow with more attempts, pause, rerun, migrate and resume through the API.

Keeping one agent's memory from step to step is not the remedy: the reviewer's independence from the
implementer is deliberate. What the reviewer needs is its own earlier judgement, and the delta.

## Decision

1. **The platform measures which kinds of file a step's own commits changed, and `when` reads them.**
   - After an agent's or a job's step, the runner lists the files changed since the commit the run started
     at (S22-11: never since the base branch, which would count the earlier steps) and classifies each as
     `code`, `tests` or `docs` (`change_kind`, rules in the reference: prose by extension or conventional
     name, tests by folder or file name, documentation by folder, everything else code). It writes
     `changed_code`, `changed_tests`, `changed_docs` (booleans) as measured facts (`evidence.facts`, named in
     `evidence.measured`, ADR 0045), overwriting whatever the agent wrote there.
   - The interpreter hands them to `when` as outputs of the step (`stage_outputs`): the agent's outputs
     without those names, plus the measured facts marked as measured. A value an agent writes under one of
     the names is dropped, and a fact not marked as measured is not read. A restarted interpreter reads them
     back the same way (`load_context`).
   - A workflow reads them without declaring them; the validator refuses a step that declares one
     (`outputs.measured`). A step without a repository, or a runner built before this ADR, measures nothing,
     and a `when` on them takes the default.
   - The classification is the platform's, the same for every project. A project mapping is not added:
     it would need a project setting carried to every runner, and the defaults lean to `code`, so what is
     not recognised re-tests.
   - The contract's vocabulary stays where ADR 0181 put it: the names, the kinds and the rules are the
     `software-delivery` plugin's section (`tranibor_contracts.delivery`); the core reads "measured outputs".
   - Behind the marker `measured-outputs-for-when`, asked only for a result that names one of them
     (measured, or written by its agent): a history recorded before it replays as it was.
2. **A step that runs again is given its previous run.** `prepare_stage` finds the last run of the work
   item's current pass that ended `done` on the same transition, or by the same actor on another one, and
   writes into the stage input `previous_run` (its id, attempt, transition, end, and its inline outputs, each
   text cut at 20 000 characters) and `delivery.previous_run_head`, the commit that run judged: the head the
   runner reports once it committed (`artifacts.reports.end_commit`, new), else the commit it started at.
   The runner appends both to `.tranibor/task.md`, with `git diff <commit>..HEAD`, framed as data written by
   an agent. Both fields are absent, and not written, on a step's first run, so a first run's stage input is
   the document it was. It is an activity's input, built from the database: no interpreter change.
3. **A work item whose reviews ran out can be sent back to fixing** (#3306). While a work item is parked by
   an escalation of a transition that declares `on_changes_requested` (and no `on_fail`), the request of the
   step that leaves the parking state, when that step declares no `on_reject` of its own, says why it waits
   ("`t-review` asked for changes 2 times. Send the work item back to *Review changes* with what to fix, or
   approve the move to *Abandoned*.", `reason: changes_requested_spent`, `send_back_to`). **Send back** (a
   rejection with a reason, the gesture the console already offers on an abandon) sends the work item to
   `on_changes_requested.to`; the review gets one more attempt (S27-13's allowance, as a replay); the
   person's words are kept as `human_feedback` (as every sent-back request's are), which the fixing step
   reads when it declares that input. **Approve** abandons, as before. Behind the marker
   `send-back-after-changes-requested`, asked only on such a parking.

## Consequences

- A workflow writes, after its responder: `{ from: addressed, to: documented, by: platform, when: {
  changed_code: false } }` beside the default `{ from: addressed, to: implemented, by: platform }`, and a fix
  that touched only prose goes straight back to its reviewer. Existing workflows change nothing until they say
  so.
- A reviewer run again reads its verdict, its remarks and the commit it judged. Whether its instructions use
  them is the agent's (the organisation's delivery plugin's reviewer is changed outside this repository).
- A maintainer who agrees with a review that ran out sends the work item back to fixing in one gesture. The
  review then escalates again if it asks once more: one attempt per gesture, never a fresh allowance.
- A runner built before this ADR refuses a stage input that carries `previous_run` or
  `delivery.previous_run_head` (`extra=forbid`): the step's second and later runs fail loudly on it until the
  runner is upgraded. A person's own runner (ADR 0262) must be upgraded with the platform.
- Not decided here: a project mapping of the kinds; a measure for a step whose commits a runner did not make
  (a hosted container's are the runner's, ADR 0080, and are measured); the previous run of a job step (a job
  is prepared by `prepare_job`, which does not read it); a send back after an `on_fail` escalation; a send back from a state that offers several human transitions
  (ADR 0320: the person chooses among them, and the request keeps its wording); an
  interpreter restarted from the database before it read its parking (S22-41) keeps the former behaviour
  until a rerun or an answer makes it read where it parked.
