# 0293 — Ask writes files: the core renders a simple document from Markdown

- **Status**: proposed, 2026-12-13 (product owner's request of the same day: "Ask cannot create a PPTX or any
  other document"; story S63-137, reworked as S95-03 before any release carried it; accepted when the owner
  merges it)
- **Concerns**: the house assistant's tools (`write_artifact`, `edit_artifact`),
  `apps/api/src/tranibor_api/documents/`, `GET /artifacts/{id}/versions/{version}/export`, the console's Ask
  page; amends [ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md) §8; its storage (§4), its versions (§5)
  and its content route (§9) are those of
  [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md),
  which replaced them before this record was merged

## Context

Asked for a deck, Ask answered that it had no tool to create a file. ADR 0049 §8 had settled that generation
stays out of the core: Office files come from skills run in a sandbox. That holds for a ticket's work, where a run
has a pod. A discussion is a `prompt` loop in the API: it has no sandbox, and starting one to lay out three slides
would cost a minute and a pod for what takes a second.

The other reason, no Office library in the core, no longer described the code: `markitdown`, which reads a dropped
PPTX, DOCX or XLSX (ADR 0237), already ships `python-pptx` and `openpyxl` in the API's image. And the console
already reads the three formats in the page (S61-18).

Options weighed:

- **An MCP server or a plugin bundled with the platform**: one more process to deploy, secure and upgrade, that
  would hand the bytes back to the API, which must store, authorise and erase them anyway. Worth it for a rich
  renderer; not for a simple one.
- **The code interpreter of a sandbox**: the right place for a corporate template, a chart, an edit of an existing
  deck. Stays open (§8), as a skill or a plugin.
- **A simple renderer in the core** (chosen).

## Decision

1. **One input format.** The model writes Markdown: what it already writes well, and the inverse of what the
   knowledge converter gives for the same files. It never sees nor sends bytes. A `#` heading starts a slide, a
   quote is its speaker notes, a table is a sheet. The tools that take it are ADR 0295 §5's:
   `write_artifact(name, layout, content)`, the layout being `document`, `slides` or `sheet`, and
   `edit_artifact(name, old, new)`, which replaces one passage. The first draft of this record had one tool,
   `create_file(filename, format, content)`: it was never released.
2. **Rendered in a child process**, started as the converter is (`knowledge.conversion.run_child`: bare environment,
   timeout, low priority): the time a layout takes is the content's to decide.
3. **Nothing hidden, nothing fetched.** An image is its alternative text; a link shows its address beside its words,
   since a file travels further than the discussion and its text may come from a page Ask read; a spreadsheet cell is
   a value, never a formula.
4. **Stored as an artifact of the person, not as a discussion file** (ADR 0295 §2 to §4 and §6, which replace
   this point as first written). What Ask writes is a revision of a person's artifact: the Markdown itself, type
   `markdown`, under ADR 0049's digest and versions, its owner's alone. A pptx, a docx or an xlsx is an export of
   a revision, laid out on demand by this record's renderer and never stored. Nothing is added to the discussion's
   files (ADR 0237 is untouched): the listing, the 20 files, the index and a research run hold what the person
   gave, so Ask never quotes itself as a source. A discussion holds at most 50 artifacts, a revision 10 MiB at most.
5. **On the answer that wrote it, numbered by the server** (ADR 0295 §5). `messages[].artifacts` carries the
   artifact and the version each turn wrote. Writing again under the same name, or editing a passage, makes the
   next version of the same artifact; the same content is the same version. The console lists the versions the
   server holds: nothing is matched by name in the browser.
6. **No card to confirm.** A proposal (ADR 0154) protects something that exists elsewhere; this changes nothing outside
   the discussion, and the person can erase it. It is audited (`artifact.write`, `artifact.edit`: who, which
   artifact and version, never the content).
7. **Offered to the house assistant only**, and only in a discussion that may write: an embedded assistant or a
   read-only token has no screen that would show the file.
8. **ADR 0049 §8 is narrowed, not reversed.** The core lays out plain text, lists and tables with the organisation's
   accent colour (ADR 0064). Corporate templates, charts, images, PDF and the edit of an existing file stay out of
   it: they belong to a skill in a sandbox or a plugin. A ticket's artifacts are unchanged.
9. **The file is served by the export route** (ADR 0295 §4). `GET /artifacts/{id}/versions/{version}/export`
   serves the owner a version as a pptx, a docx, an xlsx or its Markdown, always as a download, under the
   `sandbox` policy and `nosniff` of the other content routes. `GET .../files/{file_id}/content` is unchanged: an
   image of the discussion, and a 404 for anything else. The first draft of this record made it serve documents.
10. **A preview beside the discussion.** The console opens the artifact in a non-modal panel on the right: the
    export of the version in view in the viewers of a ticket's artifacts, its Markdown source in a second tab, its
    versions and its downloads. It opens by itself when an answer has just written one on a screen at least
    1024 px wide, without taking the focus.

## Consequences

- `python-docx`, `python-pptx` and `markdown-it-py` become direct dependencies of the API; all three were
  already in the lock file.
- The preview is approximate (fonts, effects): it says so, and the download is the exact file.
- No table, no migration and no dependency of its own: the storage is ADR 0295's (story S95-02).
- The command line and the mobile screens of other clients ignore `messages[].artifacts` until they read it.
- Proven by `test_documents_render.py`, `test_conversation_documents.py`, `tests/ask-artifacts.test.tsx` and
  `e2e-assistants/ask-artifact-panel.spec.ts`. Not proven: how often a real model chooses the tools, and how the
  files look in Microsoft Office itself.
