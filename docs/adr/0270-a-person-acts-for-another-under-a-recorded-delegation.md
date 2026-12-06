# 0270 — A person acts for another under a recorded delegation; the tools and the audit know both

- **Status**: proposed, 2026-12-05, by the plan [PLAN-2026-12-05-desk-work](../plan/PLAN-2026-12-05-desk-work.md)
  (decision D3, story S92-03); to be read by the product owner before any code
- **Concerns**: a new `delegations` table and its routes under `/orgs/{org}/delegations`, the run and work item
  (`acting_for`), the broker (`services/broker.py`) and the token exchange of ADR 0107 story 3, the plugin
  server's call context (`plugin-server.schema.json`, through a `contract-change` PR), the audit record's `as`, the
  console (a person's delegations and what was done in their name); **extends** [ADR 0107](0107-an-agent-acts-under-an-identity.md)
  (point 3 gains one case) and builds on [ADR 0077](0077-delegated-identity-between-steps.md),
  [ADR 0035](0035-governed-actions-in-the-core.md), [ADR 0034](0034-connectors-by-capability.md) and
  [ADR 0268](0268-a-person-decides-a-batch-of-proposed-actions-in-one-gesture.md)
- **Prerequisites**: stories S50-01 to S50-03 (connector identity modes, the on-behalf-of exchange, child agents).
  On 2026-12-05 all three are not started and no open pull request holds them; the plan takes them over as S92-09.

## Context

ADR 0107 lets an agent act on behalf of **the person who started the work**. An executive's assistant works the
other way round: they sign in, and they act in the executive's mailbox and calendar, because the executive asked
them to. Today that is done by sharing a password or by a mailbox permission nobody lists; the platform would see
only the assistant, and the audit would not say whose authority was used. The case matters beyond assistants: a
colleague covering absence, a deputy during leave.

ADR 0107 §3 allows on-behalf-of only when the initiator is a person authenticated by the identity provider, and
refuses acting as a person named in a webhook, because anyone who can forge the delivery would act as that person
without consent. A delegation is that consent, given by the delegator, recorded and bounded.

## Decision

1. **A delegation is an object the delegator creates.** Fields: `delegator`, `delegate` (both members of the
   organisation), `scope` (a list of `{connector, operations[]}`, each operation named; no wildcard, no "all"),
   `starts_at`, `expires_at` (required; at most 365 days, default 90), `status` (`active`, `revoked`, `expired`),
   a free note. It is created by the delegator on a **fresh authentication**; neither the delegate nor an
   administrator creates one for them. It is not editable except to shorten it; widening is a new delegation.
2. **Revocation is immediate and open to three people**: the delegator, the delegate (who renounces) and an
   organisation administrator. The next call after revocation is refused.
3. **Acting for another is explicit and never inferred.** A run, a conversation or a work item names
   `acting_for: <delegator>`, set by the delegate's signed-in session (ADR 0107 §3's rule that a person
   authenticated by the identity provider started the work holds). It is refused when the work was started by a
   tracker event, a schedule, a sync or a webhook. ADR 0107 §3 gains this case: *on behalf of a person is also
   allowed when the initiator is an active delegate of that person, for the delegation's scope*.
4. **The two identities reach the tool.** The exchange of ADR 0107 story 3 makes `sub` the delegator, `act` the
   delegate and, nested, the run (`act: {sub: delegate, act: {sub: run:<id>}}`); audience and scopes are the
   one operation's. A plugin server receives both identities in its call context (`delegator`, `delegate`,
   `run`, `delegation`) and decides nothing from the delegate alone. A server that does not read the delegate
   still sees the delegator's token and the audit still names both.
5. **A delegation widens whose authority is used, never what needs a person.**
   - What a call may do is the intersection of the delegator's rights at the target, the delegation's scope, the
     operation's policy and the project's groups (ADR 0107 §2). A delegation cannot grant what the delegator lacks.
   - An operation under `approval` or `human_approval` stays so; a delegation never lowers a policy.
   - An action proposed under a delegation cannot be approved by its delegate (they are its author); the
     delegator may approve it, which is the assistant-proposes-executive-approves flow, unless the operation's
     rule excludes them (ADR 0196).
6. **No chain.** A delegate cannot delegate, a delegate's delegate is refused, and an agent never creates or
   widens a delegation. A child agent (ADR 0107 §5) acts under the parent's identity attenuated, as there.
7. **Refusals are specific and audited.** `delegation_expired`, `delegation_revoked`, `delegation_out_of_scope`,
   `delegator_not_consenting` (the provider's own consent, ADR 0107 story 3, is missing). Each is a `403` the
   model reads as such and an audit record with the delegation.
8. **Every call says who it was for.** The audit's `as` becomes
   `person:<delegator> by person:<delegate> via run:<id> under delegation:<id>`. The delegator's page lists what
   was done in their name, with the same records; the delegation's page lists its calls.

## What this does not cover

- **Notifying the delegator** when their delegation is used: the list is there; a notice is not decided.
- **A delegation to an agent without a person.** An agent's own identity and assignment stay ADR 0107's.
- **Delegation at a provider that has its own** (a mailbox permission): the platform records its own; it does
  not read the provider's.
- **Limits by amount or by hours**: scope is operations; conditions on arguments are ADR 0250's `approval_when`.

## Consequences

- An assistant works in an executive's mailbox under a record the executive made, bounded in scope and time,
  and the executive can read and cut it. The audit answers "whose authority, and who used it".
- ADR 0107 is extended, not contradicted: a delegation is one more case of its point 3 and every other point
  (identity is not authorisation, no credential in the runtime, the call says who it was for) holds.
- The work is gated by S50-01 to S50-03; without the exchange there is nothing to carry the two identities.
- Tests required: an expired, revoked or out-of-scope delegation is refused; a delegate cannot widen it or
  create a chain; a webhook-started work cannot name `acting_for`; the audit names both; an approval-policy
  operation still waits for a person under a delegation.

## Alternatives rejected

- **A shared account or password.** No record, no scope, no end date; the audit names one person for two.
- **An administrator who creates delegations.** The authority being lent is the delegator's; their consent is
  the point.
- **Letting an agent act as the delegator without the delegate being named.** The audit would lose the person
  who asked.
- **A role "assistant of X" in the identity provider only.** The platform could not scope operations or end it,
  nor show the delegator what was done.
