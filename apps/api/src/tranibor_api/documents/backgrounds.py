# SPDX-License-Identifier: Apache-2.0
"""A designed template: its layouts as backgrounds, the text where its slides put it (S97-07, ADR 0309 §4).

Most designed corporate decks hold no title or body placeholder: their layouts are pictures and shapes, and
their slides are free text boxes over them. Such a template is used this way:

- **What a slide shows.** The text boxes of a slide (or of a layout, when no slide says it) are its free
  shapes with a letter in their text, groups included, placeholders and page numbers left out. The **title**
  is the one set in the largest type, the highest of those on a tie; the **text** is the largest of the
  others by area.
- **The cover** is the first slide's layout, its title box and its text box (the subtitle) when it has a
  title.
- **The content** is the layout of the first slide after it whose title and text boxes are found, and whose
  text box holds a slide's text once grown (at least 3 inches wide and 1.5 high); else the first slide's;
  else the first layout whose own free text boxes do, those boxes being then removed from the layout (they
  are its sample text, dropped as a slide's is).
- **A box grows** to hold any text, as a designer's box sized to its sample text would not: a box that does
  not wrap widens to the page's margin on the side its alignment leaves open; the text box, anchored at its
  top, deepens to the page's margin or the first other text, logo or shape below it, whichever comes first.
- **The look** of a box is its first run's: size, face (a theme face stays the theme's, `+mj-lt` or
  `+mn-lt`), colour, weight, with the box's insets, anchor, list style and alignment.

Nothing usable, and the template is refused with the reason. What is not carried: a background set on a
sample slide itself rather than on its layout, a title held in a placeholder of a layout with no text
placeholder, and the place of a second text box (two columns become one).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from lxml import etree
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml import parse_xml
from pptx.util import Inches

from .errors import DocumentError

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
#: The smallest text box a slide's text is written in, in inches (the placeholder rule's).
MIN_WIDTH, MIN_HEIGHT = 3.0, 1.5
#: What a run keeps of its source: not the proofing marks, nor what names another part of the source slide.
_DROPPED_ATTRIBUTES = ("lang", "altLang", "dirty", "err", "noProof", "smtClean", "smtId", "sz", "kumimoji")
_DROPPED_CHILDREN = ("hlinkClick", "hlinkMouseOver", "rtl", "extLst")
_AUTOFIT = ("spAutoFit", "normAutofit", "noAutofit")
_MARGIN = Inches(0.4)
_GAP = Inches(0.1)
#: A size a text box with no size of its own, nor of its presentation, is set in (PowerPoint's).
_DEFAULT_SIZE = 18

Transform = Callable[[int, int, int, int], tuple[int, int, int, int]]


@dataclass(frozen=True)
class Look:
    """How a box's text is set: its size in points, and copies of its run, list style and body properties."""

    size: int
    run: Any | None
    list_style: Any | None
    body: Any | None
    align: str | None


@dataclass(frozen=True)
class Box:
    """Where a text goes, in EMU, and how it looks."""

    left: int
    top: int
    width: int
    height: int
    look: Look


@dataclass(frozen=True)
class Placed:
    """The cover's layout and boxes (None when there is no cover), and the content's."""

    cover: Any | None
    cover_title: Box | None
    subtitle: Box | None
    content: Any
    title: Box
    body: Box


@dataclass(frozen=True)
class _Found:
    element: Any
    left: int
    top: int
    width: int
    height: int
    look: Look
    wraps: bool
    anchored_top: bool


def place(deck: Any) -> Placed:
    """Where a designed template's text goes, read from its slides before they are dropped; raises
    `DocumentError` with the reason when nothing shows it."""
    width, height = int(deck.slide_width), int(deck.slide_height)
    default = _presentation_size(deck)
    slides = list(deck.slides)
    read = [_found(slide.shapes, default) for slide in slides]
    cover = cover_title = subtitle = None
    if read:
        first = _title_and_text(read[0])
        if first is not None:
            title, other = first
            cover = slides[0].slide_layout
            cover_title = _box(title, [], width, height, deepen=False)
            subtitle = _box(other, [], width, height, deepen=False) if other is not None else None
    for index in [*range(1, len(slides)), *range(min(1, len(slides)))]:
        layout = slides[index].slide_layout
        found = _content(read[index], layout, width, height)
        if found is not None:
            return Placed(cover, cover_title, subtitle, layout, *found)
    for layout in deck.slide_layouts:
        own = _found(layout.shapes, default)
        found = _content(own, layout, width, height)
        if found is not None:
            for shape in own:  # the layout's sample text would show behind every slide
                shape.element.getparent().remove(shape.element)
            return Placed(cover, cover_title, subtitle, layout, *found)
    if not slides:
        raise DocumentError(
            "the template has no layout with a title and a text, and neither a slide nor a layout's text "
            "boxes show where a title and a text go: a slide has nowhere to go"
        )
    raise DocumentError(
        f"the template has no layout with a title and a text, and none of its {len(slides)} slides has "
        f"both a title box and a text box of at least {MIN_WIDTH:g} by {MIN_HEIGHT:g} inches: "
        "a slide has nowhere to go"
    )


def _content(found: list[_Found], layout: Any, width: int, height: int) -> tuple[Box, Box] | None:
    paired = _title_and_text(found)
    if paired is None:
        return None
    title, text = paired
    if text is None:
        return None
    obstacles = [*found, *_drawn(layout, width, height)]
    body = _box(text, obstacles, width, height, deepen=True)
    if body.width < Inches(MIN_WIDTH) or body.height < Inches(MIN_HEIGHT):
        return None
    return _box(title, [], width, height, deepen=False), body


def _title_and_text(found: list[_Found]) -> tuple[_Found, _Found | None] | None:
    """The title (the largest type, then the highest) and the text (the largest of the others by area)."""
    if not found:
        return None
    title = min(found, key=lambda shape: (-shape.look.size, shape.top, shape.left))
    others = [shape for shape in found if shape is not title]
    text = max(others, key=lambda shape: shape.width * shape.height, default=None)
    return title, text


def _box(shape: _Found, obstacles: list[Any], width: int, height: int, *, deepen: bool) -> Box:
    left, wide = shape.left, shape.width
    if not shape.wraps:
        left, wide = _widened(shape, width)
    tall = shape.height
    if deepen and shape.anchored_top:
        margin = max(_MARGIN, min(shape.left, Inches(1)))
        floor = height - margin
        for other in obstacles:
            other_left, other_top, other_width = _extent(other)
            if other is shape or other_top < shape.top + shape.height - _GAP:
                continue
            if other_left < left + wide and left < other_left + other_width:
                floor = min(floor, other_top - _GAP)
        tall = max(tall, floor - shape.top)
    return Box(left, shape.top, wide, tall, shape.look)


def _extent(shape: Any) -> tuple[int, int, int]:
    if isinstance(shape, _Found):
        return shape.left, shape.top, shape.width
    return int(shape.left), int(shape.top), int(shape.width)


def _widened(shape: _Found, width: int) -> tuple[int, int]:
    """A box that does not wrap, grown to the page's margin on the side its alignment leaves open."""
    right = shape.left + shape.width
    if shape.look.align == "ctr":
        centre = shape.left + shape.width // 2
        half = max(shape.width // 2, min(centre, width - centre) - _MARGIN)
        return centre - half, 2 * half
    if shape.look.align == "r":
        start = min(shape.left, max(_MARGIN, min(width - right, Inches(1))))
        return start, right - start
    end = max(right, width - max(_MARGIN, min(shape.left, Inches(1))))
    return shape.left, end - shape.left


def _drawn(layout: Any, width: int, height: int) -> list[Any]:
    """A layout's own logos and shapes a text should stop above: those smaller than a quarter of the page."""
    return [
        shape
        for shape in layout.shapes
        if not shape.is_placeholder
        and shape.left is not None
        and shape.width is not None
        and shape.height is not None
        and int(shape.width) * int(shape.height) < width * height // 4
    ]


# ───────────────────────────── reading a slide's text boxes ─────────────────────────────


def _found(shapes: Any, default: int) -> list[_Found]:
    return list(_walk(shapes, lambda x, y, cx, cy: (x, y, cx, cy), default))


def _walk(shapes: Any, place_: Transform, default: int) -> Iterator[_Found]:
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(shape.shapes, _within(shape, place_), default)
            continue
        if shape.is_placeholder or not shape.has_text_frame:
            continue
        if not any(character.isalpha() for character in shape.text_frame.text):
            continue  # a page number, a bullet, a blank box
        if None in (shape.left, shape.top, shape.width, shape.height):
            continue
        left, top, wide, tall = place_(int(shape.left), int(shape.top), int(shape.width), int(shape.height))
        body = shape.text_frame._txBody.find(f"{_A}bodyPr")
        if body is not None and body.get("vert", "horz") not in ("horz", ""):
            continue  # vertical text is no place for a slide's
        yield _Found(
            element=shape._element,
            left=left,
            top=top,
            width=wide,
            height=tall,
            look=_look(shape, default),
            wraps=body is None or body.get("wrap") != "none",
            anchored_top=body is None or body.get("anchor", "t") == "t",
        )


def _within(group: Any, outer: Transform) -> Transform:
    """A group's children are placed in its own coordinates: this maps them onto the page."""
    xfrm = group._element.find(f"{_P}grpSpPr/{_A}xfrm")
    off, ext = xfrm.find(f"{_A}off"), xfrm.find(f"{_A}ext")
    child_off, child_ext = xfrm.find(f"{_A}chOff"), xfrm.find(f"{_A}chExt")

    def number(element: Any, name: str, otherwise: int) -> int:
        return int(element.get(name)) if element is not None else otherwise

    x, y = number(off, "x", 0), number(off, "y", 0)
    cx, cy = number(ext, "cx", 1), number(ext, "cy", 1)
    chx, chy = number(child_off, "x", x), number(child_off, "y", y)
    chcx, chcy = number(child_ext, "cx", cx) or cx, number(child_ext, "cy", cy) or cy

    def place_(left: int, top: int, width: int, height: int) -> tuple[int, int, int, int]:
        return outer(
            x + (left - chx) * cx // chcx,
            y + (top - chy) * cy // chcy,
            width * cx // chcx,
            height * cy // chcy,
        )

    return place_


def _look(shape: Any, default: int) -> Look:
    body = shape.text_frame._txBody
    paragraph, run = _first_run(body)
    level = int(paragraph.find(f"{_A}pPr").get("lvl", "0")) if paragraph.find(f"{_A}pPr") is not None else 0
    candidates = [
        run.find(f"{_A}rPr") if run is not None else None,
        paragraph.find(f"{_A}pPr/{_A}defRPr"),
        body.find(f"{_A}lstStyle/{_A}lvl{level + 1}pPr/{_A}defRPr"),
        paragraph.find(f"{_A}endParaRPr"),
    ]
    size = next((int(c.get("sz")) // 100 for c in candidates if c is not None and c.get("sz")), default)
    properties = paragraph.find(f"{_A}pPr")
    list_style = body.find(f"{_A}lstStyle")
    return Look(
        size=max(size, 1),
        run=_copied_run(candidates[0]),
        list_style=_copied(list_style) if list_style is not None and len(list_style) else None,
        body=_copied_body(body.find(f"{_A}bodyPr")),
        align=properties.get("algn") if properties is not None else None,
    )


def _first_run(body: Any) -> tuple[Any, Any | None]:
    """The first paragraph with text and its first run with text, or the first paragraph."""
    paragraphs = body.findall(f"{_A}p")
    for paragraph in paragraphs:
        for run in paragraph.findall(f"{_A}r"):
            if (run.findtext(f"{_A}t") or "").strip():
                return paragraph, run
    return paragraphs[0], None


def _copied(element: Any) -> Any:
    """A copy made with the library's classes, so the writer's API works on it."""
    return parse_xml(etree.tostring(element))


def _copied_run(properties: Any | None) -> Any | None:
    if properties is None:
        return None
    copy = _copied(properties)
    for name in _DROPPED_ATTRIBUTES:
        copy.attrib.pop(name, None)
    for child in list(copy):
        local = etree.QName(child).localname
        names_another_part = any(key.startswith(_R) for element in child.iter() for key in element.attrib)
        if local in _DROPPED_CHILDREN or names_another_part:
            copy.remove(child)
    return copy


def _copied_body(properties: Any | None) -> Any | None:
    if properties is None:
        return None
    copy = _copied(properties)
    for child in list(copy):
        if etree.QName(child).localname in _AUTOFIT:
            copy.remove(child)
    copy.attrib.pop("rot", None)
    copy.set("wrap", "square")
    return copy


def _presentation_size(deck: Any) -> int:
    """The size a text box's text is set in when nothing on it says: the presentation's default, else 18."""
    found = deck.part._element.find(f"{_P}defaultTextStyle/{_A}lvl1pPr/{_A}defRPr")
    if found is not None and found.get("sz"):
        return int(found.get("sz")) // 100
    return _DEFAULT_SIZE


def dress(shape: Any, look: Look) -> None:
    """A new text box takes a box's insets, anchor and list style."""
    body = shape.text_frame._txBody
    for name, copy in (("bodyPr", look.body), ("lstStyle", look.list_style)):
        if copy is None:
            continue
        current = body.find(f"{_A}{name}")
        if current is not None:
            current.getparent().replace(current, _copied(copy))
        else:
            body.insert(0 if name == "bodyPr" else 1, _copied(copy))


def styled(run: Any, look: Look | None) -> None:
    """A new run takes a box's run properties, before the writer sets size, weight and face on them."""
    if look is None or look.run is None:
        return
    current = run._r.get_or_add_rPr()
    current.getparent().replace(current, _copied(look.run))


def aligned(paragraph: Any, look: Look | None) -> None:
    if look is not None and look.align:
        paragraph._p.get_or_add_pPr().set("algn", look.align)


def inches(value: int) -> float:
    return value / Inches(1)
