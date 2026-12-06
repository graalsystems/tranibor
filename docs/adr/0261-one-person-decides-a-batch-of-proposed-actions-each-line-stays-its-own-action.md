# 0261 — One person decides a batch of proposed actions; each line stays its own action

- **Status**: proposed, 2026-12-02 (plan [PLAN-2026-12-02-desk-work](../plan/PLAN-2026-12-02-desk-work.md),
  decision D1, story S92-01)
- **Concerns**: `apps/api/src/tranibor_api/services/actions.py` (`decide`, `_one_of_its_approvers`), a new route
  beside `decideAction` in `routers/actions.py`, `schemas/actions.py` (`ActionDto`, a batch decision body),
  `openapi.yaml` (through a `contract-change` PR), `services/my_pending.py`, the console's decision box
  (`apps/web/src/components/actions/decision.tsx`) and inbox; builds on
  [ADR 0035](0035-governed-actions-in-the-core.md) (governed actions),
  [ADR 0196](0196-an-actions-approvers-come-from-its-work-item.md) (approvers from the work item),
  [ADR 0250](0250-an-operation-s-approval-may-depend-on-its-arguments.md) (`approval_when`) and
  [ADR 0251](0251-an-agent-learns-what-became-of-what-it-proposed-and-an-approver-may-answer-it.md) (an approver
  answers the agent, approves with changes); composes with the `ask` rules of ADR 0257 (stream S91, not yet
  written)

## Context

A support person's month holds batches: sixty reminders an agent drafted, forty documents to issue, a period's
expense lines to accept. Each is a governed action (ADR 0035) that a person must approve, and each is decided
alone (checked on `main` at `b0817bc`):

- **One request per action.** `POST /projects/{id}/actions/{action}/decision` (`decideAction`) calls `decide`
  (`services/actions.py:400`): a person's session only, the action read locked, the rank, the group and the
  exclusions of its rule (`_one_of_its_approvers`), the separation of duties, one decision per person, then a
  compare-and-set to `approved` or `rejected` and an `action.decide` audit entry. The body is `approve` or
  `reject` with a reason (`ActionDecisionBody`, `schemas/actions.py:53`).
- **The fresh authentication is a window, not a gesture.** An approval asks for a sign-in younger than the rule's
  `step_up_minutes` (10 by default, `services/actions.py:430`, `freshness.py`). Sixty decisions inside ten minutes
  need one sign-in already, but sixty requests, sixty boxes and sixty clicks; a slow reader is asked again
  halfway.
- **Nothing groups actions that belong together.** `/me/pending` (`services/my_pending.py:80`) lists every action
  the person may decide, newest first, each with its link. The proposals of one run, or of the children of one
  fan-out (ADR 0057), are not shown side by side, so the person cannot compare the lines, which is how a wrong
  one is seen.

Approving sixty lines one by one is what makes people click without reading, the failure ADR 0250 was written to
avoid.

## Decision

1. **A batch is a view over actions, never an action of its own.** An action belongs to one batch, a key stored
   when it is proposed (`actions.batch`):
   - an action of a fan-out child's work item (`documents.parent`, ADR 0057) takes its **parent's** key, so the
     children of one period make one batch (ADR 0264);
   - any other action of a work item takes that work item's key;
   - an action with no work item (a conversation's, an API caller's) is a batch of one.
   A batch of one is an action: nothing changes for it. The key is shown, never chosen by the agent: a model
   cannot put a line into another batch.

2. **One request decides several lines.** `POST /projects/{id}/action-batches/{batch}/decision` carries
   `lines: [{action, decision: approve | reject, reason?, seen}]` (at most 200, the size of `/me/pending`), an
   optional `reason` shared by the rejected lines, and later `arguments` per line (point 5). `seen` is the digest
   of the action as the console showed it (its operation, arguments, approval reason, status); a line whose
   action changed since is refused **alone** (`409 changed_since_shown`). Nothing is approved that the person did
   not see.

3. **One fresh authentication for the request, every check per line.** The request asks for a person's session
   (as `decide` does) and a sign-in younger than the **strictest** `step_up_minutes` of its lines, once. Then
   each line runs the very checks of `decide`, in its own savepoint: rank, group, `excluded` (ADR 0196),
   separation of duties, already decided, still `pending_approval`. A line that fails is refused alone, with
   its reason; the others are decided. The answer lists each line's outcome (`approved`, `rejected`,
   `still_pending` when its rule asks for more approvers than this one, or the refusal). A line needing two
   approvers (`min: 2`) gets this person's approval and stays pending for the second.

4. **Each line stays its own action.** Its own decision entry (with `batch_decision`, the id of the request, and
   the same `auth_age_seconds`), its own `action.decide` audit entry and `ACTION_DECIDED` event, its own
   `ActionWorkflow` started after the commit, its own result and compensation. One more audit entry,
   `action.batch_decide`, records the request: who, the batch, how many lines of each outcome, the age of the
   authentication. A rejected line's reason reaches the agent as ADR 0251 §2-4 says.

5. **Changing a line's arguments follows ADR 0251 §5, unchanged.** Once S90-17 is built, a line may carry
   changed `arguments`: they are checked as a new call (the operation's schema, ADR 0128's constraints, ADR
   0250's conditions), the person who changed them becomes the changed call's author, and **another approver
   must confirm** it; under `min: 1` such a line is refused alone ("reject with a message; the agent proposes
   again"). A batch does not give one person a way around the separation of duties.

6. **The console shows a batch as a table.** One row per action: the operation, the few arguments its
   `input_schema` marks as the ones to read (else the first ones), the approval's reason (ADR 0250 §5: which
   condition matched), the status; approve by default, exclude per row, one reason for the excluded rows or one
   per row; rows the person may not decide are shown read-only with why. The single action's page stays as it
   is.

7. **No "approve all unseen".** The console never sends a line it did not render; the API refuses a line without
   `seen`. A batch is not a standing approval (ADR 0251 §6).

## Consequences

- A month's sixty lines cost one sign-in and one gesture, and the person reads them side by side.
- Every guarantee of an action is kept per line: an auditor reads sixty actions, each with its decision, as
  before, plus one entry that says they were decided together.
- `actions.batch` is a new column, filled at proposal; existing actions are batches of one.
- With `approval_when` (S90-16) and the `ask` rules of S91 (ADR 0257), more calls become actions: the batch is
  what keeps that bearable.

## Alternatives rejected

- **A batch as one action with sixty effects.** One approval would cover sixty writes, one failure would
  compensate the other fifty-nine, and the agent could not learn which line was refused.
- **Approve all from `/me/pending` with one button.** Lines of different work items, never seen together, under
  one click: the opposite of reading.
- **All or nothing.** One line decided meanwhile by another approver would refuse the fifty-nine others; the
  answer per line is clearer.
- **A longer `step_up_minutes` for batches.** The window would open for every decision, not only for the batch.
