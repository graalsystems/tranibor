# 0268 — A person decides a batch of proposed actions in one gesture; each row stays its own action

- **Status**: proposed, 2026-12-05, by the plan [PLAN-2026-12-05-desk-work](../plan/PLAN-2026-12-05-desk-work.md)
  (decision D1, story S92-01); to be read by the product owner before any code
- **Concerns**: `POST /projects/{id}/actions/decisions` (new), `ActionDto` (a `batch` field), `services/actions.py`
  (`decide`), `packages/contracts` and `openapi.yaml` (through a `contract-change` PR), the console's action list
  and a batch page; amends [ADR 0035](0035-governed-actions-in-the-core.md) (one decision per action) and builds on
  [ADR 0196](0196-an-actions-approvers-come-from-its-work-item.md) (approvers),
  [ADR 0251](0251-an-agent-learns-what-became-of-what-it-proposed-and-an-approver-may-answer-it.md) (approving by
  editing, the outcome told to the agent), [ADR 0265](0265-a-list-page-is-a-table-with-search-pages-bulk-gestures-and-a-create-page.md)
  (a list's bulk gestures) and [ADR 0030](0030-an-mcp-door-for-external-clients.md) (no decision through MCP)

## Context

A person who works a desk does not meet one governed action at a time. A run that prepares a period's documents
proposes forty actions at once, one per line; the person checks the table, finds three that are wrong and wants
to approve thirty-seven. Today `POST /projects/{id}/actions/{action_id}/decision` decides one action, takes one
fresh authentication per decision (`require_fresh_authentication`, `services/actions.py`), and answers `approve`
or `reject` only (`ActionDecisionBody`). Forty rows are forty page loads, forty authentications and forty
chances to approve the wrong line out of fatigue; the alternative people reach for is a single "approve all"
that hides the three wrong lines. Neither serves the governance ADR 0035 exists for.

What must not change: each effect is its own action, with its own key, result, compensation and audit
(ADR 0035 §2); of two concurrent approvals only one runs it (§6); the approvers of a row are the row's
(ADR 0196); the proposer does not approve it (ADR 0035); and a decision needs a person's session, never a
token or an MCP client (ADR 0030 §5).

## Decision

1. **A batch is a view and a gesture, not a new kind of action.** Actions proposed by one step of one run carry
   the same `batch` (a string, `<run>:<stage>`; a workflow's action may name one, rendered as in ADR 0196, at
   most 120 characters). The console groups by it and a person may also tick any pending actions of one project
   in a list (ADR 0265). Nothing about an action's rule, approvers or execution reads the batch.
2. **One decision request carries one decision per row.** `POST /projects/{id}/actions/decisions` takes
   `rows: [{action, decision, arguments_digest, reason?, arguments?}]`, at most 100, one project, no duplicate
   action. `decision` is `approve`, `exclude` or `edit`.
   - `approve`: as today. `reason` optional.
   - `exclude`: the row is left out of this work: it settles as rejected, `reason` optional (the batch's note
     applies when absent), and the agent reads it as it reads a rejection (ADR 0251 §2-4). A plain `reject`
     with its mandatory reason stays on the single decision route.
   - `edit`: approving with changed `arguments`, under ADR 0251 §5 unchanged: the changed call is checked as a
     new call, the editor becomes its author, **another approver must approve it**, and a rule that needs one
     approval refuses the row.
   Rows the request does not name stay pending. **Nothing is approved by omission.**
3. **A row is approved on what the person saw.** `arguments_digest` is the digest of the arguments the page
   showed; a row whose digest no longer matches (an edit by another approver, a changed action) is refused
   `stale` and the person looks again.
4. **One re-authentication per request.** The freshness required is the strictest `step_up_minutes` among the
   rows (default 10 minutes, ADR 0035 §6), asked once for the request. It is checked before any row is touched;
   a stale session answers `401` with nothing applied. There is no token that carries a freshness from one
   request to the next.
5. **Rows are independent; the answer says what became of each.** Each row runs in its own transaction, locked as
   a single decision is, with the checks of a single decision: the person is one of its approvers, did not
   propose it, is not excluded, has not decided it, and it is still `pending_approval`. A row that fails does not
   fail the others. The answer is `200` with `rows: [{action, status, error?}]` (`approved`, `rejected`,
   `awaiting_second_approver`, or an error: `not_an_approver`, `stale`, `already_decided`, `refused`). A request
   that is malformed (an unknown action, a duplicate, more than 100 rows, another project's action) is `422` with
   nothing applied. An `Idempotency-Key` replays the same answer.
6. **The audit has a record per row and one for the batch.** Each row writes the `action.decided` event it writes
   today, with the batch and the request id; one `action.batch_decided` event records who, when, the counts and the
   ids. An excluded row is audited as a decision, not as an absence.
7. **A person's session only.** An API token, an MCP client or a plugin's bot proposes and never decides, here as
   on the single route (ADR 0030 §5).
8. **The screen.** A batch page shows the rows as the table of ADR 0265, one line per action with the arguments
   the operation's description names as its summary; a tick per row, `Approve ticked`, `Exclude ticked` and an
   edit gesture on a row. No row is ticked on arrival and "select all" is one explicit gesture. The page says
   how many rows are ticked and how many are left pending before it asks for the authentication.

## What this does not cover

- **How an agent groups its proposals.** Grouping is by step; a tool to name a batch is not decided.
- **A batch across projects.** The approvers, rules and workflows are a project's.
- **Totals and checks of amounts.** They come from deterministic tools, not from this page; the page shows
  what the rows carry.
- **Notifying the person** that a batch waits: [ADR 0269](0269-a-pending-decision-reaches-the-person-where-they-work-and-is-never-decided-there.md).

## Consequences

- Forty rows cost one authentication and one gesture, and the three wrong lines are excluded or edited, not lost.
- The contract grows: a route, a `batch` on `ActionDto`, a row decision shape (a `contract-change` PR, S92-01).
- A request can partly succeed; the console must show every row's outcome, and tests prove that a failing row does
  not roll back the others and that an excluded row never executes.
- Editing a row costs a second approver, as ADR 0251 decided; a team with one approver excludes the row and the
  agent proposes it again.

## Alternatives rejected

- **One decision on the whole batch** (all or nothing). It would make the batch the unit of effect and break
  ADR 0035's one-action-one-key; the three wrong lines would block the thirty-seven good ones.
- **"Approve all" without a row list.** A decision on what was not shown; row digests exist to prevent it.
- **A freshness token valid for some minutes.** A credential that outlives its request is a second thing to steal
  and to revoke; a request that carries every decision needs none.
- **Atomic rows in one transaction.** A long lock over forty actions, and a retry that replays all of them.
