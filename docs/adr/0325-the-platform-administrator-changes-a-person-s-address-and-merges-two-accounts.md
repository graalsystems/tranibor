# 0325 — The platform administrator changes a person's address and merges two accounts

- **Status**: accepted, 2026-12-17 (finding #1679)
- **Concerns**: `services.user_admin`, `routers.platform_users`, `PATCH /platform/users/{id}`,
  `POST /platform/users/{id}/merge-into/{target}`, `GET /platform/users`; the console's Identity page
- **Complements**: [0164](0164-a-change-of-identity-provider-re-links-accounts-in-a-time-boxed-window.md) (its
  `ambiguous` accounts had no remedy but a SQL statement)

## Context

Nothing changed a `users.email` or merged two `users` rows. Two accounts of one person are born when the
address the provider asserts is not the one the instance holds: two letter cases (ADR 0164 refuses both as
`ambiguous`), an address changed at the new provider (a new empty account, the old one `pending`), an
invitation typed otherwise (its memberships sit on an account nobody signs in to). The only remedy was a
`psql` statement under the platform scope.

## Decision

Three routes, for the platform administrator, all in the platform scope (which the owner-only policies admit).

1. `PATCH /platform/users/{id}` changes the address: trimmed, lower case, audited `user.email.change`. 409
   `email_taken` while another account holds it, letter case aside; 422 `email_invalid` or `machine_account`.
2. `POST /platform/users/{id}/merge-into/{target}` merges the source into the target, atomically, audited
   `user.merge` (with the per-table counts). `?dry_run=true` runs it in a savepoint it rolls back and reports.
   422 `merge_into_self`, 422 `machine_account`, 409 `already_merged`.
3. `GET /platform/users?q=` finds accounts for the console (at most 50, retired accounts left out).

**Per table that names a user** (the decision is the code of `services.user_admin._merge`):

| What | Decision |
| --- | --- |
| `api_tokens`, `user_sessions` (and the push subscriptions of ended sessions), `passkeys`, `passkey_challenges`, `device_authorizations`, `push_subscriptions`, `push_deliveries` | ended: a credential is never moved to the account that receives the rest |
| `connected_accounts` | forgotten as a person does (sealed secret deleted, revoked at its source) |
| `lent_accounts` and the sealed subscriptions | withdrawn in each organisation, as when a member leaves (ADR 0297), reason `account_merged` |
| `delegations` | revoked (sealed offline token deleted, provider told); the rows stay `revoked` |
| `memberships` | per organisation or project, the highest role of the two; `manual` wins over `idp`; the source's rows go |
| `org_group_members`, `agent_watches`, `agent_stars`, `task_subscriptions`, `personal_notices`, `notice_channels`, `linked_accounts`, `user_avatars`, `artifact_heads` / `output_publications` / `artifact_reads` | moved; where the target already holds the same key, the target's is kept and the source's dropped |
| `agent_notifications`, `event_rules`, `event_proposals`, `chat_events`, `artifact_grants` | moved |
| personal `projects`, personal `outposts`, `memory_stores` of the person | moved; where the target already holds one (a personal space and a runner are one per person and organisation; a memory of the same name), the source's stays with the retired account and the report says `kept` |
| `agents.owner_id`, `work_items.responsible_user_id`, `work_item_responsibility`, `runs.work_owner_user_id`, `task_events.user_id` | re-pointed to the target |
| `agent_sessions`, `conversation_actions`, `conversation_feedback`, `assistant_reads` (a user id held in a text column) | re-pointed |
| `audit_log`, `cost_ledger`, the `created_by` / `decided_by`-like text columns | **left as written**: history names the account that acted, which stays in the table, retired |

Not re-pointed: artifact grants and group rules that name the source as a recipient (they name a subject, not a
foreign key); the administrator re-grants them to the target.

**Retiring the source**: `oidc_sub` and `oidc_issuer` are cleared, the address becomes
`merged-<id>@merged.invalid` (a reserved domain; `normalised_address` refuses it, so no invitation can name it),
groups and `idp_checked_at` are cleared. If the target has no subject, it receives the source's, so the
person's next sign-in lands on the target. There is no `disabled` column: a retired account is one that no
sign-in can find.

## Consequences

- A merge is not undone. The dry run is the safeguard, and the audit row keeps the source's former address.
- Machine accounts are refused on both ends.
- `GET /platform/identity/relink` reports a retired account as `unbound`; it is harmless, and it never matches
  an address.
- Proven on SQLite and on PostgreSQL 16 with forced row-level security: without the platform scope, the owner-only
  tables hide the source's rows and the merge fails.
