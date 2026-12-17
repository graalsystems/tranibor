# SPDX-License-Identifier: Apache-2.0
"""A designed template, whose layouts hold no title or text placeholder (S97-07, ADR 0309 §4).

Its layouts are used as designed backgrounds, and the title and the text go where its own slides put them,
in their type. The template is built here, as most designed corporate decks are: pictures and shapes on the
layouts, free text boxes on the slides, a title face and a text face in the theme. No real deck enters the
repository.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any

import pytest
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml.shapes.autoshape import CT_Shape
from pptx.oxml.shapes.picture import CT_Picture
from pptx.shapes.autoshape import Shape
from pptx.util import Inches, Pt
from tranibor_api.documents.errors import DocumentError
from tranibor_api.documents.render import render
from tranibor_api.documents.template import check, check_in_child

ACCENT = "0F766E"
WIDTH, HEIGHT = Inches(13.333), Inches(7.5)
#: Kept from the library's layouts, by position, under a designer's names; the rest are removed.
NAMES = {2: "Empty background", 0: "1_Title slide", 1: "Background white with logo", 6: "Blank"}
REPEATED = {PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER}
DECK = (
    "# Northwind\n\nYear end\n\n# Plan\n\n- Trade\n- Ship\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n"
    "# Next\n\nText.\n"
)


def _saved(deck: Any) -> bytes:
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def _picture() -> io.BytesIO:
    out = io.BytesIO()
    Image.new("RGB", (64, 36), (20, 30, 60)).save(out, "PNG")
    out.seek(0)
    return out


def _on_layout_picture(layout: Any, left: float, top: float, width: float, height: float) -> None:
    _, rid = layout.part.get_or_add_image_part(_picture())
    picture = CT_Picture.new_pic(90 + len(layout.shapes), "Picture", "", rid, *_emu(left, top, width, height))
    layout.shapes._spTree.append(picture)


def _on_layout_fill(layout: Any, colour: str) -> None:
    rectangle = CT_Shape.new_autoshape_sp(80, "Background", "rect", 0, 0, WIDTH, HEIGHT)
    layout.shapes._spTree.append(rectangle)
    shape = Shape(rectangle, layout.shapes)
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor.from_string(colour)


def _emu(*inches: float) -> list[int]:
    return [Inches(value) for value in inches]


def _text(
    shapes: Any,
    box: tuple[float, float, float, float],
    text: str,
    size: int,
    face: str,
    colour: str,
    *,
    wraps: bool = True,
    bold: bool = False,
) -> Any:
    shape = shapes.add_textbox(*_emu(*box))
    frame = shape.text_frame
    frame.word_wrap = wraps
    frame.auto_size = MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
    run = frame.paragraphs[0].add_run()
    run.text = text
    run.font.size, run.font.name, run.font.bold = Pt(size), face, bold
    run.font.color.rgb = RGBColor.from_string(colour)
    return shape


def _designed(*, slides: bool = True, layout_boxes: bool = False) -> bytes:
    """Four layouts with no title or text placeholder, two of them a picture or a fill, a logo; a theme with a
    title face and a text face; a cover, a quote slide and a content slide of free text boxes, a page number,
    a footer, and a subtitle in a group whose children are drawn at half scale."""
    deck = Presentation()
    deck.slide_width, deck.slide_height = WIDTH, HEIGHT
    for index, layout in reversed(list(enumerate(deck.slide_layouts))):
        if index not in NAMES:
            deck.slide_layouts.remove(layout)
            continue
        layout.name = NAMES[index]
        for holder in list(layout.placeholders):
            if holder.placeholder_format.type not in REPEATED:
                holder._element.getparent().remove(holder._element)
    ids = deck.slide_layouts._sldLayoutIdLst
    ids.insert(0, ids[1])  # "Empty background" first, never the one a slide takes
    layouts = {layout.name: layout for layout in deck.slide_layouts}
    cover, content, blank = (layouts[n] for n in ("1_Title slide", "Background white with logo", "Blank"))
    _on_layout_picture(cover, 0, 0, 13.333, 7.5)
    _on_layout_fill(content, "F5EFE6")
    _on_layout_picture(content, 11.6, 6.6, 1.2, 0.6)
    theme = deck.slide_master.part.part_related_by(RELATIONSHIP_TYPE.THEME)
    theme._blob = re.sub(
        rb'(<a:minorFont><a:latin typeface=")[^"]*',
        rb"\1Geist",
        re.sub(rb'(<a:majorFont><a:latin typeface=")[^"]*', rb"\1Display Serif", theme.blob),
    )
    if layout_boxes:  # drawn on a slide of its own, moved onto the layout, the slide then removed
        scratch = deck.slides.add_slide(blank)
        for box in (
            _text(scratch.shapes, (0.8, 0.8, 8, 1), "Title here", 32, "+mj-lt", "1A1A1A"),
            _text(scratch.shapes, (0.8, 2.0, 7.5, 3), "Text here", 16, "+mn-lt", "333333"),
        ):
            content.shapes._spTree.append(box._element)
        listed = deck.slides._sldIdLst
        deck.part.drop_rel(listed[0].rId)
        listed.remove(listed[0])
    if slides:
        first = deck.slides.add_slide(cover)
        _text(first.shapes, (1, 2.5, 6, 1), "STALE cover", 44, "+mj-lt", "FFFFFF", wraps=False, bold=True)
        group = first.shapes.add_group_shape()
        _text(group.shapes, (0, 0, 10, 1.6), "STALE subtitle", 20, "+mn-lt", "F2C94C")
        xfrm = group._element.grpSpPr.get_or_add_xfrm()
        xfrm.off.x, xfrm.off.y, xfrm.ext.cx, xfrm.ext.cy = _emu(1, 3.8, 5, 0.8)
        xfrm.chOff.x, xfrm.chOff.y, xfrm.chExt.cx, xfrm.chExt.cy = _emu(0, 0, 10, 1.6)
        _text(first.shapes, (12.3, 6.9, 0.6, 0.4), "1", 10, "+mn-lt", "FFFFFF")
        quote = deck.slides.add_slide(blank)
        _text(quote.shapes, (1, 2, 11, 3), "STALE quote", 40, "+mj-lt", "1A1A1A")
        plan = deck.slides.add_slide(content)
        _text(plan.shapes, (0.8, 0.3, 3, 0.4), "STALE label", 12, "+mn-lt", "8A8A8A")
        _text(plan.shapes, (0.8, 0.8, 8, 1), "STALE title", 32, "+mj-lt", "1A1A1A", wraps=False, bold=True)
        _text(plan.shapes, (0.8, 2.0, 7.5, 1.2), "STALE text of the template", 16, "+mn-lt", "333333")
        _text(plan.shapes, (0.8, 6.5, 4, 0.4), "STALE footer", 9, "+mn-lt", "8A8A8A")
    return _saved(deck)


def _opened(data: bytes) -> Any:
    return Presentation(io.BytesIO(data))


def _named(slide: Any, name: str) -> Any:
    (shape,) = [shape for shape in slide.shapes if shape.name == name]
    return shape


def _runs(shape: Any) -> list[Any]:
    return [run for paragraph in shape.text_frame.paragraphs for run in paragraph.runs]


def test_a_designed_template_is_accepted() -> None:
    check(_designed(), ".pptx")


async def test_a_designed_template_is_checked_in_a_child_process() -> None:
    await check_in_child(_designed(), ".pptx", timeout_s=60)


def test_a_deck_is_written_on_the_designed_backgrounds_where_its_slides_put_the_text() -> None:
    data = render(DECK, ".pptx", "Deck", ACCENT, _designed())
    deck = _opened(data)
    cover, plan, after = deck.slides
    assert [slide.slide_layout.name for slide in deck.slides] == [
        "1_Title slide",
        "Background white with logo",
        "Background white with logo",
    ], "the first slide's layout, then the first later slide's with a title and a text: not the quote's"
    assert not [shape for slide in deck.slides for shape in slide.placeholders]
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        assert len([n for n in package.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]) == 3
        assert not any(b"STALE" in package.read(name) for name in package.namelist())
    # The cover: the title where the first slide has it, widened to the margin (it does not wrap), in its
    # type.
    title = _named(cover, "Title")
    assert (title.left, title.top, title.width) == (Inches(1), Inches(2.5), WIDTH - Inches(2))
    assert title.text_frame.text == "Northwind"
    (run,) = _runs(title)
    assert (run.font.size, run.font.name, run.font.bold) == (Pt(44), "+mj-lt", True)
    assert run.font.color.rgb == RGBColor.from_string("FFFFFF")
    # The subtitle sat in a group drawn at half scale: its place on the page is what counts.
    subtitle = _named(cover, "Subtitle")
    assert (subtitle.left, subtitle.top, subtitle.width) == (Inches(1), Inches(3.8), Inches(5))
    (run,) = _runs(subtitle)
    assert (run.text, run.font.size, run.font.name) == ("Year end", Pt(20), "+mn-lt")
    assert run.font.color.rgb == RGBColor.from_string("F2C94C")
    # A content slide: the title in the content slide's type, the text in its text box's.
    title = _named(plan, "Title")
    assert (title.left, title.top, title.width) == (Inches(0.8), Inches(0.8), WIDTH - Inches(1.6))
    assert [r.font.size for r in _runs(title)] == [Pt(32)] and title.text_frame.text == "Plan"
    text = _named(plan, "Text")
    assert (text.left, text.top, text.width) == (Inches(0.8), Inches(2), Inches(7.5))
    assert [r.text for r in _runs(text)] == ["Trade", "Ship"]
    for run in _runs(text):
        assert (run.font.size, run.font.name) == (Pt(16), "+mn-lt")
        assert run.font.color.rgb == RGBColor.from_string("333333")
    (table,) = [shape for shape in plan.shapes if shape.has_table]
    assert (table.left, table.width) == (Inches(0.8), Inches(7.5)) and table.top > text.top
    assert _named(after, "Text").text_frame.text == "Text."


def test_the_templates_theme_fonts_are_kept() -> None:
    data = render(DECK, ".pptx", "Deck", ACCENT, _designed())
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        theme = package.read("ppt/theme/theme1.xml")
    assert b'<a:majorFont><a:latin typeface="Display Serif"' in theme
    assert b'<a:minorFont><a:latin typeface="Geist"' in theme


def test_a_long_text_gets_smaller_within_a_floor_then_goes_on_within_the_derived_box() -> None:
    markdown = "# Steps\n\n" + "\n".join(f"- Step {i} " + "word " * 10 for i in range(30))
    slides = list(_opened(render(markdown, ".pptx", "Deck", ACCENT, _designed())).slides)
    assert len(slides) > 1
    assert [_named(s, "Title").text_frame.text for s in slides[:2]] == ["Steps", "Steps (2)"]
    # The text box grows from its sample's 1.2 inches down to the footer, 0.1 inch above it.
    bottom = Inches(6.4)
    for slide in slides:
        assert slide.slide_layout.name == "Background white with logo"
        text = _named(slide, "Text")
        assert text.top + text.height <= bottom + Inches(0.05)
        assert {run.font.size for run in _runs(text)} <= {Pt(16), Pt(14), Pt(12)}, "two thirds of 16 at least"
    short = _opened(render("# Steps\n\n" + "word " * 230, ".pptx", "Deck", ACCENT, _designed())).slides
    (only,) = short
    assert {run.font.size for run in _runs(_named(only, "Text"))} == {Pt(14)}, "smaller, not on two slides"


def test_a_long_title_gets_smaller_within_a_floor() -> None:
    long = "A title that goes on " * 8
    (slide,) = _opened(render(f"# {long}\n\nText.", ".pptx", "Deck", ACCENT, _designed())).slides
    sizes = {run.font.size for run in _runs(_named(slide, "Title"))}
    assert sizes and all(Pt(21) <= size < Pt(32) for size in sizes)


def test_a_templates_layout_text_boxes_place_the_text_when_no_slide_does() -> None:
    data = render(DECK, ".pptx", "Deck", ACCENT, _designed(slides=False, layout_boxes=True))
    deck = _opened(data)
    assert {slide.slide_layout.name for slide in deck.slides} == {"Background white with logo"}, "no cover"
    first = deck.slides[0]
    assert (_named(first, "Title").left, _named(first, "Title").top) == (Inches(0.8), Inches(0.8))
    texts = [s.text_frame.text for s in first.slide_layout.shapes if s.has_text_frame]
    assert "Title here" not in texts and "Text here" not in texts, "the layout's sample text is dropped"


def _bare(*boxes: tuple[float, float, float, float, int]) -> bytes:
    """One layout with no placeholder; one slide of these boxes (left, top, width, height in inches, size)."""
    deck = Presentation()
    for layout in list(deck.slide_layouts)[1:]:
        deck.slide_layouts.remove(layout)
    (layout,) = deck.slide_layouts
    for holder in list(layout.placeholders):
        holder._element.getparent().remove(holder._element)
    if boxes:
        slide = deck.slides.add_slide(layout)
        for *box, size in boxes:
            _text(slide.shapes, (box[0], box[1], box[2], box[3]), "Sample", size, "+mn-lt", "000000")
    return _saved(deck)


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (_bare, "neither a slide nor a layout's text boxes show where a title and a text go"),
        (lambda: _bare((1, 1, 6, 1, 40)), "none of its 1 slides has both a title box and a text box"),
        (lambda: _bare((1, 1, 6, 1, 40), (1, 3, 1.5, 1, 18)), "of at least 3 by 1.5 inches"),
    ],
    ids=["nothing", "title-only", "text-too-narrow"],
)
def test_a_designed_template_that_shows_nowhere_for_the_text_is_refused_with_why(
    data: Any, said: str
) -> None:
    with pytest.raises(DocumentError, match="no layout with a title and a text") as refused:
        check(data(), ".pptx")
    assert said in str(refused.value)


def test_a_template_with_placeholders_keeps_them_whatever_its_slides_show() -> None:
    """The placeholder rule wins: a template whose content layout has a title and a text is written as before,
    even when its own slides are free text boxes."""
    deck = Presentation()
    content = deck.slide_layouts[1]
    sample = deck.slides.add_slide(content)
    _text(sample.shapes, (1, 1, 8, 1), "STALE free title", 40, "+mj-lt", "000000")
    _text(sample.shapes, (1, 3, 8, 3), "STALE free text", 18, "+mn-lt", "000000")
    written = _opened(render(DECK, ".pptx", "Deck", ACCENT, _saved(deck)))
    assert [s.slide_layout.name for s in written.slides] == [
        "Title Slide",
        "Title and Content",
        "Title and Content",
    ]
    plan = written.slides[1]
    assert plan.shapes.title.text_frame.text == "Plan"
    assert plan.placeholders[1].text_frame.text == "Trade\nShip"
    assert not [shape for shape in plan.shapes if shape.name in ("Title", "Text", "Subtitle")]
    assert {run.font.size for p in plan.placeholders[1].text_frame.paragraphs for run in p.runs} == {Pt(22)}
