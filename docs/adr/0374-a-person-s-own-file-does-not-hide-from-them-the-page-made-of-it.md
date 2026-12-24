# 0374 — A person's own file does not hide from them the page made of it, and a link they paste is theirs to open

- **Status**: proposed, 2026-12-24
- **Concerns**: `services/artifact_pages.py` (which revisions open inert, for whom), `content/hints.py`,
  `services/conversation_documents.py` (what Ask is told), `apps/web/src/lib/pages.ts`; amends
  [ADR 0301](0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md) §2; builds on
  [ADR 0338](0338-a-tool-is-offered-to-a-group-reads-under-its-owner-s-delegation-on-its-schedule-and-a-schedule-is-a-sentence.md) §5
  (the inert page)

## Context

A person attaches their own spreadsheet to a discussion and asks for a dashboard. The discussion is marked
once a file is read (ADR 0238 point 6, ADR 0301 §2), so the page written from it was refused, to its author as
to anyone: they saw HTML source. The rule exists because a page that runs can send out what it shows, and
because a file may carry instructions that shaped the page. A page that runs no script and fetches nothing has
neither means.

## Decision

1. **Its owner is shown the page, inert.** An `html` revision of a person's artifact opens under the policy of
   ADR 0338 §5 (no script, no connection, no form) when the caller **owns** the artifact and the file read is
   the one thing that keeps it from running: the record is marked and complete, names nothing restricted, and
   the revision is not restricted, not a ticket's output and not a copy. It never runs, whatever the
   organisation's `artifacts.pages` says, and `off` still shows nothing.
2. **Nobody else is.** A reader, an editor or a viewer of a shared artifact is refused as before. Ownership is
   read again at each request of the content address.
3. **No record, no channel.** Such a page asks for no record channel and its opening is not noted.
4. **What the policy does not govern is taken out of the document.** Chromium and WebKit open the
   `preconnect` and `dns-prefetch` hints of a `<link>` whatever the policy says (measured for ADR 0301). An
   inert page is served with no `<link>`, `srcdoc` or `http-equiv`; this also applies to the pages of
   ADR 0338 §5.

## Consequences

- A dashboard is seen when it is drawn with HTML, CSS and inline SVG, which Ask is told. A page that draws with
  a script still shows an empty frame; a chart library does not run on a person's file.
- **Measured on a page made for it, not yet a test.** On 2026-12-24 a hostile page, served with the bytes,
  headers and shell of this decision, was opened in Chromium 159, Firefox 159 and WebKit 27: its text, table,
  CSS and inline SVG showed, and nothing it held reached a server, on loading or on a click on its form and
  links. The same page without these walls reached it by 23 to 25 ways. The suite of ADR 0301 does not play
  it yet.

## Alternatives discarded

- **Let the page run for its owner.** A script can send what it computes out through means the policy does not
  close, and the file may have written the script.
- **Offer the `report` layout to Ask**, whose page is the platform's renderer over inert data (ADR 0309). It
  is the better long-term answer for charts, and is not built here.
