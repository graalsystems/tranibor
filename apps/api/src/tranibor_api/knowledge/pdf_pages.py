# SPDX-License-Identifier: Apache-2.0
"""The pages of a PDF that hold no text layer, said rather than lost (ADR 0354 §1-2, S88-24).

MarkItDown reads a PDF's text layer. A page that has none (a scan, or a slide whose glyphs were converted to
vector paths) gives it nothing, and before this module a PDF whose other pages had text was `ready` with no
warning: the page was gone and nobody knew. Each page is now classified once, with PDFium (`pypdfium2`,
already installed under MarkItDown's PDF extra): a page whose text layer holds **zero characters** and that
**draws something** (a path, an image, a form) holds no text layer. A blank page draws nothing and is
not counted.

Zero, and not a threshold: in the first operator's corpus, the pages with 1 to 19 characters (a caption on a
photograph, a two-word label beside a logotype) are read correctly, and the pages with none are exactly those
that failed (ADR 0354, measurements §2).

Reading those pages is OCR's (ADR 0354 §3, `ocr/pages.py`); a page OCR did not read is named in a warning,
with the reason (OCR off for the base, past its cap, nothing found). A PDF PDFium cannot open gives no
finding here: its text, if MarkItDown read any, is still worth having.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Where a page of a PDF starts in its markdown, until OCR puts its text there or the mark is removed.
PAGE_MARK = "<!-- tranibor:page {page} -->"
_PAGE_MARK_LINE = re.compile(r"^<!-- tranibor:page \d+ -->$", re.MULTILINE)
#: Past this many ranges, the warning stops listing them (a warning is cut at 300 characters).
MAX_RANGES_SHOWN = 8


@dataclass(frozen=True, slots=True)
class PageCensus:
    """How many pages the PDF has, and the 1-based numbers of those without a text layer."""

    total: int
    without_text: tuple[int, ...]
    #: the pages whose text layer holds text
    with_text: tuple[int, ...] = ()


def census(data: bytes) -> PageCensus | None:
    """The pages of `data` without a text layer; `None` when PDFium cannot open it."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except Exception:  # a damaged PDF: MarkItDown's text, if any, stands alone
        return None
    try:
        found: list[int] = []
        with_text: list[int] = []
        for index in range(len(document)):
            page = document[index]
            try:
                if _has_text(page):
                    with_text.append(index + 1)
                elif _draws_something(page):
                    found.append(index + 1)
            finally:
                page.close()
        return PageCensus(total=len(document), without_text=tuple(found), with_text=tuple(with_text))
    except Exception:
        return None
    finally:
        document.close()


def _has_text(page: object) -> bool:
    textpage = page.get_textpage()  # type: ignore[attr-defined]
    try:
        return bool(textpage.count_chars()) and bool(textpage.get_text_range().strip())
    finally:
        textpage.close()


def _draws_something(page: object) -> bool:
    return next(iter(page.get_objects(max_depth=1)), None) is not None  # type: ignore[attr-defined]


def ranges(pages: tuple[int, ...]) -> list[str]:
    """`(2, 3, 4, 7)` → `["2-4", "7"]`."""
    out: list[str] = []
    start = previous = None
    for page in pages:
        if previous is not None and page == previous + 1:
            previous = page
            continue
        if start is not None:
            out.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = page
    if start is not None:
        out.append(str(start) if start == previous else f"{start}-{previous}")
    return out


#: Why a page without a text layer was not read, when the base reads none.
NEEDS_OCR = "a scanned page, or text drawn as shapes, needs OCR, which is off for this base"


def unread_warning(found: PageCensus, reason: str = NEEDS_OCR) -> str | None:
    """The conversion warning for the pages left unread, `None` when every page that draws has text."""
    if not found.without_text:
        return None
    shown = ranges(found.without_text)
    listed = ", ".join(shown[:MAX_RANGES_SHOWN]) + (", …" if len(shown) > MAX_RANGES_SHOWN else "")
    count = len(found.without_text)
    if len(shown) > MAX_RANGES_SHOWN:
        listed += f" ({count} pages)"
    noun, verb, was = ("Page", "holds", "was") if count == 1 else ("Pages", "hold", "were")
    return (f"{noun} {listed} of {found.total} {verb} no text layer and {was} not read: {reason}")[:300]


def mark_pages(markdown: str, found: PageCensus) -> str | None:
    """The markdown with a `PAGE_MARK` where each page from the second starts; `None` when its pages cannot be
    told apart.

    pdfminer, under MarkItDown, ends each page with a form feed, and the trailing ones are stripped: the text
    between two form feeds is one page's, and a page past the last is empty. MarkItDown's other path (a page
    laid out as a form) joins the pages' texts with nothing between them; then, as whenever the pages with
    text are not where the segments say, the positions are not trusted and `None` says so.
    """
    segments = markdown.split("\f")
    if len(segments) > found.total:
        return None
    holding = {index + 1 for index, segment in enumerate(segments) if segment.strip()}
    if not holding <= set(found.with_text) or any(page > len(segments) for page in found.with_text):
        return None
    out = [segments[0]]
    for page in range(2, found.total + 1):
        out.append(f"\n\n{PAGE_MARK.format(page=page)}\n\n")
        if page <= len(segments):
            out.append(segments[page - 1])
    return "".join(out)


def strip_marks(markdown: str) -> str:
    """The markdown without its page marks."""
    return re.sub(r"\n{3,}", "\n\n", _PAGE_MARK_LINE.sub("", markdown)).strip()
