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

Reading those pages is OCR's (ADR 0354 §3); until then the warning says that they were not read. A PDF PDFium
cannot open gives no finding here: its text, if MarkItDown read any, is still worth having.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Past this many ranges, the warning stops listing them (a warning is cut at 300 characters).
MAX_RANGES_SHOWN = 8


@dataclass(frozen=True, slots=True)
class PageCensus:
    """How many pages the PDF has, and the 1-based numbers of those without a text layer."""

    total: int
    without_text: tuple[int, ...]


def census(data: bytes) -> PageCensus | None:
    """The pages of `data` without a text layer; `None` when PDFium cannot open it."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except Exception:  # a damaged PDF: MarkItDown's text, if any, stands alone
        return None
    try:
        found: list[int] = []
        for index in range(len(document)):
            page = document[index]
            try:
                if not _has_text(page) and _draws_something(page):
                    found.append(index + 1)
            finally:
                page.close()
        return PageCensus(total=len(document), without_text=tuple(found))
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


def unread_warning(found: PageCensus) -> str | None:
    """The conversion warning for the pages left unread, `None` when every page that draws has text."""
    if not found.without_text:
        return None
    shown = ranges(found.without_text)
    listed = ", ".join(shown[:MAX_RANGES_SHOWN]) + (", …" if len(shown) > MAX_RANGES_SHOWN else "")
    count = len(found.without_text)
    if len(shown) > MAX_RANGES_SHOWN:
        listed += f" ({count} pages)"
    noun, verb, was = ("Page", "holds", "was") if count == 1 else ("Pages", "hold", "were")
    return (
        f"{noun} {listed} of {found.total} {verb} no text layer and {was} not read: a scanned page, or text "
        "drawn as shapes, needs OCR (not available yet)"
    )
