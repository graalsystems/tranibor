# 0385 — An action on a service that answers a person only is made as its approver

- **Status**: accepted, 2026-12-26, by the product owner (story S100-13; proposed 2026-12-25)
- **Concerns**: `apps/api/src/tranibor_api/services/action_identity.py`, `services/actions.py`, `effects.py`, the
  action's page; extends [ADR 0035](0035-governed-actions-in-the-core.md) and
  [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md), as
  [ADR 0334](0334-a-person-s-automation-is-a-recipe-that-reads-through-their-connectors-and-proposes-its-writes-as-one-batch.md)
  §4 did for a recipe's writes

## Context

Some services hold no account of an organisation: X, LinkedIn, a mailbox. Their connectors declare `user_consent` or
`user_exchange` and not `service` (ADR 0135), and their servers refuse a call without a person's token. A governed
action called every connector under the connector's own identity, which these do not have: an approved publication
reached the server with nobody's token and failed. No workflow could publish on X or LinkedIn, although the
connectors existed and a person had approved the exact text.

## Decision

1. **The call is made as the person whose approval releases the action.** For a connector that declares a person's
   mode and not `service`, each effect and each compensation carries that person's token. Any other connector is
   called as before.
2. **They know before they decide.** The action's page says that approving sends from their own account, and on
   which service (`Action.called_as_approver`).
3. **No account, no decision.** The approval that would release the action is refused, `409 account_not_connected`
   with the page where the account is connected. The action stays pending. An exchanged identity (`user_exchange`)
   has nothing to check beforehand: it is drawn at the call.
4. **A person always decides.** An operation such a connector allows without approval still asks for one inside an
   action: the policy is nobody to call as.
5. **Never another identity.** If the approver has left the organisation or their account no longer answers, the
   effect is refused and nothing is sent. Neither the initiator, nor another approver, nor the connector replaces
   them.

With several approvers, the last one is the person: theirs is the gesture that sends. An approval given before the
call's arguments were changed does not count (ADR 0251 §5).

## Alternatives rejected

- **The person who started the work item.** Someone else approves after them: a text would leave from their account
  at a moment they do not choose, by a gesture that is not theirs. A schedule or a trigger has nobody.
- **A shared account the administrator connects for the organisation.** It is the service identity ADR 0135 §3
  refuses to fall back to, and the networks' terms tie an account to a person.
- **Naming the person in the workflow.** A workflow's author would choose whose account speaks. Addressing the
  approval to a person (`approvers`, a group) gives the same result with that person's consent each time.

## Consequences

- To publish from one account, the workflow's rule must let the account's holder approve, for instance through a
  group they are alone in. Under the separation of duties, whoever proposes the action does not decide it: a
  workflow's own proposal is the platform's.
- An action that called such a connector failed before; none that worked changes.
- **Not covered**: an agent's direct read of such a connector during a run still has nobody to call as. An action
  can read first and use the result in its next effect (`effects[0]`).
