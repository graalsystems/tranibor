# SPDX-License-Identifier: Apache-2.0
"""An organisation's own template for its exports (S95-17, ADR 0295 §15).

The writers keep a template's design and drop its text; a template that would run something, or fetch
something, on the machine of whoever opens an export is refused before it is stored.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from typing import Any

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import RGBColor
from httpx import AsyncClient
from openpyxl import Workbook, load_workbook
from pptx import Presentation
from pptx.util import Inches
from tranibor_api.documents.errors import DocumentError
from tranibor_api.documents.render import render, render_in_child
from tranibor_api.documents.template import SAMPLE, check, check_in_child

from .kits.work_item_exports import REPORT, _reported, store

__all__ = ["store"]

ACCENT = "0F766E"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _saved(document: Any) -> bytes:
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _deck_template(*, cover: bool = True) -> bytes:
    """A deck whose content layout is not at the plain deck's place, whose text box is low and narrow, and
    which holds two slides of its own in a section."""
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(12), Inches(6.75)
    if not cover:
        deck.slide_layouts.remove(deck.slide_layouts[0])
    ids = deck.slide_layouts._sldLayoutIdLst
    ids.insert(0, ids[-1])
    assert deck.slide_layouts[0].name == "Vertical Title and Text", "first, and never the one a slide takes"
    content = next(layout for layout in deck.slide_layouts if layout.name == "Title and Content")
    body = content.placeholders[1]
    body.left, body.top, body.width, body.height = Inches(2), Inches(2.5), Inches(6), Inches(3)
    for _ in range(2):
        deck.slides.add_slide(content).shapes.title.text_frame.text = "STALE SLIDE"
    return _saved(deck)


def _letter_template(*, without: tuple[str, ...] = ()) -> bytes:
    document = Document()
    document.sections[0].header.paragraphs[0].text = "Northwind letterhead"
    document.styles["Heading 1"].font.color.rgb = RGBColor.from_string("AA0011")
    document.add_paragraph("STALE TEXT")
    for name in without:
        document.styles[name].delete()
    return _saved(document)


def _book_template() -> bytes:
    workbook = Workbook()
    workbook.active.oddHeader.center.text = "Confidential"
    return _saved(workbook)


def _opened(data: bytes) -> Any:
    return Presentation(io.BytesIO(data))


def test_a_deck_takes_the_templates_layouts_and_none_of_its_slides() -> None:
    markdown = "# Northwind\n\nWho we are\n\n# Plan\n\n- Trade\n- Ship\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
    data = render(markdown, ".pptx", "Deck", ACCENT, _deck_template())
    deck = _opened(data)
    cover, plan = deck.slides
    assert (cover.slide_layout.name, plan.slide_layout.name) == ("Title Slide", "Title and Content")
    assert [s.shapes.title.text_frame.text for s in deck.slides] == ["Northwind", "Plan"]
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        parts = [name for name in package.namelist() if name.startswith("ppt/slides/slide")]
        assert len(parts) == 2 and not any(b"STALE" in package.read(name) for name in package.namelist())
    assert deck.slide_width == Inches(12), "the template's page"
    # The text goes where the template's text box is, and takes its colour.
    body = plan.placeholders[1]
    assert (body.left, body.top, body.width) == (Inches(2), Inches(2.5), Inches(6))
    assert [run.font.color.type for p in body.text_frame.paragraphs for run in p.runs] == [None, None]
    (table,) = [shape for shape in plan.shapes if shape.has_table]
    assert table.left == Inches(2) and table.width == Inches(6) and table.top > body.top
    assert not [shape for shape in plan.slide_layout.shapes if shape.name == "Accent"], (
        "no bar is drawn on it"
    )


def test_a_long_slide_goes_on_within_the_templates_text_box() -> None:
    markdown = "# Steps\n\n" + "\n".join(f"- Step {i} " + "word " * 10 for i in range(30))
    slides = list(_opened(render(markdown, ".pptx", "Deck", ACCENT, _deck_template())).slides)
    plain = list(_opened(render(markdown, ".pptx", "Deck", ACCENT)).slides)
    assert len(slides) > len(plain), "a smaller text box takes more slides"
    for slide in slides:
        box = slide.placeholders[1]
        assert box.top + box.height <= Inches(2.5 + 3) + Inches(0.05)


def test_a_template_without_a_cover_begins_with_a_content_slide() -> None:
    (first, _) = _opened(
        render("# A\n\nWho\n\n# B\n\ntext", ".pptx", "T", ACCENT, _deck_template(cover=False))
    ).slides
    assert first.slide_layout.name == "Title and Content"


def test_a_document_takes_the_templates_styles_and_header_and_none_of_its_text() -> None:
    document = Document(io.BytesIO(render(SAMPLE, ".docx", "Doc", ACCENT, _letter_template())))
    assert document.sections[0].header.paragraphs[0].text == "Northwind letterhead"
    texts = [p.text for p in document.paragraphs]
    assert "STALE TEXT" not in texts and texts[0] == "Title"
    assert document.styles["Heading 1"].font.color.rgb == RGBColor.from_string("AA0011"), "not the accent"


def test_a_templates_table_keeps_its_own_design_and_takes_no_accent() -> None:
    table = "# T\n\n| Year |\n|---|\n| 2025 |\n"
    (grid,) = Document(io.BytesIO(render(table, ".docx", "T", ACCENT, _letter_template()))).tables
    properties = grid.cell(0, 0)._tc.tcPr
    assert properties is None or properties.find(qn("w:shd")) is None


def test_a_document_is_written_in_a_template_that_lacks_the_usual_styles() -> None:
    bare = _letter_template(
        without=("List Bullet", "List Bullet 2", "Intense Quote", "Table Grid", "Heading 1")
    )
    document = Document(io.BytesIO(render(SAMPLE, ".docx", "Doc", ACCENT, bare)))
    texts = [p.text for p in document.paragraphs]
    assert {"Title", "•\tone", "•\tunder it", "1.\tfirst", "A quote"} <= set(texts)
    assert document.paragraphs[0].runs[0].bold and len(document.tables) == 1


def test_a_source_takes_no_template() -> None:
    assert render("# A", ".md", "T", ACCENT, b"not a template") == b"# A"


def _with_part(data: bytes, name: str, content: bytes) -> bytes:
    """The package with one part replaced or added."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as written,
    ):
        for part in source.namelist():
            if part != name:
                written.writestr(part, source.read(part))
        written.writestr(name, content)
    return out.getvalue()


def _linked(data: bytes, kind: str) -> bytes:
    link = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId90" Type="{OFFICE}/{kind}" Target="https://elsewhere.test/x" '
        'TargetMode="External"/></Relationships>'
    )
    return _with_part(data, "word/_rels/settings.xml.rels", link.encode())


@pytest.mark.parametrize(
    ("data", "extension", "said"),
    [
        (lambda: b"prose", ".pptx", "not a PowerPoint presentation"),
        (_letter_template, ".pptx", "save it as a `.pptx` file"),
        (_deck_template, ".docx", "save it as a `.docx` file"),
        (_deck_template, ".md", "a template is one of .pptx, .docx, .xlsx"),
        (_letter_template, ".xlsx", "save it as a `.xlsx` file"),
        (lambda: b"x" * (10 * 1024 * 1024 + 1), ".docx", "at most 10 MiB"),
        (lambda: _linked(_letter_template(), "attachedTemplate"), ".docx", "`attachedTemplate`"),
        (lambda: _linked(_letter_template(), "image"), ".docx", "links to something outside the file"),
        (lambda: _with_part(_letter_template(), "word/vbaProject.bin", b"x"), ".docx", "holds a macro"),
        (lambda: _with_part(_deck_template(), "ppt/embeddings/a.bin", b"x"), ".pptx", "embedded object"),
        (lambda: _with_part(_letter_template(), "a.bin", b"\0" * (101 * 1024 * 1024)), ".docx", "too large"),
    ],
    ids=[
        "prose",
        "other",
        "other-docx",
        "source",
        "other-xlsx",
        "size",
        "attached",
        "image",
        "macro",
        "object",
        "unpacked",
    ],
)
def test_a_template_that_cannot_be_used_or_would_run_something_is_refused(
    data: Any, extension: str, said: str
) -> None:
    with pytest.raises(DocumentError, match="template") as refused:
        check(data(), extension)
    assert said in str(refused.value)


def test_a_template_whose_layouts_hold_no_text_is_refused() -> None:
    deck = Presentation()
    for layout in list(deck.slide_layouts):
        if layout.name != "Title Only":
            deck.slide_layouts.remove(layout)
    with pytest.raises(DocumentError, match="no layout with a title and a text"):
        check(_saved(deck), ".pptx")


async def test_a_template_is_checked_and_written_in_a_child_process() -> None:
    template = _linked(_letter_template(), "hyperlink")
    await check_in_child(template, ".docx", timeout_s=60)
    await check_in_child(_deck_template(), ".pptx", timeout_s=60)
    with pytest.raises(DocumentError, match=r"save it as a `\.pptx` file"):
        await check_in_child(template, ".pptx", timeout_s=60)
    data = await render_in_child("# A", ".docx", title="T", accent=ACCENT, timeout_s=60, template=template)
    assert Document(io.BytesIO(data)).sections[0].header.paragraphs[0].text == "Northwind letterhead"


# ───────────────────────────── the seam: an extension provides the template ─────────────────────────────


@pytest.fixture
def provided() -> Iterator[dict[str, Any]]:
    """What the extension's provider answers, by format, and whom it was asked for."""
    from tranibor_api import extensions

    held: dict[str, Any] = {"asked": []}

    async def provider(session: Any, org: str, format_: str) -> Any:
        held["asked"].append((org, format_))
        answer = held.get(format_)
        if isinstance(answer, Exception):
            raise answer
        return answer

    extensions.declare_export_template_provider(provider)
    yield held
    extensions._EXPORT_TEMPLATE_PROVIDER.clear()


async def test_an_export_is_written_in_the_template_an_extension_provides(
    client: AsyncClient, project: dict[str, Any], provided: dict[str, Any]
) -> None:
    _, artifacts = await _reported(client, project, {"report": REPORT})

    async def header() -> str:
        answer = await client.get(f"{artifacts}/report/export", params={"format": "docx"})
        assert answer.status_code == 200, answer.text
        return str(Document(io.BytesIO(answer.content)).sections[0].header.paragraphs[0].text)

    assert await header() == "", "none provided: the plain design"
    provided["docx"] = _letter_template()
    assert await header() == "Northwind letterhead", "not the plain export that was in memory"
    # A provider that fails, answers something else or a file that cannot be used costs the design alone.
    for wrong in (RuntimeError("down"), "a path", b"prose"):
        provided["docx"] = wrong
        assert await header() == "", wrong
    assert set(provided["asked"]) == {("northwind", "docx")}
    # A workbook is asked for its own (S95-22), and written in it.
    sheet = await client.get(f"{artifacts}/report/export", params={"format": "xlsx"})
    assert sheet.status_code == 200 and ("northwind", "xlsx") in provided["asked"]
    assert not load_workbook(io.BytesIO(sheet.content)).worksheets[0].oddHeader.center.text
    provided["xlsx"] = _book_template()
    sheet = await client.get(f"{artifacts}/report/export", params={"format": "xlsx"})
    assert load_workbook(io.BytesIO(sheet.content)).worksheets[0].oddHeader.center.text == "Confidential"
    assert (await client.get(f"{artifacts}/report/export", params={"format": "md"})).status_code == 200
    assert {asked for _, asked in provided["asked"]} == {"docx", "xlsx"}, "a source has no design to ask for"


def test_one_extension_provides_the_templates(provided: dict[str, Any]) -> None:
    from tranibor_api import extensions

    with pytest.raises(RuntimeError, match="already declared"):
        extensions.declare_export_template_provider(lambda session, org, format_: None)
    with pytest.raises(TypeError):
        extensions.declare_export_template_provider(None)
    extensions.reset()
    assert extensions.export_template_provider() is None
