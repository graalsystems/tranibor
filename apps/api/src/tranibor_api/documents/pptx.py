# SPDX-License-Identifier: Apache-2.0
"""Blocks as a presentation, 16:9: one slide per top heading, in the layouts' own placeholders.

Titles and text sit in placeholders, so the person applies another design to the deck and it follows. A slide
never overflows: the text gets smaller down to `_SIZES[-1]`, then the slide goes on with the next one. A quote
is the slide's speaker notes.

In an organisation's template (S95-17) the slides are its own layouts', the text goes where its text box is,
and every colour and typeface of the text is the template's. A designed template, whose layouts hold no
title and text placeholders, is written as `backgrounds` says (S97-07): its layouts are the slides'
backgrounds, and the title and the text are text boxes where its own slides put them, in their type. There,
the text starts at the size of the template's own text box and gets smaller in steps of 2 points down to two
thirds of it (10 points at the least), then goes on with the next slide, as above.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

from . import backgrounds
from .backgrounds import Look, Placed
from .blocks import Block, Run, ink_on, plain
from .errors import DocumentError
from .template import open_template

MAX_SLIDES = 60
#: The points a slide's text may be set in, the largest that fits first.
_SIZES = (22, 20, 18, 16, 14)
_TABLE_SIZE = 14
_WIDTH, _HEIGHT = 13.333, 7.5


@dataclass(frozen=True)
class Room:
    """Where a slide's text goes, in inches."""

    left: float = 0.75
    top: float = 1.65
    width: float = 11.8
    height: float = 5.2


def _rgb(colour: str) -> RGBColor:
    made: RGBColor = RGBColor.from_string(colour)  # type: ignore[no-untyped-call]
    return made


_INK = _rgb("1F2328")


# ───────────────────────────── the plan: which blocks go on which slide ─────────────────────────────


class Slide:
    def __init__(self, title: list[Run]) -> None:
        self.title = title
        self.blocks: list[Block] = []
        self.notes: list[str] = []


def _slides(blocks: list[Block], title: str) -> list[Slide]:
    """One slide per heading of the highest level present; what comes before the first gets the title."""
    levels = [b.level for b in blocks if b.kind == "heading"]
    top = min(levels, default=1)
    slides: list[Slide] = []
    for block in blocks:
        if block.kind == "heading" and block.level == top:
            slides.append(Slide(block.runs))
            continue
        if not slides:
            slides.append(Slide([Run(title)]))
        if block.kind == "quote":
            slides[-1].notes.append(block.text)
        else:
            slides[-1].blocks.append(block)
    return slides


def _lines(text: str, size: int, width: float) -> int:
    """How many lines `text` takes, erring on the large side: a glyph is about half its size wide."""
    per_line = max(1, int(width * 72 / (size * 0.52)))
    return sum(max(1, math.ceil(len(part) / per_line)) for part in text.split("\n"))


def _row_height(row: list[list[Run]], columns: int, room: Room) -> float:
    tallest = max(
        (_lines(plain(c), _TABLE_SIZE, max(room.width / columns - 0.2, 0.3)) for c in row), default=1
    )
    return tallest * _TABLE_SIZE * 1.2 / 72 + 0.14


def _height(block: Block, size: int, room: Room) -> float:
    if block.kind == "table":
        columns = max((len(r) for r in block.rows), default=1) or 1
        return sum(_row_height(r, columns, room) for r in block.rows) + 0.2
    indent = 0.35 * (block.level + 1) if block.kind == "item" else 0.0
    return (_lines(block.text, size, room.width - indent) * size * 1.2 + size * 0.4) / 72


def _cut(block: Block, size: int, left: float, room: Room) -> tuple[Block, Block | None]:
    """The part of a block that fits in the height `left`, and the rest: a table by rows (its header said
    again), a text by words."""
    if _height(block, size, room) <= left:
        return block, None
    if block.kind == "table" and len(block.rows) > 2:
        columns = max(len(r) for r in block.rows)
        used, taken = _row_height(block.rows[0], columns, room) + 0.2, 1
        while taken < len(block.rows):
            used += _row_height(block.rows[taken], columns, room)
            if used > left and taken > 1:
                break
            taken += 1
        if taken == len(block.rows):
            return block, None
        return Block("table", rows=block.rows[:taken]), Block(
            "table", rows=[block.rows[0], *block.rows[taken:]]
        )
    if block.kind == "table":
        return block, None
    per_line = max(1, int(room.width * 72 / (size * 0.52)))
    keep = max(per_line, int(left * 72 / (size * 1.2)) * per_line - per_line)
    text = block.text
    if len(text) <= keep:
        return block, None
    at = max(text.rfind(" ", 0, keep), text.rfind("\n", 0, keep))
    at = at if at > 0 else keep
    head = Block(block.kind, _until(block.runs, at), block.level, block.number)
    rest = Block("paragraph" if block.kind == "item" else block.kind, _from(block.runs, at + 1), block.level)
    return head, rest


def _until(runs: list[Run], at: int) -> list[Run]:
    out: list[Run] = []
    for run in runs:
        if at <= 0:
            break
        out.append(Run(run.text[:at], run.bold, run.italic, run.code))
        at -= len(run.text)
    return out


def _from(runs: list[Run], at: int) -> list[Run]:
    out: list[Run] = []
    for run in runs:
        if at < len(run.text):
            out.append(Run(run.text[max(0, at) :], run.bold, run.italic, run.code))
        at -= len(run.text)
    return out


def _pages(blocks: list[Block], room: Room, sizes: tuple[int, ...] = _SIZES) -> list[tuple[int, list[Block]]]:
    """The blocks of one slide as `(size, blocks)` pages: one at the largest size that fits, else several."""
    for size in sizes:
        if sum(_height(b, size, room) for b in blocks) <= room.height:
            return [(size, blocks)]
    size = sizes[-2] if len(sizes) > 1 else sizes[-1]
    pages: list[list[Block]] = [[]]
    left = room.height
    waiting = list(blocks)
    while waiting:
        block = waiting.pop(0)
        if pages[-1] and _height(block, size, room) > left and (block.kind != "table" or left < 1.5):
            pages.append([])
            left = room.height
        head, rest = _cut(block, size, left, room)
        pages[-1].append(head)
        left -= _height(head, size, room)
        if rest is not None:
            waiting.insert(0, rest)
            pages.append([])
            left = room.height
    return [(size, page) for page in pages if page]


# ───────────────────────────── the drawing ─────────────────────────────


_PLAIN = Room()


def _widened() -> Any:
    """The library's plain template at 16:9, its master and layouts with it, titles on the left."""
    deck = Presentation()
    ratio = Inches(_WIDTH) / deck.slide_width
    deck.slide_width, deck.slide_height = Inches(_WIDTH), Inches(_HEIGHT)
    master = deck.slide_master
    for holder in (master, *deck.slide_layouts):
        for shape in holder.shapes:
            if shape._element.spPr.xfrm is not None:
                shape.left, shape.width = Emu(int(shape.left * ratio)), Emu(int(shape.width * ratio))
    title, body = master.placeholders[0], master.placeholders[1]
    title.left, title.top, title.width, title.height = (
        Inches(v) for v in (_PLAIN.left, 0.45, _PLAIN.width, 0.95)
    )
    body.left, body.top, body.width, body.height = (
        Inches(v) for v in (_PLAIN.left, _PLAIN.top, _PLAIN.width, _PLAIN.height)
    )
    style = master._element.find(".//{*}titleStyle/{*}lvl1pPr")
    style.set("algn", "l")
    run = style.find("{*}defRPr")
    run.set("sz", "3000")
    run.set("b", "1")
    cover = deck.slide_layouts[0]
    for shape, top, height in zip(cover.placeholders, (2.3, 4.1), (1.6, 1.4), strict=False):
        shape.left, shape.top, shape.width, shape.height = (
            Inches(v) for v in (_PLAIN.left + 0.25, top, _PLAIN.width - 0.5, height)
        )
    return deck


def _bar(layout: Any, scratch: Any, box: tuple[float, float, float, float], accent: str) -> None:
    """The accent, drawn once on the layout (not on each slide: another design replaces it)."""
    shape = scratch.shapes.add_shape(MSO_SHAPE.RECTANGLE, *(Inches(v) for v in box))
    shape.name = "Accent"
    shape.fill.solid()
    shape.fill.fore_color.rgb = _rgb(accent)
    shape.line.fill.background()
    shape.shadow.inherit = False
    layout.shapes._spTree.append(shape._element)


def _write(
    paragraph: Any,
    runs: list[Run],
    size: int | None,
    *,
    bold: bool = False,
    ink: RGBColor | None = _INK,
    look: Look | None = None,
) -> None:
    """The runs, in `look`'s type when a designed template gives one (size, weight and face set after)."""
    backgrounds.aligned(paragraph, look)
    for run in runs:
        for index, part in enumerate(run.text.split("\n")):
            if index:
                paragraph.add_line_break()
            if not part:
                continue
            written = paragraph.add_run()
            written.text = part
            backgrounds.styled(written, look)
            if size is not None:
                written.font.size = Pt(size)
                if ink is not None:
                    written.font.color.rgb = ink
            if bold or run.bold:
                written.font.bold = True
            if run.italic:
                written.font.italic = True
            if run.code:
                written.font.name = "Consolas"


def _unbulleted(paragraph: Any, indent: int = 0) -> None:
    properties = paragraph._p.get_or_add_pPr()
    properties.set("marL", str(indent))
    properties.set("indent", "0")
    properties.insert(0, properties.makeelement(_A + "buNone", {}))


_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _text(frame: Any, blocks: list[Block], size: int, ink: RGBColor | None, look: Look | None = None) -> None:
    frame.word_wrap = True
    for index, block in enumerate(blocks):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        if block.kind == "item" and block.number is None:
            paragraph.level = min(block.level, 4)
            margin = 285750 * (min(block.level, 4) + 1)
            properties = paragraph._p.get_or_add_pPr()
            properties.set("marL", str(margin))
            properties.set("indent", "-285750")
            properties.append(properties.makeelement(_A + "buChar", {"char": "•"}))
            runs = block.runs
        else:
            _unbulleted(paragraph, 285750 * block.level if block.kind in ("item", "paragraph") else 0)
            runs = block.runs if block.number is None else [Run(f"{block.number}. "), *block.runs]
        paragraph.space_before, paragraph.space_after = Pt(0), Pt(size * 0.4)
        _write(paragraph, runs, size, bold=block.kind == "heading", ink=ink, look=look)


def _table(slide: Any, block: Block, top: float, accent: str, room: Room) -> None:
    columns = max(len(r) for r in block.rows)
    heights = [_row_height(r, columns, room) for r in block.rows]
    frame = slide.shapes.add_table(
        len(block.rows), columns, Inches(room.left), Inches(top), Inches(room.width), Inches(sum(heights))
    )
    table = frame.table
    for r, (row, height) in enumerate(zip(block.rows, heights, strict=True)):
        table.rows[r].height = Inches(height)
        for c in range(columns):
            cell = table.cell(r, c)
            cell.margin_top = cell.margin_bottom = Inches(0.05)
            cell.fill.solid()
            cell.fill.fore_color.rgb = (
                _rgb(accent) if r == 0 else _rgb("F4F5F7") if r % 2 == 0 else _rgb("FFFFFF")
            )
            runs = row[c] if c < len(row) else []
            _write(cell.text_frame.paragraphs[0], runs, _TABLE_SIZE, bold=r == 0)
            if r == 0:
                for run in cell.text_frame.paragraphs[0].runs:
                    run.font.color.rgb = _rgb(ink_on(accent))


def _body(slide: Any, blocks: list[Block], size: int, accent: str, design: Design) -> None:
    """Text in the body placeholder first, then, under it, each table and each text that follows one."""
    room = design.room
    look = design.placed.body.look if design.placed is not None else None
    top = room.top
    holder: Any = _held(slide, design.body)
    texts: list[Block] = []

    def flush() -> None:
        nonlocal top, texts, holder
        if not texts:
            return
        height = sum(_height(b, size, room) for b in texts)
        if holder is not None:
            box, holder = holder, None
        else:
            box = slide.shapes.add_textbox(0, 0, 0, 0)
            if look is not None:
                box.name = "Text"
                backgrounds.dress(box, look)
        box.left, box.top, box.width, box.height = (Inches(v) for v in (room.left, top, room.width, height))
        _text(box.text_frame, texts, size, design.ink, look)
        top += height
        texts = []

    for block in blocks:
        if block.kind != "table":
            texts.append(block)
            continue
        flush()
        if block.rows and any(block.rows):
            _table(slide, block, top, accent, room)
            top += _height(block, size, room)
    flush()
    if holder is not None:
        holder._element.getparent().remove(holder._element)  # no empty "Click to add text"


def _held(slide: Any, index: int | None) -> Any | None:
    """The slide's placeholder of this index."""
    if index is None:
        return None
    return next((h for h in slide.placeholders if h.placeholder_format.idx == index), None)


# ───────────────────────────── the design: the plain one, or the organisation's ─────────────────────────────


@dataclass(frozen=True)
class Design:
    """What the slides are made in: the deck, its cover and content layouts, the placeholder of each that
    takes the text, where the content's text goes, and the ink, None when it is the template's. A designed
    template's (`backgrounds`) has no placeholder: `placed` says where its text boxes go, and `sizes` what
    sizes its text is tried in."""

    deck: Any
    cover: Any | None
    content: Any
    subtitle: int | None
    body: int | None
    room: Room
    ink: RGBColor | None
    placed: Placed | None = None
    sizes: tuple[int, ...] = _SIZES


_TITLES = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}
_TEXTS = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT}
#: What a layout repeats on every slide, which a new slide does not take.
_REPEATED = {PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER}


def _of(layout: Any, types: set[Any]) -> list[Any]:
    """The layout's placeholders of these types whose text runs across: never the East Asian vertical ones."""
    return [
        holder
        for holder in layout.placeholders
        if holder.placeholder_format.type in types and holder._element.ph.get("orient") != "vert"
    ]


def _designed(template: bytes) -> Design:
    """The organisation's deck without its slides. The cover is the first layout with a title and a subtitle;
    the content, the first with a title and one text and nothing else, or else the first with a title and a
    text. With no such layout, its slides say where the text goes (`backgrounds`), read before they are
    dropped."""
    deck = open_template(template, ".pptx", Presentation)
    layouts = [layout for layout in deck.slide_layouts if _of(layout, _TITLES)]
    contents = [layout for layout in layouts if _of(layout, _TEXTS)]
    placed = backgrounds.place(deck) if not contents else None
    _dropped_slides(deck)
    if placed is not None:
        return _on_backgrounds(deck, placed)
    simple = [c for c in contents if len(_of(c, _TEXTS)) == 1 and _counted(c) == 2]
    content = (simple or contents)[0]
    body = max(_of(content, _TEXTS), key=lambda holder: int(holder.width or 0) * int(holder.height or 0))
    if not body.width or not body.height:
        raise DocumentError("the text box of the template's content layout has no size")
    room = Room(*(int(v or 0) / Inches(1) for v in (body.left, body.top, body.width, body.height)))
    if room.width < 3 or room.height < 1.5:
        raise DocumentError("the text box of the template's content layout is too small for a slide's text")
    covers = [layout for layout in layouts if _of(layout, {PP_PLACEHOLDER.SUBTITLE})]
    return Design(
        deck=deck,
        cover=covers[0] if covers else None,
        content=content,
        subtitle=_of(covers[0], {PP_PLACEHOLDER.SUBTITLE})[0].placeholder_format.idx if covers else None,
        body=body.placeholder_format.idx,
        room=room,
        ink=None,
    )


def _dropped_slides(deck: Any) -> None:
    """The template's own slides, gone: their text is the template's, not the export's."""
    listed = deck.slides._sldIdLst
    for slide_id in list(listed):
        deck.part.drop_rel(slide_id.rId)
        listed.remove(slide_id)
    # The sections and custom shows name the slides that are gone: PowerPoint would offer to repair the file.
    for gone in ("custShowLst", "extLst"):
        for element in deck.part._element.findall(f"{_P}{gone}"):
            deck.part._element.remove(element)


def _on_backgrounds(deck: Any, placed: Placed) -> Design:
    """A designed template's: the text box where its content slide has its text, tried from its own size down
    to two thirds of it (10 points at the least)."""
    body = placed.body
    room = Room(*(backgrounds.inches(v) for v in (body.left, body.top, body.width, body.height)))
    largest = body.look.size
    floor = min(largest, max(10, round(largest * 2 / 3)))
    sizes = tuple(range(largest, floor - 1, -2)) if largest > floor else (largest,)
    return Design(deck, placed.cover, placed.content, None, None, room, None, placed, sizes)


_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def _counted(layout: Any) -> int:
    """How many placeholders a slide of this layout takes."""
    return sum(holder.placeholder_format.type not in _REPEATED for holder in layout.placeholders)


def _plain() -> Design:
    deck = _widened()
    return Design(deck, deck.slide_layouts[0], deck.slide_layouts[1], 1, 1, _PLAIN, _INK)


def write(blocks: list[Block], title: str, accent: str, template: bytes | None = None) -> bytes:
    design = _plain() if template is None else _designed(template)
    deck, cover, content, room = design.deck, design.cover, design.content, design.room
    deck.core_properties.title = title
    deck.core_properties.author = ""
    deck.core_properties.last_modified_by = ""
    plan = _slides(blocks, title)
    if not plan:
        raise DocumentError("the content is empty: there is no slide to write")
    dressed = template is not None
    count = 0
    for index, planned in enumerate(plan):
        said = planned.blocks
        is_cover = (
            cover is not None
            and index == 0
            and len(plan) > 1
            and len(said) <= 2
            and all(b.kind in ("paragraph", "heading") and len(b.text) <= 200 for b in said)
            and (design.placed is None or design.placed.subtitle is not None or not said)
        )
        pages = [(0, said)] if is_cover else _pages(said, room, design.sizes) or [(0, [])]
        for number, (size, page) in enumerate(pages):
            count += 1
            if count > MAX_SLIDES:
                raise DocumentError(f"more than {MAX_SLIDES} slides: split the presentation")
            slide = deck.slides.add_slide(cover if is_cover else content)
            if design.placed is not None:
                _on_background(slide, planned, number, is_cover, size, page, accent, design)
                continue
            if not dressed:
                _bar(cover, slide, (room.left, 2.45, 0.09, 2.9), accent)
                _bar(content, slide, (room.left + 0.1, 1.4, 0.9, 0.05), accent)
                dressed = True
            heading = slide.shapes.title.text_frame
            _write(heading.paragraphs[0], planned.title, None)
            if number:
                _write(heading.paragraphs[0], [Run(f" ({number + 1})")], None)
            if len(plain(planned.title)) > 60 and not is_cover:
                for run in heading.paragraphs[0].runs:
                    run.font.size = Pt(24)
            if is_cover:
                subtitle = _held(slide, design.subtitle)
                if said and subtitle is not None:
                    _cover(subtitle.text_frame, said, own=template is not None)
            else:
                _body(slide, page, size, accent, design)
            _without_empty(slide)
            if planned.notes and number == 0:
                slide.notes_slide.notes_text_frame.text = "\n".join(planned.notes)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def _on_background(
    slide: Any,
    planned: Slide,
    number: int,
    is_cover: bool,
    size: int,
    page: list[Block],
    accent: str,
    design: Design,
) -> None:
    """A slide of a designed template: no placeholder, the title and the text in boxes where its slides have
    theirs (`backgrounds`)."""
    placed = design.placed
    assert placed is not None
    for holder in list(slide.placeholders):  # a layout's date, footer or number: a new slide never shows them
        holder._element.getparent().remove(holder._element)
    title = placed.cover_title if is_cover and placed.cover_title is not None else placed.title
    runs = [*planned.title, Run(f" ({number + 1})")] if number else planned.title
    box = _box(slide, title, "Title")
    _write(box.text_frame.paragraphs[0], runs, _fitted(plain(runs), title), ink=None, look=title.look)
    if is_cover:
        if page and placed.subtitle is not None:
            frame = _box(slide, placed.subtitle, "Subtitle").text_frame
            for index, block in enumerate(page):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                _write(paragraph, block.runs, placed.subtitle.look.size, ink=None, look=placed.subtitle.look)
    else:
        _body(slide, page, size, accent, design)
    if planned.notes and number == 0:
        slide.notes_slide.notes_text_frame.text = "\n".join(planned.notes)


def _box(slide: Any, where: backgrounds.Box, name: str) -> Any:
    box = slide.shapes.add_textbox(where.left, where.top, where.width, where.height)
    box.name = name
    backgrounds.dress(box, where.look)
    box.text_frame.word_wrap = True
    return box


def _fitted(text: str, where: backgrounds.Box) -> int:
    """A title's size: its box's, or smaller, down to two thirds of it, until it fits the box's height."""
    largest = where.look.size
    floor = max(10, round(largest * 2 / 3))
    width = backgrounds.inches(where.width)
    height = backgrounds.inches(where.height)
    size = largest
    while size > floor and _lines(text, size, width) * size * 1.2 / 72 > height:
        size -= 2
    return max(size, min(floor, largest))


def _without_empty(slide: Any) -> None:
    """No "Click to add text", and no picture frame nobody fills."""
    for holder in list(slide.placeholders):
        if holder.placeholder_format.type in _TITLES:
            continue
        if not (holder.has_text_frame and holder.text_frame.text):
            holder._element.getparent().remove(holder._element)


def _cover(frame: Any, blocks: list[Block], *, own: bool) -> None:
    """The subtitle; `own`: aligned, sized and coloured as the organisation's template has it."""
    for index, block in enumerate(blocks):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        if not own:
            paragraph.alignment = PP_ALIGN.LEFT
        _write(paragraph, block.runs, None if own else 20)
