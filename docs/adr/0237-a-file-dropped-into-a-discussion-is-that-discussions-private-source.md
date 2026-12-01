# 0237 — A file dropped into a discussion is that discussion's private source, invisible to administrators

- **Status**: accepted, 2026-11-30 (product owner's decisions of 2026-11-30, after the chat redesign
  review; story S63-68, built by S63-69 onwards)
- **Concerns**: `POST/GET/DELETE /me/conversations/{id}/files` (additive, ADR 0168), `knowledge/formats.py`,
  `knowledge/conversion.py`, `knowledge/access.visible_to`, `readable_bases`, every `/knowledge` listing,
  a new `conversation_sources` table, `assistant_retention.retention_loop`, the audit log,
  `ConversationMessageCreate.files`; amends
  [ADR 0201](0201-a-person-hands-files-to-a-work-item.md) and
  [ADR 0230](0230-a-discussion-is-about-something-everything-a-project-or-a-work-item.md) §8

## Context

A person who asks about a CV, a contract or a spreadsheet wants to drop it into the discussion. ADR 0201
lets a person hand files to a work item, which is a different act: a file handed to a work item is
read by a workflow and kept with the ticket. A file dropped in a discussion is only something to read
and quote. If it landed in an ordinary knowledge base, an administrator would see it in `/knowledge`,
and a person would stop dropping anything sensitive.

## Decision

1. **A file dropped into a discussion is that discussion's private source.** Reading it for a
   discussion is not handing it to a workflow. The route is `POST /me/conversations/{id}/files`
   (multipart), with `GET` and `DELETE`: **10 MiB each, 20 per discussion**. No images and no vision
   (`prompt_loop` is text only).
2. **Checked, then converted away from the API process.** `knowledge/formats.py` checks the bytes
   (extension against magic bytes, zip bomb). `knowledge/conversion.py` runs the converter in a **child
   process with a bare environment, a timeout and a low priority**.
3. **One lazily created base per person, "Discussion files".** Chunks, embeddings and index go into it.
   It is `restricted` (ADR 0114), owned by the person's personal space with an **owner grant**, and
   protected by **row-level security**. Table `conversation_sources(conversation_id, document_id,
   filename, size, created_at)` links a discussion to its documents.
4. **A base of a new `personal` kind, invisible to administrators.** This is the must-fix of the plan: the
   rule is checked in **`knowledge/access.visible_to`, in `readable_bases` and in every `/knowledge`
   listing**, not in the console. An administrator, whatever their role, gets **404** on the base, its
   documents and its chunks, as if they did not exist. A test fails if a listing forgets the rule.
5. **Served only through the knowledge tools**, limited to **that discussion's documents** (never
   another discussion's, though the base is the person's), **as cited passages** (ADR 0235 numbered
   sources). The bytes are never in a message: a turn that attaches files (`ConversationMessageCreate.files`)
   carries each file's **title and outline** only.
6. **Erased with the discussion, and by retention.** `DELETE /me/conversations/{id}` and
   `assistant_retention.retention_loop` purge the documents, chunks and `conversation_sources` rows.
   **Each file leaves one audit row** (who, which discussion, name, size, outcome; never content). Under
   the house assistant's 90-day retention (ADR 0236 §6) a file lives at most as long as its discussion.
7. **"Also add to REC-12" is an explicit option, never a side effect.** It calls ADR 0201's
   `POST /work-items/{id}/files` (`handed_files`) only when the workflow declares `metadata.attachments`
   and the work item is open. Otherwise the option is not offered. The copy in the work item is then
   the ticket's, under the ticket's rights.
8. **A file read taints the discussion** for the web tools (ADR 0238 §5): the file's content must not
   leave through a search query or a fetched URL. File content goes through the injection guard in
   `block` mode (ADR 0235 §1).

## Amendments to earlier records

- **ADR 0201**: reading a file for a discussion is not handing it to a workflow; `handed_files` is
  reached only through point 7.
- **ADR 0230 §8**: handing a discussion's file to the ticket is an explicit option of the person, not the
  default.

Each carries an `Amended by` banner naming this record.

## Rejected alternatives

- **The file in an ordinary restricted base**: administrators would list it in `/knowledge`; "restricted"
  limits readers by grant, not the administrators of the organisation.
- **Bytes in the message history**: they would be re-sent every turn, retained with the text and
  unfit for citation.
- **Conversion in the API process**: a hostile document runs a parser there.
- **Handing every file to the work item by default**: a private question would publish a CV on the
  ticket.

## Consequences

- One more table, one more base kind, and a rule every `/knowledge` reader must honour.
- A person's files survive neither their discussion nor the retention, by design.

## What this does not prove

- This is a decision record: no route, table or screen exists yet. Whether administrators really get
  404 on every listing, and whether erasure leaves no chunk behind, is proven by S63-69 and its tests.
- It does not claim that the converter is safe against every hostile format; point 2 reduces the
  blast radius, it does not remove it.
