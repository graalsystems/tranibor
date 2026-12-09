# 0276 — An audit entry has a page, and the page shows the entry's own link, not the chain's

- **Status**: accepted, 2026-12-09, by the product owner ("in /admin/audit it is not readable. The table
  must hold the trace's id and a link to the trace's detail. The detail page must display according to the
  action") — stream owner review (OR-1209-audit); extends [ADR 0182](0182-the-audit-log-is-a-hash-chain-the-database-keeps.md)
  (the application now reads `seq`, `prev_hash` and `hash` for one entry) and
  [ADR 0265](0265-a-list-page-is-a-table-with-search-pages-bulk-gestures-and-a-create-page.md) (a row opens a page)
- **Concerns**: `GET /audit/{id}` (`getAuditEntry`) and the filters `action`, `since` and `until` of
  `GET /audit` (`openapi.yaml`), `AuditEntry` (`org`, `actor_email`, `actor_name`), `AuditEntryDetail`,
  `AuditEntryIntegrity`; `services/audit_reading.py`, `audit_chain.entry_integrity`; the console's
  `/admin/audit` and `/admin/audit/[id]`

## Context

The audit log's list showed the actor's internal id, the action as a code and the first eight characters of the
target's id, with no link anywhere. There was no way to read one entry, and the entry's payload (what changed,
for which connector, from which value) was out of reach. Over 260 actions exist, each with its own payload.

## Decision

1. **One entry has a path, with exactly the list's scope.** `GET /audit/{id}` answers an entry the caller
   could have seen in `GET /audit` (`audit:read` in its organisation, platform entries only to someone who
   covers the whole instance). An entry that does not exist **and** an entry outside that scope are both a
   **404**, never a 403, so the existence of another organisation's trace is not revealed. The 403 stays
   for a caller who reads the audit of no organisation, as for the list. Both routes build their `where`
   from the same function (`readable_scope`), so the two cannot drift.
2. **The page shows a local integrity verdict, worded so that it does not overclaim.** The API reads the
   entry's `seq`, `prev_hash` and `hash` (ADR 0182 said nothing in the application reads them) and says
   whether the entry's columns still give its hash (`content_matches`) and whether it links to the entry at
   `seq - 1` of its chain, or to the genesis value or the retention checkpoint when that place is gone
   (`links_to_previous`). It is **a check of one entry**: someone who rewrote the whole chain from this entry
   on, hashes recomputed, passes it. Only `tranibor-admin audit verify` against a checkpoint kept outside the
   database sees that, and the page says so. `integrity` is null outside the chain (SQLite).
3. **The console displays by action family, and the fallback never hides a field.** An action's family is
   its longest known prefix; its label is the family and the verb (the last segment). Each family has a body
   that headlines the payload keys it knows, shows before/after pairs, and links to the target when the
   route can be built and the entry is of the session's organisation. **Every body ends with the payload
   keys it did not headline and the raw JSON**: a specific view cannot hide a field, which is what makes a
   new or unknown action safe to show. An outcome badge is **inferred** from payload keys (`ok`, `outcome`,
   `decision`, `status`) or a refusing verb; there is no outcome column.

The list gains the actor's name and e-mail and the organisation's slug (the users and organisations are
joined under their row-level security, so nothing new is exposed), an action-family filter that matches a
dotted prefix, date bounds, and an actor filter that accepts an e-mail (it compared the e-mail with the
user id and found nothing).

## Out of scope

A server-side free-text search (ADR 0265 allows it "when one gets there"; the search still covers the loaded
rows). Verifying the whole chain from the console. A link from an entry whose route needs a slug the payload
does not carry (an agent or a knowledge base by id). An HTTP request id: none is recorded.

## Consequences

- Additive contract change: three optional fields, one schema, one path, three query parameters.
- The 404/403 split is tested on SQLite (`test_audit_entry.py`) and under row-level security
  (`test_rls_postgres.py`); the integrity verdict is tested against a real chain (`test_audit_chain_postgres.py`).
- A new family is a prefix in `lib/audit.ts` and, if it needs more than the generic body, a renderer; an
  action nobody listed still shows all its fields.

## Alternatives rejected

- **`/orgs/{org}/audit/{id}`.** The list is instance-level and platform entries have no organisation; a second
  scope rule would drift from the list's.
- **A 403 for another organisation's entry.** It confirms the trace exists.
- **A verdict on the whole chain in the page.** It is a walk of every entry; it stays an operator's command.
- **One translated string per action.** More than 260 of them, changing with the code.
