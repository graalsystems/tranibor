# 0293 — Ask writes files: the core renders a simple document from Markdown

- **Status**: proposed, 2026-12-13 (product owner's request of the same day: "Ask cannot create a PPTX or any
  other document"; story S63-137; accepted when the owner merges it)
- **Concerns**: the house assistant's tools (`create_file`), `apps/api/src/tranibor_api/documents/`,
  `services/discussion_files.py`, `GET /me/conversations/{id}/files/{file_id}/content`, the additive
  `messages[].files`, the console's Ask page; amends
  [ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md) §8 and
  [ADR 0237](0237-a-file-dropped-into-a-discussion-is-that-discussions-private-source.md)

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

1. **One tool, one input format.** `create_file(filename, format, content)`, `format` being `pptx`, `docx`, `xlsx`
   or `md`, `content` being Markdown: what a model already writes well, and the inverse of what the knowledge
   converter gives for the same files. The model never sees nor sends bytes. A `#` heading starts a slide, a quote
   is its speaker notes, a table is a sheet.
2. **Rendered in a child process**, started as the converter is (`knowledge.conversion.run_child`: bare environment,
   timeout, low priority): the time a layout takes is the content's to decide.
3. **Nothing hidden, nothing fetched.** An image is its alternative text; a link shows its address beside its words,
   since a file travels further than the discussion and its text may come from a page Ask read; a spreadsheet cell is
   a value, never a formula.
4. **Kept as a discussion file, not as an input.** The bytes go to the same private base, under the same owner and
   the same erasure as a file the person dropped (ADR 0237): no new table. But a file Ask wrote
   (`source = "assistant"`) is **never indexed nor served by the knowledge tools**: Ask would quote itself as a source.
   It is not in the person's list, does not count in their 20 files and does not enter a research run. A discussion
   holds at most 50 of them, each 10 MiB at most.
5. **On the answer that wrote it.** `messages[].files` carries what each turn wrote. Changing a file is writing it
   again under the same name: another file, and the console shows those of one name as versions. The same content
   under the same name is the same file.
6. **No card to confirm.** A proposal (ADR 0154) protects something that exists elsewhere; this changes nothing outside
   the discussion, and the person can erase it. It is audited (`conversation.file.produce`).
7. **Offered to the house assistant only**, and only in a discussion that may write: an embedded assistant or a
   read-only token has no screen that would show the file.
8. **ADR 0049 §8 is narrowed, not reversed.** The core lays out plain text, lists and tables with the organisation's
   accent colour (ADR 0064). Corporate templates, charts, images, PDF and the edit of an existing file stay out of
   it: they belong to a skill in a sandbox or a plugin. A ticket's artifacts are unchanged.
9. **The content route serves documents.** `GET .../files/{file_id}/content` answered a 404 for anything but an image. It
   now serves the owner any file of the discussion, an image inline and everything else as a download, under the same
   `sandbox` policy and `nosniff`.
10. **A preview beside the discussion.** The console opens the file in a non-modal panel on the right, with the viewers
    of a ticket's artifacts. It opens by itself when an answer has just written a file on a screen at least 1024 px
    wide, without taking the focus.

## Consequences

- `python-docx`, `python-pptx` and `markdown-it-py` become direct dependencies of the API; all three were
  already in the lock file.
- The preview is approximate (fonts, effects): it says so, and the download is the exact file.
- The command line and the mobile screens of other clients ignore `messages[].files` until they read it.
- Proven by `test_documents_render.py`, `test_conversation_documents.py`, `tests/ask-files.test.tsx` and
  `e2e-assistants/ask-file-panel.spec.ts`. Not proven: how often a real model chooses the tool, and how the files look
  in Microsoft Office itself.
