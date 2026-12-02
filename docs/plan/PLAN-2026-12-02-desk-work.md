# Plan — 2026-12-02: a desk workstation, batches decided in one gesture, approvals where people work, acting for another person, the work of a period (stream S92)

On 2026-12-02 an operator described the day of a support person who serves an administration team (documents
to issue, reminders to send, expense lines to check, an executive's diary) and asked what the platform lacks
for agents to prepare that work and for the person to decide it. Said in the core's neutral words, the need is:

1. **Decide a batch, line by line, in one gesture.** A month's reminders (sixty of them), forty documents to
   issue, a period's expense lines: agents propose them, the person reads them as one table, approves most,
   excludes a few with a reason, corrects one, and signs once.
2. **Receive the approvals where the person works.** The person lives in their mailbox and their chat, not in
   the console. A pending decision reaches them as an e-mail digest and as a chat card (Microsoft Teams first),
   each with a direct link to the decision; the decision itself stays in the console, under a fresh
   authentication. A reply to a mail never decides anything.
3. **Act for another person under a recorded delegation.** An assistant prepares drafts and diary entries for
   an executive: the tools know both people, the audit names both, and the delegation is an object someone
   created, with an end.
4. **The work of a period.** One request per period (a month, a week), one child request per line of that
   period (a customer, a supplier, a person), the children's proposals gathered into one batch.
5. **Business-day calendars.** "Three business days before the end of the month", "the first business day",
   with public holidays per country.

Checked against `main` at `b0817bc`. This page changes no code. ADRs **0261** to **0265** are reserved for this
stream: 0261 (a batch), 0262 (an approval reaches the person where they work), 0263 (acting for another person)
and 0264 (the work of a period) are written with stories S92-01 to S92-04, 0265 (a business-day calendar) with
S92-05. On this day the open pull requests hold ADRs up to 0260 (stream S91, #2567) and no S92 story; a number
taken meanwhile is shifted and this page corrected. When this page and the code disagree, the code wins and
the page is a bug.

Status words: **exists** (in the code), **partial**, **missing**.

Neighbouring work this plan builds on and does not redo: stream S90
([PLAN-2026-11-29-agent-definition-and-approvals](PLAN-2026-11-29-agent-definition-and-approvals.md)) —
`approval_when`, approvals that depend on a call's arguments (ADR 0250, S90-16), and an approver who answers
the agent or changes its arguments (ADR 0251, S90-17); stream S91 (#2567) — permission rules `allow`, `ask`,
`deny` (ADR 0257, D4 of that plan); stream S63 — the Ask console in French, files handed to a discussion, the
"needs your OK" strip (open pull requests of another session); stream S50 — an agent's identity modes in a
workflow's run (S50-01, S50-02, not started).

---

## 0. What the audit found

Paths are under `apps/api/src/tranibor_api/` unless they start elsewhere.

### 1. Deciding a batch — **missing**

| What | Where | Today |
|:--|:--|:--|
| One decision | `routers/actions.py:108` (`decideAction`), `services/actions.py:400` (`decide`) | **Exists**, one action per request: the row read locked, a compare-and-set to `approved`, rank, group, `excluded`, separation of duties, a person's session only |
| A fresh authentication | `services/actions.py:430`, `freshness.py` | **Exists** as a window: `step_up_minutes` (10 by default) on the action's rule; a session older than that is `401 step_up_required`. Sixty decisions inside one window already need one sign-in, but sixty requests |
| What the person may decide | `services/my_pending.py:80` (`_governed_actions`) | **Exists**: the pending actions a person may approve, filtered by the check `decide` applies, each with its console link |
| A table of proposed actions | `apps/web/src/components/actions/decision.tsx`, `apps/web/src/components/inbox-view.tsx` | **Missing**: one decision box per action; no grouping of actions that belong together |
| Approve with changed arguments | `schemas/actions.py:53` (`ActionDecisionBody`: `approve` or `reject`) | **Missing**: ADR 0251 §5 decides it (a second approver confirms the changed call), S90-17 not started |

### 2. Approvals where the person works — **partial**

| What | Where | Today |
|:--|:--|:--|
| What waits for a person, one list | `GET /me/pending`, `services/my_pending.py` | **Exists**: human steps, governed actions, conversation actions and launches, each with `url` to the console (`/p/<project>/actions/<id>`) |
| A message when an action becomes pending | `services/actions.py:146` (`ACTION_PROPOSED`) | **Missing**: the event is persisted, nobody is told |
| A reminder | `apps/orchestrator/src/tranibor_orchestrator/workflows/interpreter_parts/humans.py:167` | **Partial**: a human request's 24 h reminder to the project's `notify` (a Slack channel or e-mail addresses), not to the person who decides |
| E-mail and Teams senders | `packages/adapters/src/tranibor_adapters/notify/email.py`, `notify/teams.py`, `services/task_delivery.py` | **Exist**: SMTP and an Adaptive Card to a channel's incoming webhook, used for a task's outputs (ADR 0137). A channel webhook cannot address one person |
| The phone | ADR 0193 §4, S81-03 | **Missing**: Web Push of what waits is decided (the server side's ADR 0194 is in an open pull request), not built |
| A chat bot of a plugin | the tracker profile (`packages/contracts/schemas/plugin-tracker-profile.schema.json`), ADR 0198 | **Partial**: a plugin's server may run a bot whose verified deliveries become work items; the core has no seam to ask it to tell a person something |

### 3. Acting for another person — **partial**

| What | Where | Today |
|:--|:--|:--|
| Identity modes | ADR 0107, ADR 0135, `services/connector_identity.py`, `services/identity_exchange.py:194` (`Acting`) | **Exists** for conversations: `service`, `user_exchange`, `user_consent`; the audit's `as` names one person |
| A run of a workflow under a person's identity | `routers/internal.py` (`_read_by_the_broker`), `services/task_reads.py:81` | **Partial**: only a task's reads under a standing delegation (ADR 0137); every other run calls under the connector's identity. S50-01 and S50-02 are not started |
| A delegation | `db/models/tasks.py:40` (`Delegation`), `services/assistant_delegations.py` | **Exists, narrower**: a person lets one of their own tasks read as them, read only, 90 days; never one person acting for another |
| The plugin server knowing who | `services/plugin_servers.py` (`X-Tranibor-User-Token`) | **Partial**: one person's token per call; no second identity |

### 4. The work of a period — **exists, by pattern**

| What | Where | Today |
|:--|:--|:--|
| One request per period | `ScheduleConfig` (`packages/contracts/src/tranibor_contracts/project.py`), `apps/orchestrator/src/tranibor_orchestrator/activities/schedules.py:49` | **Exists**: a cron opens one work item per window, keyed by the window's start, so a second firing opens nothing |
| The period's lines, computed | `JobActor` (`packages/contracts/src/tranibor_contracts/workflow.py:211`), ADR 0056 | **Exists**: a deterministic step calls the connector operations it names and writes the list as an output |
| One child per line | `SpawnSpec` (`workflow.py:469`), `apps/orchestrator/src/tranibor_orchestrator/activities/children.py`, ADR 0057, ADR 0199 | **Exists**: `spawn: for_each: outputs.<name>`, children keyed `<parent>.<rank>`, the join writes `documents.children` |
| More than 100 lines | `SpawnSpec.max_children` (`le=100`) | **Missing**: a longer list is refused |
| The children's proposals as one decision | — | **Missing**: see 1 |

### 5. Business days — **missing**

`cron_due` (`activities/schedules.py:62`) is a five-field UTC cron where a day matches when both its day of
month and its day of week do: "the first business day of the month" and "three business days before its end"
cannot be written, and no holiday is known anywhere in the core.

---

## 1. Decisions

| # | Decision | Where |
|:--|:--|:--|
| D1 | A person decides a **batch**: one request carries one line per proposed action (approve, exclude with a reason, change the arguments once ADR 0251 §5 is built), under **one** fresh authentication. Every line stays its own action: its own checks, its own result, its own audit entry. Nothing is approved that the person did not see: each line carries the digest of what was shown | ADR 0261 |
| D2 | A pending decision **reaches the person** by an e-mail digest and by a chat card through a seam a plugin's bot implements; each names the decision and links to it; the decision is made in the console under a fresh authentication; a reply to a message never decides | ADR 0262 |
| D3 | A person may act **for another person** under a recorded delegation (delegator, delegate, connectors and operations, end date), created by the delegator; the call goes out under the delegate's own identity and the tool receives both; the audit names both. Extends ADR 0107 | ADR 0263 |
| D4 | The work of a period is a schedule, a deterministic step that lists the period's lines, a fan-out and a batch: the core already does the first three; the ADR is an example plus what is missing (more than 100 children, the batch) | ADR 0264 |
| D5 | A schedule may be written in **business days** of a named calendar with public holidays | ADR 0265 |
| D6 | No business vocabulary in the core: the trades stay in plugins (ADR 0181); the examples use a fictitious company | all |

---

## 2. Waves

Stories of one wave run in parallel; a story starts once everything it depends on is merged (in the backlog, a
dependency in the same wave has a lower priority). Each story follows the Definition of done: `make ci` green,
its row in [status/S92.md](status/S92.md) says what it proves and what it does not, and nothing is ✅ without a
test that fails in its absence. A story held by an open pull request of another stream (S63, S90, S91) is not
touched.

| Wave | Stories |
|:--|:--|
| 0 | S92-00 |
| 1 | S92-01, S92-03, S92-06 |
| 2 | S92-02, S92-04 |
| 3 | S92-05, S92-07 |
| 4 | S92-08 |

---

## 3. Stories

### S92-00 · docs(plan): desk work, stream S92 and its backlog stories

- **What**: this page, the S92 stories in `docs/plan/08-backlog.yaml`, `docs/plan/status/S92.md`, the index row
  in `docs/plan/STATUS.md`, and `tests/docs/test_plan_s92_in_backlog.py`; ADRs 0261 to 0265 reserved.
- **Accept**: every `### S92-NN ·` heading is a backlog story, the backlog holds no S92 story this page lacks,
  every dependency inside the stream comes before its story (wave, then priority), every dependency outside it
  is a backlog story; the test is red when one of these breaks.

### S92-01 · feat(contracts,api,web): one person decides a batch of proposed actions (ADR 0261)

- **What**: D1. ADR 0261; then, through a `contract-change` PR, the batch a pending action belongs to
  (`batch` on `ActionDto`), `POST /projects/{id}/action-batches/{batch}/decision` with one line per action and
  the digest each line showed, `openapi.yaml`; the service decides each line with the checks `decide` applies,
  under one freshness check and one batch audit entry; the console's table (columns from the operation's
  arguments, approve or exclude per line, one reason for the excluded lines or one per line).
- **Accept**: ADR 0261 indexed `proposed`; API tests: sixty lines decided under one authentication, a line
  changed since it was shown refused alone, a line the person may not decide refused alone, a line needing a
  second approver left pending, each red without the change; `make web-ci` green with a component test of the
  table.

### S92-02 · feat(api,adapters): a pending decision reaches the person where they work (ADR 0262)

- **What**: D2. ADR 0262; the person's notification preferences; the e-mail digest built from what
  `pending_for` returns, a batch of S92-01 one entry; the `notifier` profile a plugin's server may implement
  to post a card to one person; the link to the decision; nothing decided from a message.
- **Accept**: ADR 0262 indexed `proposed`; tests with the fake notifier and a fake plugin server: a new pending
  action is in the next digest of each person who may decide it and of nobody else, a decided one leaves it,
  the card carries the link and no decision button; red without the change.

### S92-03 · feat(contracts,api): acting for another person under a recorded delegation (ADR 0263)

- **What**: D3. ADR 0263; the delegation (delegator, delegate, connectors and operations, end date), created
  and revoked by the delegator under a fresh authentication; a conversation or a work item started "for" the
  delegator; the delegator's identity sent to the tool beside the delegate's; `as` naming both in the audit.
  Prerequisite: S50-01 and S50-02 (identity modes in a workflow's run), taken up here if nobody holds them.
- **Accept**: ADR 0263 indexed `proposed`; tests: a call outside the delegation's connectors, operations or
  dates is refused; a revoked delegation stops the next call; the audit names both people; red without the
  change.

### S92-04 · docs(adr,templates): the work of a period (ADR 0264)

- **What**: D4. ADR 0264, which records that the core already holds the schedule, the deterministic step and
  the fan-out, and writes the example; the two gaps it names (a fan-out of more than 100 children, the
  children's proposals as one batch through ADR 0261).
- **Accept**: ADR 0264 indexed `proposed`; an example workflow that validates (`tranibor_core.dsl`) and runs on
  fakes; red when the spawn or the batch is removed.

### S92-05 · feat(contracts,orchestrator): a schedule in business days (ADR 0265)

- **What**: D5. ADR 0265; a calendar (weekends, public holidays per country, an organisation's own closed
  days) a schedule may name; "first business day", "n business days before the end of the month". Low
  priority.
- **Accept**: ADR 0265 indexed `proposed`; table-driven tests over a year of two countries; red without the
  change.

### S92-06 · feat(api): reinforce S90 — approval per call and approval with changes

- **What**: S90-16 (`approval_when` decided per call, ADR 0250) and S90-17 (an approver rejects with a message
  or approves with changed arguments, ADR 0251 §5), **only if no open pull request holds them**, coordinated with
  the `ask` rules of S91 (ADR 0257).
- **Accept**: the acceptance criteria of S90-16 and S90-17; their rows in `status/S90.md` move with this PR.

### S92-07 · docs: a non-developer's path holds once the S63 pull requests merge

- **What**: walk the path of a person who is not a developer once the open S63 pull requests are merged (the
  console in French, files handed to a discussion, the "needs your OK" strip); open a `finding` issue for each
  gap instead of fixing it.
- **Accept**: the findings are linked from this story's row; no code.

### S92-08 · chore(release): cut the release that carries S92-01 to S92-03

- **What**: the release of the core with S92-01, S92-02 and S92-03, its upgrade notes, and the operator told.
- **Accept**: the release's tag and notes name the three stories.

---

## 4. What this plan does not do

- **Decide from a message.** A reply to an e-mail, a button on a chat card that approves: refused (ADR 0262).
- **A standing write credential of the delegator.** The delegate acts under their own identity (ADR 0263).
- **Payments.** No core seam is added for them; an operation that pays stays `forbidden` or under a person's
  approval at the organisation's choice.
- **The trades.** The tools of a time-and-billing system, an accounting system or a personnel system are
  plugins' profiles (ADR 0224), outside the core.
