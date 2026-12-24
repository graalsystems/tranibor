# 0363 — The audit log is signed on a schedule, and outlives the organisation it belongs to

- **Status**: proposed, 2026-12-24
- **Extends**: [0182](0182-the-audit-log-is-a-hash-chain-the-database-keeps.md), [0207](0207-the-audit-chains-are-shipped-to-a-siem-from-a-durable-cursor.md)

## Context

Two findings of an audit of the audit log:

- Signed checkpoints exist since ADR 0182 (`tranibor-admin audit checkpoint`), but nothing runs the command, so
  an installation has none, and a rewrite of a whole chain, hashes recomputed, is invisible.
- `audit_log.org_id` cascades. Deleting an organisation erases its chain; only the platform's `org.delete`
  entry is left, and nothing says what the chain held.

## Decision

1. **A CronJob signs.** `global.auditCheckpoint.enabled` (off by default) renders one, weekly by default, that
   runs the existing command with a private key from a Secret the operator creates. Only that pod mounts it: not
   the database, not the API's pods. The command signs one chain per transaction.
2. **The checkpoint leaves the database twice**: as the command's standard output (the anchor line, in the
   pod's log), and as an `audit.checkpoint` entry of the chain it signs, whose payload is that line, which the
   SIEM export (ADR 0207) carries away.
3. **Its age is visible**: `tranibor_audit_checkpoint_timestamp_seconds` is when the LEAST recently signed
   chain was last signed (its first entry when never), an alert fires past `maxAgeSeconds`, and `audit verify`
   says each chain's last signed checkpoint and its age. A chain that no longer verifies is not signed, so it
   ages and alerts.
4. **A deletion takes the chain out first.** The core deletes no organisation; an extension that does calls
   `services.audit_farewell.seal_organisation_audit` in the deletion's transaction. The ORM refuses
   `session.delete(organisation)` without it (`db.org_deletion`). The seal writes an `org.audit.seal` entry
   (which locks the chain's head), then the whole chain to the object store under `audit-farewell/<org id>/`,
   in the export format of ADR 0207, in parts of 20 000 entries, each read back.
5. **The record outlives it.** `record_organisation_deletion` writes `org.delete` in the platform's chain with
   the SHA-256 of the parts concatenated, the number of entries, the last `seq`, the last `hash` and the keys.
6. **Refusal, then an explicit override.** A store that cannot keep the file (unreachable, refusing, or in
   memory) is a 409 `audit_export_required` with nothing deleted. `without_export=True` deletes anyway, and
   `org.delete` says `audit_exported: false`.

## Why not

- **The object store rather than a download the administrator proves**: a digest sent back proves that
  somebody saw a header, not that they kept a file, and every entry written after the download would be lost.
  The platform writes what it deletes, in the same transaction.
- **A database trigger refusing the delete**: it cannot tell whether a file was written. It would need a second
  table saying so, written by the same application.
- **Signing inside the API**: its pods would hold the key.

## What this does not protect against

- Whoever can read Secrets or create pods in the namespace can read the key and sign a rewritten chain. Keeping
  the anchors outside (logs, SIEM) is what still shows it.
- `audit verify` without `--trust` accepts a checkpoint signed by any key. A verifier names the public keys.
- Entries written after the last checkpoint can be rewritten undetected until the next one.
- The metric reads the database: whoever writes to it can insert a row that looks recent. It detects a job that
  stopped, not an attacker.
- The farewell's file is as durable as the bucket it is in; whoever holds the bucket can delete it. Its digest
  in the platform's chain shows a changed file, not a missing one.
- A statement-level `delete(Organization)` or a `DELETE` in SQL does not pass through the guard.
- The organisation's other rows and objects are the deleting extension's to handle; this covers the audit log.
