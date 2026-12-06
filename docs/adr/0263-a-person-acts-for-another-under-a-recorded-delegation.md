# 0263 — A person acts for another under a recorded delegation; the tool and the audit know both

- **Status**: proposed, 2026-12-02 (plan [PLAN-2026-12-02-desk-work](../plan/PLAN-2026-12-02-desk-work.md),
  decision D3, story S92-03)
- **Concerns**: a new table `person_delegations` and its routes, `services/identity_exchange.py` (`Acting`),
  `services/broker.py` (`call`, `_client_for`), `services/plugin_servers.py` (the headers of a plugin server's
  call), `routers/internal.py` (a run's calls), the work item's `initiated_by`, the audit's `as` (ADR 0107 §8),
  `openapi.yaml` (through a `contract-change` PR); extends
  [ADR 0107](0107-an-agent-acts-under-an-identity.md); builds on
  [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md) (a call in a person's identity) and
  [ADR 0137](0137-a-standing-read-only-delegation.md) (a standing read-only delegation), which it does not change

## Context

An assistant prepares mail drafts and diary entries for an executive, and files the executive's documents. The
platform knows one person per call (checked on `main` at `b0817bc`):

- **Identity modes exist for conversations.** A need is called as `service`, `user_exchange` (an RFC 8693
  exchange per call) or `user_consent` (the person's connected account) (ADR 0135,
  `services/connector_identity.py`); `Acting` (`services/identity_exchange.py:194`) names one person and the
  audit says `as: person:<subject>`. A plugin server receives one token: the exchanged bearer, or the person's
  token in `X-Tranibor-User-Token` (`services/plugin_servers.py`).
- **A workflow's run calls under the connector's identity**, except a task's read under a standing delegation
  (`acting_for_read`, `services/task_reads.py:81`). ADR 0107's stories 2 and 3 for runs (S50-01, S50-02) are not
  started; its story 4 (S50-03, `request_agent`) is about child agents, not people.
- **A delegation exists, narrower.** ADR 0137's `delegations` (`db/models/tasks.py:40`,
  `services/assistant_delegations.py`) let a person's own task read as that person while they are away: read
  only, the exact list of needs, 90 days, suspended when a condition fails. Nobody can act for someone else.

What happens instead is outside the platform: the assistant uses the executive's mailbox through a permission the
mail system grants, and the platform's audit names only the assistant, or only a service account.

## Decision

1. **A delegation is an object.** `person_delegations`: the organisation, the **delegator**, the **delegate**,
   the connectors and, per connector, the operations (names or `read`/`write`), an optional project, `starts_at`,
   `expires_at` (at most 365 days, 90 by default, an organisation may lower the maximum), a status (`active`,
   `suspended` with its reason, `revoked`), who created and who revoked it. It is distinct from ADR 0137's
   `delegations`, which stays a person's agreement with their own task.

2. **The delegator creates it, under a fresh authentication.** `POST /orgs/{org}/person-delegations` by the
   delegator (a person's session, `step_up_minutes` 10); the delegate sees it and may decline it; the delegator
   or an organisation administrator may revoke or suspend it at once; an administrator never creates one for
   someone else. A reminder before it ends. It is checked at **every call**, from the rows and the clock, as
   ADR 0137's `check` is: revoked, expired, either person left the organisation or lost the connector's audience,
   or the connector's operations changed beyond what was granted — the call is refused with the reason
   (`delegation_refused`) and nothing is cached.

3. **The delegate acts under their own identity; the tool receives both.** A conversation or a work item may be
   started by the delegate **for** the delegator (`on_behalf_of` beside `initiated_by`, with the delegation's
   id). Each call on a delegated connector goes out under the **delegate's** identity (their `user_exchange` or
   `user_consent`, never the connector's service identity and never the delegator's token), and carries the
   delegator: to a plugin server in a header (`X-Tranibor-On-Behalf-Of`: the delegator's subject and e-mail, and
   the delegation's id); in an exchanged token's `act` claim where the identity provider allows it. The target
   system decides with its own rules whether the delegate may touch the delegator's resources (a mailbox
   delegation, a shared calendar): the platform never widens them. A connector declares that it understands the
   header (`identity_modes` gains `on_behalf_of`); a delegation naming one that does not is refused when
   written.

4. **Writes stay governed actions.** A write under a delegation is proposed as any write is (ADR 0035, ADR 0250):
   the delegate is the proposer, so they may not approve it; the delegator may (it concerns their resources), as
   may the operation's approvers. A delegation may ask that its writes be approved **by the delegator**
   (`writes: delegator_approves`), never that they skip approval.

5. **The audit names both.** `as: person:<delegate> for person:<delegator> under delegation:<id>` on the
   `TOOL_CALLED` event, the reads journal and the action's `proposed_by`; the delegator sees, in their account,
   every call made under their delegations; the delegate sees what they did for whom.

6. **Prerequisite.** Calls of a workflow's run under a person's identity (S50-01: modes chosen per connector for a
   run; S50-02: the exchange in a run) are needed for a work item started for the delegator; S92-03 takes them
   up if nobody holds them. A conversation needs nothing more than ADR 0135.

## Consequences

- An executive's assistant drafts in the executive's mailbox through the platform, the mail system keeps its own
  delegation rules, and both the platform's audit and the target's see two people.
- No new standing credential: the platform holds no token of the delegator for this, unlike ADR 0137.
- A connector must be told what `on_behalf_of` means for it: a plugin implements it per target (the shared
  mailbox, the shared calendar); a connector that cannot express it is not offered.

## Alternatives rejected

- **The delegator's own token, sealed, used by the delegate.** A standing write credential of an executive in
  the platform, usable by someone else: ADR 0137 refused a standing token for writes for less.
- **Impersonation at the identity provider.** The downstream audit would see only the delegator; where a
  provider offers it at all, it is a power its administrator grants to a client, not a person's consent.
- **A service account with access to every mailbox.** The source would no longer decide who reads what (ADR
  0135, rejected alternative 1).
- **Extending ADR 0137's delegations.** Those bind a task and are read only by design; one person acting for
  another is a different agreement with different parties.
