# Plan 2026-12-18 — a software ticket's lead time: what the platform adds to the agents' work

Stream **S101**. Origin: the review of a real work item of a production project on 2026-12-17 (a role
change, size M, risk high), which took 2 h 37 from its triage to its verification on dev.

## What was measured

Read from the run records of the work item (`GET /runs/{id}`, field `tokens`) and its timeline:

| Item | Time | What it is |
|:--|--:|:--|
| 14 agent steps, end to end | 81.5 min | `started_at` → `ended_at` of each run |
| waiting for the maintainer's pull request approval | 60.4 min | a person |
| waiting for the specification's approval | 3.1 min | a person |
| between a run's end and the work item's state change | 12.3 min | 15 to 107 s after each run |
| between a state change and the next run | < 1 min | 2 to 10 s each |

Four findings follow, each one a story below.

1. **A run's duration hides its wait for a runner slot.** `started_at` is written when the run is
   created, before the executor admits it (`max_active`). The release-notes step lasted 15.6 min for
   five model requests: fifteen runs of the same project were in flight in that window for three
   slots, and six of them belonged to findings the agents had opened themselves. A triage of the same
   window took 11.4 min, a plan 24 min. Nothing in the record tells a wait from work.
2. **Runs on a lent subscription report no requests and no tokens** (`requests: 0`), so their turns
   cannot be counted; the only measure of the context pack's effect is gone for those runs.
3. **A review round re-runs every step after the fix.** One round of changes cost address (3.6) +
   test (5.0) + docs (1.8) + review (3.0) min plus the settle lag: about 16 min. Another work item of
   the project made three rounds, 30 runs. The re-review starts from zero, not from what it asked.
4. **The deployment check waits with a model.** The dev check holds a runner slot and a model session
   for 12.7 to 17 min, mostly polling the CI run of `main` and the Argo CD sync.

The 2.3 M input tokens of the development step are not a re-read of the repository: 37 requests of
about 62 k tokens each, 96 % served from the cache (0.72 USD). Keeping an agent's memory from one
step to the next is not a remedy: the reviewer's independence from the implementer is deliberate.

## Stories

### S101-00 · docs(plan): a software ticket's lead time, what the platform adds to the agents' work

This page, the backlog's stories and the stream's status rows.

Waves: wave 1 runs S101-01 to S101-04 in parallel; wave 2 S101-05 and S101-06. Each story is one PR.

### S101-01 · contract(api), feat(orchestrator, adapters, web): a run's phases are measured

`queued_at` (the run is created), `admitted_at` (the executor gives it a slot), `ready_at` (the agent
or job starts), `ended_at`, `settled_at` (its outcome is applied to the work item); the run's page and
the work item's timeline show the wait for a slot apart from the work. A run on a lent subscription
records the requests and tokens its agent reports. ADR 0320.

### S101-02 · feat(adapters, orchestrator): the run of a work item further along is admitted first, and a job step takes no agent slot

The executor admits queued runs by a priority the orchestrator sets: a work item past a human approval
before one being triaged, a work item an agent opened as a finding last, first come first served
within a class. A `job` step (ADR 0056) has its own cap and never waits behind agents. ADR 0332 (the numbers 0321 to 0331 were taken meanwhile).

### S101-03 · fix(orchestrator): a run's outcome reaches the work item within seconds

Measure, from the interpreter's Temporal history, what runs between a run's end and the state
change (outcome, gates, diff, artifacts), and cut it under 10 s at the median. No ADR unless the
remedy changes a guarantee.

### S101-04 · contract(schemas), feat(orchestrator, runner): a review round re-checks what changed

The platform measures which kinds of files a step changed (code, tests, docs) and a workflow's `when`
can read it, so a fix that touches no code goes straight back to its reviewer; a reviewer run again is
given the commit it last reviewed and its own remarks; a work item escalated after too many rounds can
be sent back to fixing, not only abandoned (issue #3306). ADR 0329 (0322, 0325 and 0326 went to other work).

### S101-05 · contract(schemas), feat(orchestrator): two steps from one state run at the same time

A workflow declares steps that start together from one state and a state they meet in, so the review
and the security review of a change run side by side. Recorded histories replay unchanged. ADR 0330 (0323 was taken meanwhile).

### S101-06 · contract(schemas), feat(orchestrator, web): a transition's `when` reads the work item's values, and the pull request card says its risk

`when` reads the latest value of any output of the work item (`risk`, `size`), not only the last
step's, so a workflow can let a low-risk change skip the maintainer's approval when its project
chooses it; the approval card shows risk, size, the verdicts and the reviewers' suggestions. ADR 0331 (0324 was taken on main, 0330 by S101-05).

## Outside this repository

- The organisation's delivery plugin: the deployment wait as a step without a model (a job), the
  agent's check starting once the deployment is in place; the reviewer separating blocking remarks
  from suggestions; release notes written at release time from the changes' files, not per ticket.
- The project's workflows adopt the stories above once a release carries them.
