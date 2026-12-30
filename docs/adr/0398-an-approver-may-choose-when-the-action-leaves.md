# 0398 — An approver may choose when the action leaves

- **Status**: accepted, 2026-12-29, by the product owner (story S100-24)
- **Concerns**: `apps/api/src/tranibor_api/services/action_schedule.py`, `services/actions.py`,
  `services/action_relay.py`, `services/ended_actions.py`, the action's page; extends
  [ADR 0035](0035-governed-actions-in-the-core.md) and [ADR 0085](0085-the-approved-row-is-the-outbox-of-a-governed-action.md)

## Context

A person prepares two weeks of publications in one sitting: they read each text, approve it, and want each one to go
out on its day. The platform sent an action the moment it was approved. A workflow's `not_before` does not help: it
holds the *proposal* until a date, so the approval itself falls on that day. For a service that answers a person only
([ADR 0385](0385-an-action-on-a-service-that-answers-a-person-only-is-made-as-its-approver.md)) no policy may approve
in their place, so somebody had to be at the console at each hour of publication.

## Decision

1. **The approval carries the date.** `ActionDecision.send_at`, optional, at most 90 days ahead. Without it nothing
   changes. The workflow does not choose it: the person who answers for the text does, when they read it.
2. **Until then the action is `approved` with its `send_at`, and nothing runs.** No workflow waits in Temporal. The
   approved row is already the outbox of an action (ADR 0085); the relay starts it once its date has come, and is
   the only way it leaves. It leaves within a minute of its date, not at the second.
3. **Until then it can be stopped.** An approver rejects it, the one who approved it included, and says why; the work
   item follows its refusal path. When its work item ends, the action ends with it (S100-17). While its work item is
   paused or its project archived, it does not leave. The rejection and the departure read the same locked row: an
   action whose rejection was accepted has not left.
4. **An account that ends before the date is asked again at the approval**, not found missing on the day: the
   approval is refused with `409 account_not_connected` and the page to connect it.
5. **Of several approvals, the latest date asked is kept**, so that nobody's is cut short.
6. **Not for a call an agent's run made.** That run waits for the answer.

## Alternatives rejected

- **A new status `scheduled`.** Every reader of an action's status, in the console, the MCP door and the extensions,
  would have to learn it, and an older one would show an unknown word. `approved` is true: what is missing is the date.
- **A timer inside `ActionWorkflow`.** Stopping it would take a signal that may cross the departure, and an upgrade
  would replay weeks of waiting workflows. A row is read when it is needed.
- **A date written by the workflow.** It would say when, and nobody would have agreed to it. The field may be
  prefilled from the work item later, without changing this decision.

## Consequences

- What is approved is exactly what leaves: the text is in the action, and a file it carries is held by its digest.
- A migration adds one nullable column. During a rolling upgrade, a replica of the former version ignores the date
  and its relay would send at once: the date is reliable once every replica runs the new version.
- The person's account must still answer on the day. If it no longer does, the action fails and the work item follows
  its failure path, as for any action.
