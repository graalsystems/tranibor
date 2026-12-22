"""A PDF page that holds no text layer is said, never lost in silence (ADR 0354 §1-2, S88-24).

Before, a PDF whose page 2 was a scan converted to `ready` with `warnings: []`, its page 2 gone. The pages are
now classified one by one: zero characters of text layer and something drawn (an image, paths) is a page
without text; a blank page, and a page with a short text layer beside an image, are not."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from tranibor_api.knowledge.conversion import NO_TEXT_OCR_OFF
from tranibor_api.knowledge.convert import convert
from tranibor_api.knowledge.pdf_pages import PageCensus, census, ranges, unread_warning

from . import knowledge_fixtures as fx
from .kits.knowledge import BASE, converted, create_base


def test_a_scanned_page_among_text_pages_is_counted_and_its_place_marked() -> None:
    data = fx.pdf_pages([["Retention policy", "Logs are kept 90 days"], "image", ["Backups", "Kept a year"]])
    markdown, _, warnings, pdf = convert(data, ".pdf")
    assert "Logs are kept 90 days" in markdown and "Kept a year" in markdown and warnings == []
    assert pdf == {"total": 3, "without_text": [2], "positions": True}
    assert markdown.index("<!-- tranibor:page 2 -->") < markdown.index("<!-- tranibor:page 3 -->")
    assert markdown.index("<!-- tranibor:page 3 -->") < markdown.index("Kept a year")


def test_text_drawn_as_shapes_is_a_page_without_text() -> None:
    """The first operator's failing slides: every glyph a vector path, no image, no character."""
    data = fx.pdf_pages([["Tone of voice"], "shapes", "shapes", ["Words to avoid"], "image"])
    assert census(data) == PageCensus(total=5, without_text=(2, 3, 5), with_text=(1, 4))
    assert convert(data, ".pdf")[3] == {"total": 5, "without_text": [2, 3, 5], "positions": True}


@pytest.mark.parametrize(
    "page",
    [
        pytest.param("blank", id="a blank page draws nothing"),
        pytest.param("captioned image", id="a photograph with a two-word caption is read"),
    ],
)
def test_a_page_that_is_not_unread_gives_no_warning(page: str) -> None:
    data = fx.pdf_pages([["Introduction", "Some text"], page])
    assert census(data).without_text == ()  # type: ignore[union-attr]
    markdown, _, warnings, pdf = convert(data, ".pdf")
    assert warnings == [] and pdf is None and "tranibor:page" not in markdown


def test_a_pdf_with_no_text_at_all_is_only_page_marks() -> None:
    markdown, _, warnings, pdf = convert(fx.pdf_pages(["image", "shapes"]), ".pdf")
    assert markdown.strip() == "<!-- tranibor:page 2 -->" and warnings == []
    assert pdf == {"total": 2, "without_text": [1, 2], "positions": True}


def test_a_pdf_pdfium_cannot_open_gives_no_census() -> None:
    assert census(b"%PDF-1.4 not really a pdf") is None


def test_ranges_fold_consecutive_pages() -> None:
    assert ranges((1, 2, 3, 5, 7, 8)) == ["1-3", "5", "7-8"]
    assert ranges(()) == []


def test_a_long_list_of_ranges_is_cut_and_counted_and_fits_a_warning() -> None:
    every_other = tuple(range(1, 400, 2))
    warning = unread_warning(PageCensus(total=400, without_text=every_other))
    assert warning is not None and len(warning) <= 300
    assert warning.startswith("Pages 1, 3, 5, 7, 9, 11, 13, 15, … (200 pages) of 400 hold no text layer")
    assert unread_warning(PageCensus(total=3, without_text=())) is None


async def test_the_document_is_ready_and_carries_the_warning_in_the_list(
    client: AsyncClient, admin: str
) -> None:
    await create_base(client)
    mixed = fx.pdf_pages([["Access policy", "Badges are personal"], "image"])
    document = await converted(client, "mixed.pdf", mixed)
    assert document["status"] == "ready" and "Badges are personal" in document["markdown"]
    assert "tranibor:page" not in document["markdown"]
    assert document["warnings"] == [
        "Page 2 of 2 holds no text layer and was not read: a scanned page, or text drawn as shapes, "
        "needs OCR, which is off for this base"
    ]
    assert document["ocr"] == {
        "total_pages": 2,
        "pages": [],
        "unread_pages": [2],
        "cost_usd": 0.0,
        "model_override": None,
    }
    listed = (await client.get(f"{BASE}/architecture")).json()["documents"]
    assert [d["warnings"] for d in listed] == [document["warnings"]]
    scanned = await converted(client, "scan.pdf", fx.pdf_pages(["image"]))
    assert scanned["status"] == "failed" and scanned["error"] == NO_TEXT_OCR_OFF
    # Turning OCR on repairs it: another file is not needed (ADR 0354 §8).
    assert scanned["needs_new_file"] is False
