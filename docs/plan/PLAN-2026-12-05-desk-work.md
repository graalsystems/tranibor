# Plan — 2026-12-05: a desk where a small back-office team works with agents (stream S92)

A back-office team (finance, administration, assistants) wants to hand its repetitive desk work to governed
agents and keep the decisions. The work is not engineering: it is a person at a desk who answers requests,
prepares a period's documents line by line, reads and writes in other people's mailboxes and calendars, and
signs off what goes out. This page states, in neutral words, what the core must offer for that person to adopt
the tool. It changes no code. When this page and the code disagree, the code wins and the page is a bug.

Words used throughout: **desk** (the team's shared place of work), **period** (a month or a week),
**batch** (a set of proposed actions decided together), **delegate** (a person who acts for another).
No trade-specific word enters the core; trade content lives in plugins and in an operator's own repository
(ADR 0181, ADR 0195).

Status words: **exists** (in the code or in an accepted ADR), **partial**, **missing**.

Neighbouring work this plan builds on and does not redo: stream S90
([PLAN-2026-11-29-agent-definition-and-approvals](PLAN-2026-11-29-agent-definition-and-approvals.md)) — per-call
approval (ADR 0250) and approving by editing (ADR 0251); stream S91
([PLAN-2026-12-02-agents-at-work](PLAN-2026-12-02-agents-at-work.md)) — permission rules with `ask` (ADR 0257);
stream S50 — an agent acts under an identity (ADR 0107).

---

## 0. What the desk needs, checked against `main`

| Need | Today | Status |
|:--|:--|:--|
| A write waits for a person; approvers come from the work item; re-authentication for sensitive ones | ADR 0034, 0035, 0196 | **exists** |
| A person decides **many proposed actions at once**: approve, exclude or edit each line, one re-authentication for the set | an approval is one action | **missing** |
| A pending decision **reaches the person** where they work (a digest by e-mail, a card in the team's chat), with a link to the decision | the console's "waiting for your OK" banner and the inbox only | **missing** |
| An assistant **acts for another person** under a recorded delegation, both identities known to the tools and the audit | ADR 0107 describes on-behalf-of; stories S50-01..S50-03 are not started and no open pull request holds them | **missing** |
| A **period's work**: one request per period with a child request per line (client, supplier, person) | fan-out steps and child requests exist (ADR 0199, ADR 0107 story 4); to be checked against this use | **partial** |
| **Working-day schedules** with public holidays ("3 working days before month end", "the first working day") | schedules are calendar-based | **missing** |
| Approve by editing, the result given back to the agent; approval depending on a call's arguments | ADR 0251 proposed, ADR 0250 accepted; S90-16 not coded | **partial** |

---

## 1. Decisions

Taken by the product owner on 2026-12-02 in the operator's own plan; they bind the core only through the stories below.

| # | Decision | Where |
|:--|:--|:--|
| D1 | A decision is on a **batch**: each row approved, excluded or edited, one re-authentication for the batch; each row stays its own action with its own result and audit | ADR 0268 |
| D2 | A pending decision is **announced** (digest by e-mail, card in the team's chat through a seam a plugin implements); the link opens the decision, re-authentication is kept; **a decision is never taken by replying to a message** | ADR 0269 |
| D3 | A delegate acts for a delegator under a **recorded delegation** (delegator, delegate, connectors and operations, expiry); tools receive both identities; the audit names both. Extends ADR 0107 | ADR 0270 |
| D4 | A period is one request with a child request per line, by a fan-out step over a list artifact; if the core already does it, the ADR is reduced to an example | ADR 0273 |
| D5 | A schedule may be in **working days** with holiday calendars (France, Belgium first) | ADR 0272 |
| D6 | No payment, no change of bank details, no external message without an approval; every write is under a `human_approval` floor. The core keeps these as operator policy, not as code | operator's plan |

The ADR numbers 0268 to 0272 are reserved by S92-00. The numbers the operator's plan had set aside (0261-0265)
were taken by other streams before this stream opened; 0264 is held by an open pull request and 0266, 0267 are
on `main`.

---

## 2. Waves

Stories of one wave run in parallel; a story starts once everything it depends on is merged (in the backlog, a
dependency in the same wave has a lower priority). Each story follows the Definition of done: `make ci` green,
its row in [status/S92.md](status/S92.md) says what it proves and what it does not, and nothing is done without
a test that fails in its absence. An ADR is written and read by the product owner **before** its code starts.

| Wave | Stories |
|:--|:--|
| 0 | S92-00, S92-09 |
| 1 | S92-01, S92-02, S92-03, S92-06 |
| 2 | S92-04, S92-05, S92-07 |
| 3 | S92-08 |

---

## 3. Stories

### S92-00 · docs(plan): a desk where a small team works with agents, stream S92 and its backlog stories

- **What**: this page, the S92 stories in `docs/plan/08-backlog.yaml`, `docs/plan/status/S92.md`, the index row
  in `docs/plan/STATUS.md`, and `tests/docs/test_plan_s92_in_backlog.py`. Reserves the stream and ADRs 0268-0272.
- **Accept**: every `### S92-NN ·` heading is a backlog story, the backlog holds no S92 story this page lacks,
  every dependency comes before its story (wave, then priority); the test is red when one of these breaks.

### S92-01 · feat(contracts,api,web): a person decides a batch (ADR 0268)

- **What**: D1. The ADR first (`contract-change` after it is read): an approval over an array of proposed
  actions, row decisions `approve`, `exclude`, `edit`, one re-authentication, one audit event per row and one for
  the batch; the API; the console's batch screen. Articulates with ADR 0251 (editing) and ADR 0196 (approvers).
- **Accept**: a row excluded leaves its action unexecuted; one failing row does not fail the others; the audit
  has a record per row; contract, API and component tests.

### S92-02 · feat(api,plugin): an approval reaches the person where they work (ADR 0269)

- **What**: D2. The ADR first; a digest of pending decisions by e-mail; a seam for a card in the team's chat
  that a plugin implements; a deep link to the decision; re-authentication kept; no decision by reply.
- **Accept**: a test shows a reply to a notification decides nothing; the link opens the decision and asks to
  re-authenticate; the digest lists only what the recipient may decide.

### S92-03 · feat(contracts,api): act for another person under a recorded delegation (ADR 0270)

- **What**: D3. The ADR first (extends ADR 0107); then the delegation object, the two identities passed to
  tools, the audit naming both. Depends on S92-09.
- **Accept**: an expired or out-of-scope delegation is refused; the audit names the delegator and the delegate;
  a delegate cannot widen a delegation.

### S92-04 · docs(adr): the work of a period (ADR 0273)

- **What**: D4. First check what fan-out and child requests do today; write the ADR only for the gap.
- **Accept**: indexed `proposed`, or a documented example if nothing is missing.

### S92-05 · feat(orchestrator): a working-day calendar (ADR 0272)

- **What**: D5. Schedules in working days with holiday calendars (France, Belgium). Low priority.
- **Accept**: a replayed history; a test per rule ("N working days before month end", "first working day").

### S92-06 · feat(api): approval depending on arguments and approving by editing (ADR 0250, ADR 0251)

- **What**: S90-16 and the implementation of ADR 0251, **only if no open pull request holds them** (checked
  again when the story starts). Coordinate with the `ask` rules of ADR 0257.
- **Accept**: as in the S90 rows.

### S92-07 · docs: the path of a person who is not a developer

- **What**: check, once the Ask and files pull requests of S63 are merged, that the console in French, the
  upload of files and the "waiting for your OK" banner hold together. Open `finding` issues instead of fixing.
- **Accept**: a list of findings, or none. No code expected.

### S92-08 · chore(release): cut the release that carries S92-01 to S92-03

- **What**: cut the release and tell the operator.
- **Accept**: the release notes name the three stories.

### S92-09 · feat(contracts,api,orchestrator): the identity modes and on-behalf-of exchange (S50-01 to S50-03)

- **What**: take over S50-01 (connector identity modes), S50-02 (the token exchange, on behalf of a person) and
  S50-03 (child agents) if nobody holds them. On 2026-12-05 no open pull request does. Row-by-row status stays in
  `status/S50.md`; this story is the slot for the work and its order.
- **Accept**: as in the S50 rows. To be confirmed by the product owner before it starts.

---

## 4. What this plan does not do

- **No code** here: S92-00 is a page, a backlog and a test.
- **Connectors and trade agents** are plugins in other repositories; the core gets neutral seams only.
- **Payments and bank details** are never offered by the core (D6).
- **A reply to a message never decides** (D2).
