# SPDX-License-Identifier: Apache-2.0
"""Blocks as a presentation, 16:9: one slide per top heading, in the layouts' own placeholders.

Titles and text sit in placeholders, so the person applies another design to the deck and it follows. A slide
never overflows: the text gets smaller down to `_SIZES[-1]`, then the slide goes on with the next one. A quote
is the slide's speaker notes.
"""

from __future__ import annotations

import io
import math
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

from .blocks import Block, Run, ink_on, plain
from .errors import DocumentError

MAX_SLIDES = 60
#: The points a slide's text may be set in, the largest that fits first.
_SIZES = (22, 20, 18, 16, 14)
_TABLE_SIZE = 14
_WIDTH, _HEIGHT = 13.333, 7.5
_LEFT, _TOP, _ROOM_W, _ROOM_H = 0.75, 1.65, 11.8, 5.2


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


def _row_height(row: list[list[Run]], columns: int) -> float:
    tallest = max((_lines(plain(c), _TABLE_SIZE, _ROOM_W / columns - 0.2) for c in row), default=1)
    return tallest * _TABLE_SIZE * 1.2 / 72 + 0.14


def _height(block: Block, size: int) -> float:
    if block.kind == "table":
        columns = max((len(r) for r in block.rows), default=1) or 1
        return sum(_row_height(r, columns) for r in block.rows) + 0.2
    indent = 0.35 * (block.level + 1) if block.kind == "item" else 0.0
    return (_lines(block.text, size, _ROOM_W - indent) * size * 1.2 + size * 0.4) / 72


def _cut(block: Block, size: int, room: float) -> tuple[Block, Block | None]:
    """The part of a block that fits in `room`, and the rest: a table by rows (its header said again), a text
    by words."""
    if _height(block, size) <= room:
        return block, None
    if block.kind == "table" and len(block.rows) > 2:
        columns = max(len(r) for r in block.rows)
        used, taken = _row_height(block.rows[0], columns) + 0.2, 1
        while taken < len(block.rows):
            used += _row_height(block.rows[taken], columns)
            if used > room and taken > 1:
                break
            taken += 1
        if taken == len(block.rows):
            return block, None
        return Block("table", rows=block.rows[:taken]), Block(
            "table", rows=[block.rows[0], *block.rows[taken:]]
        )
    if block.kind == "table":
        return block, None
    per_line = max(1, int(_ROOM_W * 72 / (size * 0.52)))
    keep = max(per_line, int(room * 72 / (size * 1.2)) * per_line - per_line)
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


def _pages(blocks: list[Block]) -> list[tuple[int, list[Block]]]:
    """The blocks of one slide as `(size, blocks)` pages: one at the largest size that fits, else several."""
    for size in _SIZES:
        if sum(_height(b, size) for b in blocks) <= _ROOM_H:
            return [(size, blocks)]
    size = _SIZES[-2]
    pages: list[list[Block]] = [[]]
    room = _ROOM_H
    waiting = list(blocks)
    while waiting:
        block = waiting.pop(0)
        if pages[-1] and _height(block, size) > room and (block.kind != "table" or room < 1.5):
            pages.append([])
            room = _ROOM_H
        head, rest = _cut(block, size, room)
        pages[-1].append(head)
        room -= _height(head, size)
        if rest is not None:
            waiting.insert(0, rest)
            pages.append([])
            room = _ROOM_H
    return [(size, page) for page in pages if page]


# ───────────────────────────── the drawing ─────────────────────────────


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
    title.left, title.top, title.width, title.height = (Inches(v) for v in (_LEFT, 0.45, _ROOM_W, 0.95))
    body.left, body.top, body.width, body.height = (Inches(v) for v in (_LEFT, _TOP, _ROOM_W, _ROOM_H))
    style = master._element.find(".//{*}titleStyle/{*}lvl1pPr")
    style.set("algn", "l")
    run = style.find("{*}defRPr")
    run.set("sz", "3000")
    run.set("b", "1")
    cover = deck.slide_layouts[0]
    for shape, top, height in zip(cover.placeholders, (2.3, 4.1), (1.6, 1.4), strict=False):
        shape.left, shape.top, shape.width, shape.height = (
            Inches(v) for v in (_LEFT + 0.25, top, _ROOM_W - 0.5, height)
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


def _write(paragraph: Any, runs: list[Run], size: int | None, *, bold: bool = False) -> None:
    for run in runs:
        for index, part in enumerate(run.text.split("\n")):
            if index:
                paragraph.add_line_break()
            if not part:
                continue
            written = paragraph.add_run()
            written.text = part
            if size is not None:
                written.font.size = Pt(size)
                written.font.color.rgb = _INK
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


def _text(frame: Any, blocks: list[Block], size: int) -> None:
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
        _write(paragraph, runs, size, bold=block.kind == "heading")


def _table(slide: Any, block: Block, top: float, accent: str) -> None:
    columns = max(len(r) for r in block.rows)
    heights = [_row_height(r, columns) for r in block.rows]
    frame = slide.shapes.add_table(
        len(block.rows), columns, Inches(_LEFT), Inches(top), Inches(_ROOM_W), Inches(sum(heights))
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


def _body(slide: Any, blocks: list[Block], size: int, accent: str) -> None:
    """Text in the body placeholder first, then, under it, each table and each text that follows one."""
    top = _TOP
    holder: Any = slide.placeholders[1]
    texts: list[Block] = []

    def flush() -> None:
        nonlocal top, texts, holder
        if not texts:
            return
        height = sum(_height(b, size) for b in texts)
        if holder is not None:
            box, holder = holder, None
        else:
            box = slide.shapes.add_textbox(0, 0, 0, 0)
        box.left, box.top, box.width, box.height = (Inches(v) for v in (_LEFT, top, _ROOM_W, height))
        _text(box.text_frame, texts, size)
        top += height
        texts = []

    for block in blocks:
        if block.kind != "table":
            texts.append(block)
            continue
        flush()
        if block.rows and any(block.rows):
            _table(slide, block, top, accent)
            top += _height(block, size)
    flush()
    if holder is not None:
        holder._element.getparent().remove(holder._element)  # no empty "Click to add text"


def write(blocks: list[Block], title: str, accent: str) -> bytes:
    deck = _widened()
    deck.core_properties.title = title
    deck.core_properties.author = ""
    plan = _slides(blocks, title)
    if not plan:
        raise DocumentError("the content is empty: there is no slide to write")
    cover, content = deck.slide_layouts[0], deck.slide_layouts[1]
    dressed = False
    count = 0
    for index, planned in enumerate(plan):
        said = planned.blocks
        is_cover = (
            index == 0
            and len(plan) > 1
            and len(said) <= 2
            and all(b.kind in ("paragraph", "heading") and len(b.text) <= 200 for b in said)
        )
        pages = [(0, said)] if is_cover else _pages(said) or [(0, [])]
        for number, (size, page) in enumerate(pages):
            count += 1
            if count > MAX_SLIDES:
                raise DocumentError(f"more than {MAX_SLIDES} slides: split the presentation")
            slide = deck.slides.add_slide(cover if is_cover else content)
            if not dressed:
                _bar(cover, slide, (_LEFT, 2.45, 0.09, 2.9), accent)
                _bar(content, slide, (_LEFT + 0.1, 1.4, 0.9, 0.05), accent)
                dressed = True
            heading = slide.shapes.title.text_frame
            _write(heading.paragraphs[0], planned.title, None)
            if number:
                _write(heading.paragraphs[0], [Run(f" ({number + 1})")], None)
            if len(plain(planned.title)) > 60 and not is_cover:
                for run in heading.paragraphs[0].runs:
                    run.font.size = Pt(24)
            if is_cover:
                subtitle = slide.placeholders[1]
                if said:
                    _cover(subtitle.text_frame, said)
                else:
                    subtitle._element.getparent().remove(subtitle._element)
            else:
                _body(slide, page, size, accent)
            if planned.notes and number == 0:
                slide.notes_slide.notes_text_frame.text = "\n".join(planned.notes)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def _cover(frame: Any, blocks: list[Block]) -> None:
    for index, block in enumerate(blocks):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = PP_ALIGN.LEFT
        _write(paragraph, block.runs, 20)
