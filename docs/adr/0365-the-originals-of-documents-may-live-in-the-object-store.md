# 0365 — The originals of documents may live in the object store

- **Status**: proposed, 2026-12-24
- **Concerns**: `apps/api/src/tranibor_api/knowledge/originals.py`, `originals_move.py`, `originals_cli.py`, the
  columns `knowledge_documents.object_key` and `content_sha256`, the table `object_deletions` and its triggers,
  the setting `knowledge_originals_in_object_store`; builds on
  [ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md) and [ADR 0051](0051-knowledge-bases.md)

## Context

A knowledge document keeps the bytes it was made from, for a later conversion, and a discussion's file is such
a document. They sit in PostgreSQL, so every database backup carries them again. On an installation measured on
2026-12-23 they were 326 MB for 619 documents, half of it in 84 presentations and PDFs. Artifacts already keep
their bytes in the object store.

## Decision

1. **A setting, off by default.** `TRANIBOR_KNOWLEDGE_ORIGINALS_IN_OBJECT_STORE` says where a NEW original
   goes. Turning it on moves where data lives, so configuring an object store (for artifacts) does not turn it
   on. Off, nothing changes.
2. **The row says where.** `object_key` and `content_sha256` beside `content`, `size_bytes` and `mime`. A read
   takes `content` when it holds something, else the object, and checks its SHA-256. Both places are read
   whatever the setting says. `content` first is what makes a rolled-back upgrade safe: a replica that does not
   know the key replaces the column and leaves the key, which is then stale.
3. **One module reads and writes these columns** (`knowledge.originals`). The key is
   `knowledge/<organisation id>/<random>`: never reused, under an id no rename changes, and a read refuses a
   key of another organisation than the row's. No URL of the store is given to anybody: the routes that check
   the caller serve the bytes.
4. **The database writes down what to delete.** A trigger adds the key to `object_deletions` when a document
   row is deleted or its key replaced, in the same transaction. Every path is covered, including the cascades
   (a base, a source, an organisation) and paths not written yet; a rolled-back deletion records nothing.
5. **A put is written down first.** Before an object is put, its key is committed to `object_deletions`, due 24
   hours later. A transaction that rolls back after the put leaves an object for that long, not for ever. (On
   SQLite, when the caller already holds the write lock, the entry is written when its transaction ends: a
   process killed in between leaves one orphan.)
6. **One sweeper deletes**, in the API, every minute: a due key that no document names. It never deletes what a
   row names, whoever wrote the entry, and never a key outside `knowledge/`: a CHECK constraint refuses such a
   row, and the sweeper refuses such a key whatever the table says. An organisation's session may only add an
   entry for a key under one of its own organisations (RLS), and only the platform reads or removes them. The
   trigger records only a key of the removed row's organisation, under the platform scope set for that insert
   alone, so the cascade of a deleted organisation records its keys. A refused deletion is asked again, ten
   minutes apart at most.
7. **The move is an operator's command.** `tranibor-admin originals move` is a dry run unless `--apply`: one
   document per transaction, row locked, object read back and its digest compared before the column is cleared.
   It can be stopped and run again. `originals restore` is the way back, and the migration refuses to go down
   while an original is only in the store.

## Connections

Writing a key down before the put takes a second connection while the request holds its own. The pool is
bounded (`db_pool_size` 10 plus `db_max_overflow` 5, `db_pool_timeout_s` 10). If 15 or more uploads of one
replica all hold a connection and ask for a second, none gets one for 10 seconds; then the waits time out, each
such upload fails (a 500), rolls back and frees its connection, and the others go on. It is not a deadlock for
ever, and nothing is put without having been written down. The put itself also runs while the request holds its
connection, so a slow store uses the pool for as long as it is slow.

## Alternatives rejected

- **Deleting the object in each delete path, before the row** (as artifacts do, ADR 0295 §6). Documents are
  deleted by cascades that no code of ours runs.
- **Listing the bucket to find orphans.** The port `ObjectStore` has no listing, and a bucket shared with other
  things makes a wrong prefix destructive.
- **A key made of the digest.** A shared or reused key makes a deletion race a write.

## Consequences

- **A database dump no longer holds these originals.** The bucket must be backed up with it (the chart's
  `backup.objectStore`); a restore of the database alone keeps the text of every document (`markdown`, chunks:
  search and reading go on) and loses the files given, so no re-conversion, OCR or image in a discussion.
- A deletion reaches the store within a minute of its commit, not inside the request: an erasure succeeds while
  the store is down, and the object goes within ten minutes of its return.
- **Final in the copies later.** An erased original is unreadable through the platform as soon as the erasure
  commits, and leaves the live store within a minute. A bucket is usually copied elsewhere, or keeps versions,
  for some time: it is gone there only when those versions expire, as is already true of a database backup. The
  operator chooses that delay (30 days is a common choice). Nothing here relies on versioning being off: a
  delete leaves a delete marker, a read of the key then finds nothing, no row names it, and keys are never
  reused. The platform asks for no earlier version.
- A replica from before this decision cannot read a moved original: turn the setting on, and move, once every
  replica is upgraded.
- PostgreSQL reuses the space after autovacuum; it returns it to the system only after `VACUUM FULL`. The
  dumps are smaller at once.
