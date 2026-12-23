# 0357 — An administrator reads, searches and takes away the audit log they may audit

- **Status**: accepted, 2026-12-23
- **Concerns**: `services/audit_reading.py`, `services/audit_download.py`, `services/sensitive_reads.py`,
  `routers/admin.py` (`GET /audit`, `GET /audit/{id}`, `GET /audit/export`), the console's audit page,
  `packages/contracts` (additive: `q`, `search_since`, `exportAudit`); extends
  [ADR 0276](0276-an-audit-entry-has-a-page-and-shows-its-own-link-not-the-chains.md), builds on
  [ADR 0182](0182-the-audit-log-is-a-hash-chain-the-database-keeps.md)

## Context

Entries of no organisation (`org_id IS NULL`: sign-ins, sign-outs, tokens, platform rights) were written and
chained, and nobody could read them in the console on PostgreSQL: row-level security shows them to the platform
scope alone, which `GET /audit` never opened, while the documentation said that a right covering every
organisation returned them. The console searched only the rows already loaded and exported only those, without
their payload and without saying so. Taking data away, and an administrator reading someone else's run, left
nothing.

## Decision

1. **Two reads.** Organisations' entries are read as before, under row-level security. Platform entries are
   read by a second query in the platform scope, whose condition starts with `org_id IS NULL`. The two are
   merged on `(ts, id)` under one cursor. The page, the entry and the export share the condition.
2. **Who reads the platform chain** is `require_platform_admin`: the `org_admin` of every organisation of the
   instance, or whom an extension grants it; never `Principal.is_platform_admin()`, which any `org_admin`
   satisfies. A `project_owner` of every organisation no longer gets platform entries (SQLite showed them).
3. **An organisation's auditor** also reads `auth.login`, `auth.logout` and `auth.reauthenticate` about members
   of the organisations they audit, and no other platform action. Only entries written since the person became
   a member: adding somebody to an organisation must not open their past. A person who belongs to two
   organisations is seen signing in by both. These entries open without the chain's integrity block: a place
   in the platform's chain counts the whole instance's events.
4. **Search** (`q`, 2 to 200 characters, `LIKE` wildcards escaped) covers the action, the target id, the
   actor's (and re-authenticating person's) name and e-mail, five payload keys and the start of the entry's id.
   With no `since`, it reads 90 days and answers `search_since`.
5. **Export** is the list's filters and scope, streamed in keyset batches of 1,000, newest first, at most
   100,000 entries; headers say how many and whether the cap cut. CSV cells that start with `=`, `+`, `-`,
   `@`, a tab or a carriage return are prefixed with an apostrophe. `audit.export` is written before the first
   byte, in each organisation in scope (and the platform chain when the file or the right reaches it), each
   with its own count. The log cannot be erased, so the entry holds no searched words, an actor only as a user
   id, and an action or target type only when it matched something.
6. **Sensitive reads.** `workitem.output.export` for an output's export or content download, whoever asks.
   `run.transcript.read` when a run's events, transcript or logs are read by a person whose only way in is the
   `org_admin` role: no role of their own on the project, and not the initiator of the work
   (`runs.initiated_by`). One entry per person and run an hour.

## What it costs

No index is added. The search walks `ix_audit_log_ts` backwards and filters: a common word fills a page at
once, a word that is nowhere reads every entry of the window. Measured on PostgreSQL 16 on a loaded
development machine, 2,000,000 entries all inside the 90 days: 0.3 ms for a common word, 4.9 s for a word
found nowhere. A request runs that for the organisations' entries and again for the platform's, and an export
first counts with the same conditions. A trigram index would bring it down and needs a migration.

## Consequences

- A download cut short is still on record as the whole export.
- Two concurrent reads of one run may leave two entries.
- The export of an organisation that has more than 100,000 matching entries is taken in several date ranges.
- Reading an output on screen, the run's other views (access, agents, context) and a person's own artifacts
  leave no entry.
