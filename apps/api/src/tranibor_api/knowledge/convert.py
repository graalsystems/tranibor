# SPDX-License-Identifier: Apache-2.0
"""Turns one document into markdown, in a child process: `python -m tranibor_api.knowledge.convert .ext`.

The bytes come on stdin, a JSON object `{"markdown", "title"}` goes to stdout. The parent kills the
process past its timeout, and the process inherits none of the API's secrets (`conversion.py`
gives it a bare environment): a hostile document reaches a parser, never a database URL or a key.

MarkItDown (MIT) keeps what matters to an agent reading the corpus: headings of a Word document,
one `#` title per slide. A workbook is read directly (`xlsx.py`, S42-09c): one table per sheet, cached
values, a row cap, and the title its core properties declare (none: the parent titles it by its
file). A PDF yields its text, and its bookmarks, when it has some, become its headings
(`pdf_outline.py`); a PDF without bookmarks has no headings (ADR 0051). The pages of a PDF that hold no text
layer are counted and their places marked, for the parent to read them by OCR or name them in a warning,
never to drop them in silence (`pdf_pages.py`, ADR 0354). Structured text (YAML, JSON,
TOML; S51-05) is not parsed at all: it is kept verbatim in a fenced code block, which the parent heads
with the file's path.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys

_BLANKS = re.compile(r"\n{3,}")
_BACKTICKS = re.compile(r"`{3,}")


def fenced(text: str, language: str) -> str:
    """`text` as one fenced code block, the fence longer than any run of backticks inside it."""
    body = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    fence = "`" * max([3, *(len(run) + 1 for run in _BACKTICKS.findall(body))])
    return f"{fence}{language}\n{body}\n{fence}\n"


def convert(
    data: bytes, extension: str, rows_per_sheet: int | None = None
) -> tuple[str, str | None, list[str], dict[str, object] | None]:
    """The markdown of a document, the title its format declares, what it left out (S42-09e), and for a PDF
    with pages without a text layer, those pages (`{"total", "without_text", "positions"}`)."""
    from .formats import FENCE_LANGUAGE, TABLES

    if extension in FENCE_LANGUAGE:
        return fenced(data.decode("utf-8", "replace"), FENCE_LANGUAGE[extension]), None, [], None
    if extension in TABLES:
        from .tables import table_to_markdown
        from .xlsx import DEFAULT_ROWS_PER_SHEET

        markdown, warnings = table_to_markdown(data, extension, rows_per_sheet or DEFAULT_ROWS_PER_SHEET)
        return markdown, None, warnings, None
    if extension == ".xlsx":
        from .xlsx import DEFAULT_ROWS_PER_SHEET, xlsx_to_markdown_with_warnings

        # A workbook openpyxl cannot read falls back to MarkItDown.
        with contextlib.suppress(Exception):
            markdown, warnings, title = xlsx_to_markdown_with_warnings(
                data, rows_per_sheet or DEFAULT_ROWS_PER_SHEET
            )
            return markdown, title, warnings, None
    from markitdown import MarkItDown, StreamInfo

    converter = MarkItDown(enable_plugins=False)
    result = converter.convert_stream(io.BytesIO(data), stream_info=StreamInfo(extension=extension))
    markdown = result.markdown or ""
    pdf: dict[str, object] | None = None
    if extension == ".pdf":
        from .pdf_outline import headed
        from .pdf_pages import census, mark_pages

        # A page without a text layer is said, not lost (ADR 0354 §2): the parent reads it by OCR where the
        # base allows, and names in a warning what stays unread. The marks say where each page starts.
        found = census(data)
        if found and found.without_text:
            marked = mark_pages(markdown, found)
            markdown = marked if marked is not None else markdown
            pdf = {
                "total": found.total,
                "without_text": list(found.without_text),
                "positions": marked is not None,
            }
        markdown = headed(markdown.replace("\f", "\n\n"), data)
    markdown = _BLANKS.sub("\n\n", markdown).strip() + "\n"
    return markdown, (result.title or None), [], pdf


def to_markdown(data: bytes, extension: str, rows_per_sheet: int | None = None) -> tuple[str, str | None]:
    """The markdown of a document and the title its format declares, if any."""
    markdown, title, _, _ = convert(data, extension, rows_per_sheet)
    return markdown, title


def main(argv: list[str]) -> int:
    if len(argv) not in {2, 3} or (len(argv) == 3 and not argv[2].isdigit()):
        sys.stderr.write("usage: python -m tranibor_api.knowledge.convert .ext [rows_per_sheet] < document\n")
        return 2
    data = sys.stdin.buffer.read()
    try:
        markdown, title, warnings, pdf = convert(data, argv[1], int(argv[2]) if len(argv) == 3 else None)
    except Exception as exc:  # the converter's own failure, said to the parent
        sys.stderr.write(f"{type(exc).__name__}: {exc}"[:2000])
        return 1
    sys.stdout.write(json.dumps({"markdown": markdown, "title": title, "warnings": warnings, "pdf": pdf}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
