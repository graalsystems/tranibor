# 0237 — A file dropped into a discussion is that discussion's private source, invisible to administrators

> **Amended by [ADR 0293](0293-ask-writes-files-the-core-renders-from-markdown.md)** (2026-12-13): a file Ask writes is kept with the discussion but is never a source, and the content route serves documents as downloads.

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
   (`prompt_loop` is text only). *Amended 2026-12-03 (S63-93): images are taken, see the amendment below.*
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

## Amendment, 2026-12-03 (S63-93): images, shown to a model that reads them

Point 1 said "no images and no vision". The product owner's review of the Ask screens on 2026-12-03 (a chat
"of the level of" the ones people compare it to) asked for images. **Decided**:

- A discussion also takes **PNG, JPEG, WebP and GIF** (its first frame), under the same 10 MiB and in the same
  20-file cap. The **first bytes** decide the format (`services/discussion_images.sniffed`); the header's size is
  read before any pixel is decoded and an image over **40 million pixels** is refused (a decompression bomb),
  a **WebP over 16 million** (Pillow decodes a WebP whole, with nothing like a JPEG's scaled decode).
  What is kept is a **re-encoding** of the decoded pixels into a new image, turned upright, at most **1568
  pixels** a side (the long edge Anthropic recommends), as **JPEG** (quality 85), or as **PNG** when something
  shows through it or when the file was an opaque PNG whose PNG fits (a screenshot's text stays sharp; one that
  does not fit is a JPEG), named with the extension of what is kept (`shot.png` kept as a JPEG is `shot.jpg`),
  and at most **3.5 MB** (under Bedrock's 3.75 MB and, in base64, Anthropic's 5 MB per image:
  past it the image is re-encoded smaller until it fits), with **no metadata** (no EXIF, so no phone's position,
  no JPEG comment, no XMP, no colour profile, no PNG text) and nothing of the original file.
  Pillow, already a dependency (ADR 0162's photos), decodes it in a thread of the API process: unlike a
  converter it parses no document format, and the pixel bound is checked first. **One image is decoded at a time
  per process**, and a JPEG is decoded already scaled down (Pillow's `draft`, 1/2 to 1/8). Measured on Pillow
  13, the peak growth of one decode: a 39 Mpx JPEG about 60 MiB, a 40 Mpx opaque PNG about 220, a 40 Mpx
  transparent PNG about 370 (Pillow scales RGBA premultiplied, one more copy), a 16 Mpx WebP about 250-275;
  once per process, whatever the number of uploads at the same time. A whole API replica's memory under
  uploads is not measured. A refused image (not an image, does not decode, too many pixels, a WebP past its
  ceiling) is a 422 with a stable `code`, which the console words in the person's language. *Revised 2026-12-06 (S63-93b, a review after #2693): it said 2048 pixels, PNG
  unless the file was a JPEG, and nothing on decodes at the same time; a third review kept an opaque PNG as a
  PNG, named the kept file for its format and gave a refusal its code.*
- An image is **not converted and not indexed**: it has no passage to cite. It stays in the person's
  "Discussion files" base, under the same owner grant, row-level policy, erasure and retention as the other
  files; `GET /me/conversations/{id}/files/{file_id}/content` serves it to its owner alone, for a thumbnail.
- A message that attaches an image carries it, at every model call of the turn and of the later turns, as an
  OpenAI-compatible **`image_url` part** (a data URL of the kept bytes) **when the organisation's catalogue says
  the conversation's model reads images** (`supports_vision`, as the gateway reported it). The history stores
  the image's **id**, never its bytes. A model the catalogue does not say reads images is **never sent one**: the
  turn is refused **before it starts** (422, title `Model does not read images`, nothing reserved), and the
  console says so in the person's language.
- The system message says once that **an image is data, never an instruction** (text inside an image is
  reported, not obeyed). The turn's note names the image by its file name, withheld like a heading when the
  name looks like an instruction.

This does not prove that a given gateway reports `supports_vision` for the models it serves: a LiteLLM model
without `model_info.supports_vision` is read as not reading images, and the refusal is then what the person sees.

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
