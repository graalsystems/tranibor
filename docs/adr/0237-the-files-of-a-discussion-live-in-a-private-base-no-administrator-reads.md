# 0237 — The files of a discussion live in a private base that no administrator reads

- **Status**: accepted, 2026-11-30 (product owner's decisions of 2026-11-30, chat redesign; story S63-69)
- **Concerns**: `POST|GET|DELETE /me/conversations/{id}/files`, `ConversationMessageCreate.files`,
  `knowledge_bases.kind`, `conversation_sources`, `knowledge/access`, `knowledge/formats`,
  `knowledge/conversion`, the conversation's knowledge tools, `delete_conversation` and the retention loop;
  extends [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md) §5 and §8

## Context

A person asking a question wants to hand over a document. Nothing but a knowledge base holds documents, and
a base is administered: an organisation administrator lists it, reads it and can be granted it. A file a
person gave to a private discussion must not be readable by an administrator, and must disappear with the
discussion.

## Decision

1. **The bytes are checked, then converted by a child process.** `knowledge/formats.py` compares the extension
   with the magic bytes and refuses a zip bomb; `knowledge/conversion.py` runs the converter in a child with
   a bare environment, a timeout and a low priority. Each file is at most 10 MiB, a discussion holds 20.
2. **One private base per person, created on first use**: "Discussion files", restricted, owned by the
   person's personal space, with an owner grant to the person alone, of the kind `personal`. A `personal`
   base is invisible to administrators, an organisation administrator included: `knowledge/access.visible_to`
   says it, so does every readable or served listing and every `/knowledge` route (404). On PostgreSQL a
   restrictive row-level policy says the same for the base, its documents and its chunks; only the platform
   scope (retention, migrations) and the owner read them. Nobody changes a `personal` base through
   `/knowledge`.
3. **The turn is never given the bytes.** A message may name `files`; the turn is told each one's name, title
   and outline. It reads a file through the knowledge tools, limited to THIS discussion's documents (the
   restriction is in the search query, not a filter after it), as cited passages. A passage that matches the
   injection guard is withheld (block mode).
4. **Erasure follows the discussion.** `DELETE /me/conversations/{id}` and the retention loop purge the
   documents, the chunks and the `conversation_sources` rows. One audit row per file, at upload and at erasure.
5. **No images and no vision**: only text formats the converter reads.

## Consequences

- The same bytes uploaded twice to one discussion are one file; a digest is salted per discussion so that
  the unique `(base, digest)` constraint never joins two discussions.
- A downgrade of the migration deletes every `personal` base: the files are lost.
- Converting and indexing run in the request, not in the background: a background task names no user and a
  personal base is invisible to it on PostgreSQL.
