# SPDX-License-Identifier: Apache-2.0
"""A report as a presentation (S97-07), in the plain 16:9 design or the organisation's template (`pptx`).

**Slides.** A section is a heading of level 1 or 2 and the blocks up to the next one; it is a slide, titled by
its heading, for both layouts (ADR 0309 §2: in `slides`, a section is a slide). What comes before the first
heading is a slide titled by the report. A heading of level 3 stays inside its section. A section that does
not fit goes on with the next slide, its title followed by `(2)`: a table or a timeline is cut between two
rows (the header said again, the total row on the last part), a text between two paragraphs, and a chart
shrinks to two thirds of its height before it moves. More than `pptx.MAX_SLIDES` slides is refused.

**Blocks.** A row of figures is a row of boxes, the value over its label. A chart is a NATIVE chart, its data
the resolved values (bar: clustered columns; line: a line with markers; area; stacked: stacked columns;
doughnut; scatter: an XY scatter), so the person edits it in PowerPoint; `show_table` adds the table of its
values under it. A table is a native table, its header in the accent and its total row in bold. A callout is
a tinted box with a stripe of its tone, a timeline a dated list beside a line, columns side by side, a divider
a thin rule. Text is Markdown, written as `pptx` writes it.

**Design.** The title goes in the layout's title placeholder, and the other placeholders are removed: what a
report draws is shapes, placed in the template's text area (`pptx.Room`). With a template, its theme gives the
charts' colours and the text's ink and faces (ADR 0309 §4: the template wins); in the plain design, the accent
colours a chart of one series. A layout without a title placeholder gets its title in a text box above the
area.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt
from tranibor_core.report import (
    ResolvedChart,
    ResolvedColumns,
    ResolvedEntry,
    ResolvedFigures,
    ResolvedReport,
    ResolvedTable,
    ResolvedText,
    ResolvedTimeline,
)
from tranibor_core.report.resolve import ResolvedBlock

from .blocks import Block, Run, ink_on, parse, plain, xml_safe
from .errors import DocumentError
from .pptx import (
    _INK,
    _TITLES,
    MAX_SLIDES,
    Design,
    Room,
    _bar,
    _designed,
    _lines,
    _plain,
    _rgb,
    _text,
    _write,
)
from .report_docx import TONES
from .report_values import Grid, category, chart_grid, excel_format, headed, shown, table_grid

#: The space between two blocks, in inches.
GAP = 0.2
_TEXT_SIZE = 16
_TABLE_SIZE = 12
_SMALL_SIZE = 14
_CHART_HEIGHT = 3.6
_FIGURES_HEIGHT = 1.25
_GREY = "57606A"

_KINDS = {
    "bar": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "area": XL_CHART_TYPE.AREA,
    "stacked": XL_CHART_TYPE.COLUMN_STACKED,
    "doughnut": XL_CHART_TYPE.DOUGHNUT,
    "scatter": XL_CHART_TYPE.XY_SCATTER,
}


@dataclass(frozen=True)
class Look:
    """The accent, and the ink of the text: None in a template, whose theme gives it."""

    accent: str
    ink: RGBColor | None


def _box(slide: Any, left: float, top: float, width: float, height: float) -> Any:
    return slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))


def _rect(
    slide: Any, box: tuple[float, float, float, float], fill: str, shape: Any = MSO_SHAPE.RECTANGLE
) -> Any:
    drawn = slide.shapes.add_shape(shape, *(Inches(v) for v in box))
    drawn.fill.solid()
    drawn.fill.fore_color.rgb = _rgb(fill)
    drawn.line.fill.background()
    drawn.shadow.inherit = False
    return drawn


def _text_height(blocks: list[Block], size: int, width: float) -> float:
    return (
        sum((_lines(b.text, size, width - 0.35 * b.level) * size * 1.2 + size * 0.4) / 72 for b in blocks)
        + 0.1
    )


# ───────────────────────────── the items a slide stacks ─────────────────────────────


class Item:
    """A block as a slide draws it: its height at a width, the least it can be drawn in, how it is cut."""

    def height(self, width: float) -> float:
        raise NotImplementedError

    def least(self, width: float) -> float:
        return self.height(width)

    def split(self, left: float, width: float) -> tuple[Item, Item] | None:
        """The part that fits in `left` and the rest, or None when it cannot be cut there."""
        return None

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        raise NotImplementedError


class TextItem(Item):
    def __init__(self, blocks: list[Block], size: int = _TEXT_SIZE) -> None:
        self.blocks = blocks
        self.size = size

    def height(self, width: float) -> float:
        return _text_height(self.blocks, self.size, width)

    def split(self, left: float, width: float) -> tuple[Item, Item] | None:
        taken = 0
        while taken < len(self.blocks) and _text_height(self.blocks[: taken + 1], self.size, width) <= left:
            taken += 1
        if taken == 0 or taken == len(self.blocks):
            return None
        return TextItem(self.blocks[:taken], self.size), TextItem(self.blocks[taken:], self.size)

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        box = _box(slide, left, top, width, height)
        _text(box.text_frame, self.blocks, self.size, look.ink)


class FiguresItem(Item):
    def __init__(self, block: ResolvedFigures) -> None:
        self.block = block

    def height(self, width: float) -> float:
        return _FIGURES_HEIGHT

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        items = self.block.items
        each = (width - GAP * (len(items) - 1)) / len(items)
        for index, figure in enumerate(items):
            value = shown(figure.value, figure.format, figure.decimals, figure.unit)
            shape = _rect(
                slide, (left + index * (each + GAP), top, each, height), "F4F5F7", MSO_SHAPE.ROUNDED_RECTANGLE
            )
            shape.name = f"Figure {index + 1}"
            frame = shape.text_frame
            frame.word_wrap = True
            frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            size = max(14, min(28, int((each - 0.3) * 72 / (max(len(value), 1) * 0.55))))
            _write(frame.paragraphs[0], [Run(value)], size, bold=True, ink=look.ink or _INK)
            label = frame.add_paragraph()
            _write(label, [Run(xml_safe(figure.label))], 12, ink=_rgb(_GREY))
            for paragraph in frame.paragraphs:
                paragraph.alignment = PP_ALIGN.LEFT


class GridItem(Item):
    def __init__(self, grid: Grid) -> None:
        self.grid = grid

    def _lines_of(self) -> list[tuple[str, ...]]:
        return [self.grid.header, *self.grid.rows, *([self.grid.totals] if self.grid.totals else [])]

    def _row_height(self, row: tuple[str, ...], width: float) -> float:
        column = max(width / max(len(row), 1) - 0.2, 0.3)
        return max(_lines(text, _TABLE_SIZE, column) for text in row) * _TABLE_SIZE * 1.2 / 72 + 0.12

    def _caption(self) -> float:
        return 0.4 if self.grid.title else 0.0

    def height(self, width: float) -> float:
        return self._caption() + sum(self._row_height(r, width) for r in self._lines_of())

    def split(self, left: float, width: float) -> tuple[Item, Item] | None:
        grid = self.grid
        used = self._caption() + self._row_height(grid.header, width)
        taken = 0
        while taken < len(grid.rows) and used + self._row_height(grid.rows[taken], width) <= left:
            used += self._row_height(grid.rows[taken], width)
            taken += 1
        if taken == len(grid.rows):
            taken -= 1  # the total row did not fit: the last row goes on with it
        if taken < 1:
            return None
        head = grid.part(0, taken, last=False)
        rest = grid.part(taken, len(grid.rows), last=True)
        return GridItem(head), GridItem(rest)

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        grid = self.grid
        if grid.title:
            caption = _box(slide, left, top, width, 0.4)
            _write(
                caption.text_frame.paragraphs[0],
                [Run(xml_safe(grid.title))],
                _SMALL_SIZE,
                bold=True,
                ink=look.ink,
            )
            top += 0.4
        lines = self._lines_of()
        heights = [self._row_height(r, width) for r in lines]
        frame = slide.shapes.add_table(
            len(lines), len(grid.header), Inches(left), Inches(top), Inches(width), Inches(sum(heights))
        )
        table = frame.table
        weights = [min(40, max(4, *(len(r[c]) for r in lines))) for c in range(len(grid.header))]
        for c, weight in enumerate(weights):
            table.columns[c].width = Inches(width * weight / sum(weights))
        total = len(lines) - 1 if grid.totals is not None else -1
        for r, (row, row_height) in enumerate(zip(lines, heights, strict=True)):
            table.rows[r].height = Inches(row_height)
            for c, text in enumerate(row):
                self._cell(table.cell(r, c), text, r, c, header=r == 0, total=r == total, accent=look.accent)

    def _cell(self, cell: Any, text: str, r: int, c: int, *, header: bool, total: bool, accent: str) -> None:
        cell.margin_top = cell.margin_bottom = Inches(0.04)
        cell.fill.solid()
        fill = accent if header else "E9ECEF" if total else "F4F5F7" if r % 2 == 0 else "FFFFFF"
        cell.fill.fore_color.rgb = _rgb(fill)
        paragraph = cell.text_frame.paragraphs[0]
        if c and self.grid.numeric[c]:
            paragraph.alignment = PP_ALIGN.RIGHT
        ink = _rgb(ink_on(accent)) if header else _INK
        _write(paragraph, [Run(xml_safe(text))], _TABLE_SIZE, bold=header or total, ink=ink)


class ChartItem(Item):
    def __init__(self, chart: ResolvedChart, y_label: str | None) -> None:
        self.chart = chart
        self.y_label = y_label

    def height(self, width: float) -> float:
        return _CHART_HEIGHT

    def least(self, width: float) -> float:
        return _CHART_HEIGHT * 2 / 3

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        chart = self.chart
        if not chart.categories and not chart.points:
            box = _box(slide, left, top, width, 0.5)
            said = f"{chart.block.title or 'Chart'}: no data"
            _write(box.text_frame.paragraphs[0], [Run(xml_safe(said))], _SMALL_SIZE, ink=look.ink)
            return
        kind = chart.block.kind
        data = self._scatter() if kind == "scatter" else self._categories()
        place = (Inches(left), Inches(top), Inches(width), Inches(height))
        drawn = slide.shapes.add_chart(_KINDS[kind], *place, data).chart
        drawn.font.size = Pt(12)
        drawn.has_title = chart.block.title is not None
        if chart.block.title is not None:
            drawn.chart_title.text_frame.text = xml_safe(chart.block.title)
        drawn.has_legend = len(chart.series) > 1 or kind == "doughnut"
        if drawn.has_legend:
            drawn.legend.position = XL_LEGEND_POSITION.BOTTOM
            drawn.legend.include_in_layout = False
        self._dress(drawn, look)

    def _categories(self) -> CategoryChartData:
        chart = self.chart
        first = chart.series[0]
        shape = excel_format(first.format, first.decimals, first.values)
        data = CategoryChartData(number_format=shape)  # type: ignore[no-untyped-call]
        data.categories = [xml_safe(category(key)) for key in chart.categories]
        for series in chart.series:
            values = [float(v) if v is not None else None for v in series.values]
            shape = excel_format(series.format, series.decimals, series.values)
            data.add_series(xml_safe(series.label), values, number_format=shape)  # type: ignore[no-untyped-call]
        return data

    def _scatter(self) -> XyChartData:
        data = XyChartData()  # type: ignore[no-untyped-call]
        series = data.add_series(xml_safe(self.y_label or "y"))  # type: ignore[no-untyped-call]
        for across, up in self.chart.points:
            series.add_data_point(float(across), float(up))
        return data

    def _dress(self, drawn: Any, look: Look) -> None:
        chart = self.chart
        kind = chart.block.kind
        if kind == "doughnut":
            plot = drawn.plots[0]
            plot.has_data_labels = True
            plot.data_labels.show_percentage = True
            plot.data_labels.show_value = False
            return
        across = drawn.category_axis
        across.has_title = True
        across.axis_title.text_frame.text = xml_safe(headed(chart.x.label, chart.x.unit))
        unit = self.y_label if kind == "scatter" else chart.series[0].unit
        if unit:
            drawn.value_axis.has_title = True
            drawn.value_axis.axis_title.text_frame.text = xml_safe(unit)
        if kind == "bar" and len(chart.categories) <= 12:
            plot = drawn.plots[0]
            plot.has_data_labels = True
            plot.data_labels.number_format = excel_format(
                chart.series[0].format, chart.series[0].decimals, chart.series[0].values
            )
            plot.data_labels.number_format_is_linked = False
        if look.ink is not None and len(chart.series) <= 1 and kind != "scatter":
            series = drawn.plots[0].series[0]
            if kind == "line":
                series.format.line.color.rgb = _rgb(look.accent)
            else:
                series.format.fill.solid()
                series.format.fill.fore_color.rgb = _rgb(look.accent)


class CalloutItem(Item):
    def __init__(self, tone: str, title: str | None, markdown: str) -> None:
        self.tone = tone
        self.blocks = ([Block("heading", [Run(xml_safe(title))])] if title else []) + [
            Block("paragraph", b.runs) for b in parse(markdown) if b.kind != "table"
        ]

    def height(self, width: float) -> float:
        return _text_height(self.blocks, _SMALL_SIZE, width - 0.5) + 0.25

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        fill, ink = TONES.get(self.tone, TONES["info"])
        _rect(slide, (left, top, width, height), fill).name = "Callout"
        _rect(slide, (left, top, 0.08, height), ink)
        box = _box(slide, left + 0.25, top + 0.1, width - 0.4, height - 0.2)
        _text(box.text_frame, self.blocks, _SMALL_SIZE, _INK)
        if self.blocks and self.blocks[0].kind == "heading":
            for run in box.text_frame.paragraphs[0].runs:
                run.font.color.rgb = _rgb(ink)


class TimelineItem(Item):
    def __init__(self, entries: tuple[ResolvedEntry, ...]) -> None:
        self.entries = entries

    @staticmethod
    def _said(entry: ResolvedEntry) -> str:
        text = f"{shown(entry.date)}  {shown(entry.title)}"
        return text if entry.text is None else f"{text} — {shown(entry.text)}"

    def _entry(self, entry: ResolvedEntry, width: float) -> float:
        return (_lines(self._said(entry), _SMALL_SIZE, width - 0.4) * _SMALL_SIZE * 1.2 + 6) / 72

    def height(self, width: float) -> float:
        return sum(self._entry(e, width) for e in self.entries) + 0.1

    def split(self, left: float, width: float) -> tuple[Item, Item] | None:
        used, taken = 0.1, 0
        while taken < len(self.entries) and used + self._entry(self.entries[taken], width) <= left:
            used += self._entry(self.entries[taken], width)
            taken += 1
        if taken == 0 or taken == len(self.entries):
            return None
        return TimelineItem(self.entries[:taken]), TimelineItem(self.entries[taken:])

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        _rect(slide, (left + 0.08, top, 0.04, height), look.accent).name = "Timeline"
        frame = _box(slide, left + 0.3, top, width - 0.3, height).text_frame
        frame.word_wrap = True
        for index, entry in enumerate(self.entries):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.space_after = Pt(6)
            _write(paragraph, [Run(xml_safe(shown(entry.date)) + "  ", bold=True)], _SMALL_SIZE, ink=look.ink)
            rest = xml_safe(self._said(entry)[len(shown(entry.date)) + 2 :])
            _write(paragraph, [Run(rest)], _SMALL_SIZE, ink=look.ink)


class DividerItem(Item):
    def height(self, width: float) -> float:
        return 0.25

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        _rect(slide, (left, top + height / 2, width, 0.02), "C9CED6").name = "Divider"


class ColumnsItem(Item):
    def __init__(self, columns: list[list[Item]]) -> None:
        self.columns = columns

    def _width(self, width: float) -> float:
        return (width - GAP * (len(self.columns) - 1)) / len(self.columns)

    def height(self, width: float) -> float:
        inner = self._width(width)
        return max(sum(i.height(inner) for i in c) + GAP * (len(c) - 1) for c in self.columns)

    def least(self, width: float) -> float:
        inner = self._width(width)
        return max(sum(i.least(inner) for i in c) + GAP * (len(c) - 1) for c in self.columns)

    def draw(self, slide: Any, left: float, top: float, width: float, height: float, look: Look) -> None:
        inner = self._width(width)
        for index, column in enumerate(self.columns):
            natural = sum(i.height(inner) for i in column) + GAP * (len(column) - 1)
            at = top
            for item in column:
                drawn = item.height(inner) if natural <= height else item.least(inner)
                item.draw(slide, left + index * (inner + GAP), at, inner, drawn, look)
                at += drawn + GAP


# ───────────────────────────── from blocks to items, sections to slides ─────────────────────────────


def _markdown(markdown: str) -> list[Item]:
    """A text block's Markdown: its paragraphs as text, a table in it as a table."""
    items: list[Item] = []
    texts: list[Block] = []
    for block in parse(markdown):
        if block.kind != "table":
            texts.append(block)
            continue
        if texts:
            items.append(TextItem(texts))
            texts = []
        if block.rows:
            rows = tuple(tuple(plain(c) for c in r) for r in block.rows)
            width = max(len(r) for r in rows)
            even = tuple((*r, *("",) * (width - len(r))) for r in rows)
            items.append(GridItem(Grid(None, even[0], even[1:], None, (False,) * width)))
    if texts:
        items.append(TextItem(texts))
    return items


def _items(report: ResolvedReport, block: ResolvedBlock) -> list[Item]:
    if isinstance(block, ResolvedFigures):
        return [FiguresItem(block)]
    if isinstance(block, ResolvedChart):
        y_label = None
        if block.block.y is not None:
            found = report.datasets[block.block.dataset].columns
            column = next(c for c in found if c.name == block.block.y)
            y_label = headed(column.label, column.unit)
        drawn: list[Item] = [ChartItem(block, y_label)]
        return drawn + ([GridItem(chart_grid(block))] if block.block.show_table else [])
    if isinstance(block, ResolvedTable):
        return [GridItem(table_grid(report.report, block))]
    if isinstance(block, ResolvedTimeline):
        return [TimelineItem(block.entries)]
    if isinstance(block, ResolvedColumns):
        return [ColumnsItem([[i for b in column for i in _items(report, b)] for column in block.columns])]
    return _text_items(block)


def _text_items(resolved: ResolvedText) -> list[Item]:
    block = resolved.block
    if block.type == "heading":
        return [TextItem([Block("heading", [Run(xml_safe(block.text))], level=0)], 18)]
    if block.type == "text":
        return _markdown(block.markdown)
    if block.type == "callout":
        return [CalloutItem(block.tone, block.title, block.markdown)]
    return [DividerItem()]


def sections(report: ResolvedReport) -> list[tuple[str, list[ResolvedBlock]]]:
    """The slides' sections: each heading of level 1 or 2 opens one, titled by it; what comes before the first
    is titled by the report."""
    found: list[tuple[str, list[ResolvedBlock]]] = []
    for block in report.blocks:
        if isinstance(block, ResolvedText) and block.block.type == "heading" and block.block.level <= 2:
            found.append((block.block.text, []))
            continue
        if not found:
            found.append((report.report.title, []))
        found[-1][1].append(block)
    return found


def paginate(items: list[Item], room: Room) -> list[list[tuple[Item, float]]]:
    """The items of one section as pages of `(item, height)`: as many as fit, a cut item going on with the
    next page, a chart shrinking before it moves."""
    pages: list[list[tuple[Item, float]]] = [[]]
    left = room.height
    waiting = list(items)
    while waiting:
        item = waiting.pop(0)
        need = item.height(room.width)
        if need <= left or item.least(room.width) <= left:
            pages[-1].append((item, min(need, left)))
            left -= min(need, left) + GAP
            continue
        parts = item.split(left, room.width)
        if parts is not None:
            head, rest = parts
            pages[-1].append((head, head.height(room.width)))
            waiting.insert(0, rest)
        elif pages[-1]:
            waiting.insert(0, item)
        else:  # alone on its slide and still too tall: drawn in the whole area
            pages[-1].append((item, room.height))
        pages.append([])
        left = room.height
    return [page for page in pages if page] or [[]]


def _title(slide: Any, text: str, room: Room, look: Look) -> None:
    title = slide.shapes.title
    if title is None:
        title = _box(slide, room.left, max(0.2, room.top - 1.1), room.width, 0.9)
        _write(title.text_frame.paragraphs[0], [Run(text)], 28, bold=True, ink=look.ink)
    else:
        _write(title.text_frame.paragraphs[0], [Run(text)], None)
    for holder in list(slide.placeholders):
        if holder.placeholder_format.type not in _TITLES:
            holder._element.getparent().remove(holder._element)


def write(report: ResolvedReport, accent: str, template: bytes | None = None) -> bytes:
    design: Design = _plain() if template is None else _designed(template)
    deck, room = design.deck, design.room
    deck.core_properties.title = xml_safe(report.report.title)
    deck.core_properties.author = ""
    deck.core_properties.last_modified_by = ""
    look = Look(accent, design.ink)
    count = 0
    for heading, blocks in sections(report):
        pages = paginate([i for b in blocks for i in _items(report, b)], room)
        for number, page in enumerate(pages):
            count += 1
            if count > MAX_SLIDES:
                raise DocumentError(
                    f"more than {MAX_SLIDES} slides: export the report as xlsx, "
                    "or show fewer rows in its tables"
                )
            slide = deck.slides.add_slide(design.content)
            if template is None and count == 1:
                _bar(design.content, slide, (room.left + 0.1, 1.4, 0.9, 0.05), accent)
            _title(slide, xml_safe(heading) + (f" ({number + 1})" if number else ""), room, look)
            top = room.top
            for item, height in page:
                item.draw(slide, room.left, top, room.width, height, look)
                top += height + GAP
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()
