# 0383 — An organisation's usage is recorded by month, and a finished month is closed

- **Status**: accepted, 2026-12-24 (stream S110)
- **Concerns**: the tables `usage_activity` and `usage_months`, `services/usage_activity.py`,
  `services/usage_months.py`, `usage_metrics.py`, `GET /orgs/{org}/usage` and `GET /platform/usage`; builds on
  [ADR 0326](0326-a-run-s-phases-are-measured.md) (`admitted_at`),
  [ADR 0332](0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md) (`job` steps) and
  [ADR 0347](0347-a-project-s-health-is-measured-week-by-week-by-the-platform.md) (how work ended and where it came from)

## Context

An administrator is asked how many people use the platform and how many agents work at once: to follow adoption,
to size the runner's capacity, to report. For a past month neither could be answered. `User.last_login_at`,
`UserSession.last_seen_at` and `ApiToken.last_used_at` are overwritten by the next use, and a discussion is
deleted after its retention, 30 days by default. The runs keep their instants, but a deleted project takes its
runs with it.

## Decision

1. **A person is active when they write to an assistant or start work**, by any door. Reading, approving,
   deciding, triaging a finding and signing in do not count: a person who only reads or decides is not in the
   figure, and the page that shows it has to say so.
2. **One row per organisation, UTC month, person and door** (`usage_activity`: first and last instant, number of
   actions), upserted in the transaction of the action: an action that is rolled back was not one. The figure
   is taken in two halves, so that no caller has to tell a person from a machine:
   - the **door** is stated once, where a person is authenticated (`deps.current_principal` and the MCP
     transport), on the session that serves them: `console` (the browser and the phone application, which use the
     same cookie), `embed`, `cli`, `editor`, `api` (a personal token), `mcp`. A machine account, a client attached
     to an agent, a runner, a schedule, a trigger, a webhook and a run acting for a person state no door;
   - the **action** is recorded where it is written, and records nothing when no door was stated for that very
     person: a message (`conversation_turns.claim_turn`, whatever the door and the way it is answered), a turn of
     an agent session, a work item the person started (`tickets.create_work_item`, by its initiator), its launch or
     its replay, the start of the work a finding asks for, and a code session, which is a door of its own
     (`code_session`).
   A chat channel resolves whom a message is for, never who wrote it: it is not a door until it does.
3. **Active people are counted once**, whatever the number of doors, so the doors do not add up to the total. By
   department (`User.department`, as it is when the month is computed) only groups of at least five are named; the
   smaller ones are one `other` line, and that line is withheld, and said to be, when it is itself under five. Its
   count can then be deduced from the total; the departments it is made of cannot.
4. **The peak is read from the runs**: the most runs open at one instant, from `admitted_at` to `ended_at`, and the
   first instant it was reached. An end and a start at the same instant are one slot passed on. Left out: `job`
   steps, `decision` runs, imported runs, and runs that were never admitted. An evaluation's run holds a slot like
   any other and is counted: this is a measure of capacity, not of people.
   **An upper bound, and it says by how much it may be one.** A sandbox suspended while it waits for a person's
   answer frees its slot, but when that began and ended is not recorded: the run keeps its first `admitted_at`,
   and its resumption clears `ended_at`. The wait is therefore inside the run's interval, in the peak and in the
   agent-hours. `resumed_runs` counts the runs of the month concerned; at zero, the figures are exact.
5. **A finished month is closed.** A loop in every API replica gives each organisation its month's row, and two days
   after the end of the month writes the figures in it, by a conditional update that one replica wins. They name
   nobody. From then on a purge, a deleted project, a merged account or a changed department changes nothing. Before
   that the month is `open`, then `closing`, and is computed at each reading.
6. **A month nobody recorded is `unknown`, never zero.** The first pass of the loop is the start of the recording; a
   month that ended before it has no figure at all, its peak included, although the runs could still give one: half a
   month's figures beside a blank would be read as whole. The month the recording began in is marked
   `people_partial`. An organisation created later has its first month whole.
7. **The named rows have a retention**, `TRANIBOR_USAGE_ACTIVITY_RETENTION_MONTHS` (25 finished months by default).
   A month that is not closed keeps its rows whatever their age.
8. **Counts only, to administrators only.** `GET /orgs/{org}/usage` answers the organisation's administrators,
   `GET /platform/usage` the platform's, one report per organisation and no total: a person of two organisations is
   active in both, and peaks of different instants do not add up. Both have a CSV. No answer, log line or series
   carries a name, an address or a person's identifier. Both tables are under forced row-level security.
9. **Work and spend are not defined again here.** Work delivered, declined and cancelled by origin is
   `project_health`'s own reading; the spend is the ledger's model lines, tool calls and imported lines left out.

## Alternatives rejected

- **Recomputing from what exists** (discussions, audit log, sign-ins). The discussions are purged, the audit log has a
  retention of its own and records what was changed rather than who wrote to an assistant, and signing in is not
  working.
- **A row per action.** Nothing asks for it, it grows with use and it is a trace of what a person did when.
- **A middleware counting requests.** A write per request, and a reader would be active.
- **Counting in a background job from the messages.** The job would have to run before every purge and deletion, and
  a message does not say which door it came through.
- **Recording the suspensions first, for an exact peak.** Worth doing, in the orchestrator, in its own change:
  `resumed_runs` says whether it matters.

## Consequences

- The figures begin at the deployment of this version; nothing is backfilled.
- One upsert is added to each message and each work item started; no request that only reads writes anything,
  but one of a person of an app: opening it writes their row of the month once, at the door `app`, with no action
  (S112-47). They are counted in `app_people`, apart from the active people.
- If an older image serves for a while over the migrated schema, what people did in that time is not recorded, and
  nothing says so.
- Merging two accounts (ADR 0325) merges their rows; deleting a person deletes theirs, and the closed months keep
  their counts. A person deleted during a month still open is no longer in its count.
- Downgrading the migration drops the history.
