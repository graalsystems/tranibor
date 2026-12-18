# SPDX-License-Identifier: Apache-2.0
"""Overlapping shapes on a slide, from the deck's own geometry (python-pptx).

Two shapes that carry content (text, a picture, a table or a chart) overlap when their boxes intersect by
more than a small tolerance: at least `SHARE` of the smaller box, and at least `EDGE` on each side of the
intersection. A shape that covers most of the slide is a background, as a designed template draws one
(ADR 0309 §4, S97-07), and is not judged. Rotation is ignored: a box is where python-pptx says it is.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Final

from .findings import Finding

#: The part of the smaller box the intersection must reach.
SHARE: Final = 0.05
#: 0.05 inch, in EMU: two boxes that touch along an edge do not overlap.
EDGE: Final = 45_720
#: A shape over this part of the slide is its background.
BACKGROUND: Final = 0.8


@dataclass(frozen=True)
class Box:
    name: str
    left: int
    top: int
    width: int
    height: int

    @property
    def area(self) -> int:
        return max(self.width, 0) * max(self.height, 0)


def intersection(a: Box, b: Box) -> tuple[int, int]:
    """The width and the height of what two boxes share; zero or less when they share nothing."""
    width = min(a.left + a.width, b.left + b.width) - max(a.left, b.left)
    height = min(a.top + a.height, b.top + b.height) - max(a.top, b.top)
    return width, height


def overlapping(boxes: list[Box]) -> list[tuple[Box, Box, float]]:
    """The pairs of boxes that overlap beyond the tolerance, with the share of the smaller box they cover."""
    found = []
    for a, b in combinations(boxes, 2):
        width, height = intersection(a, b)
        if width < EDGE or height < EDGE:
            continue
        smaller = min(a.area, b.area)
        share = (width * height) / smaller if smaller else 0.0
        if share >= SHARE:
            found.append((a, b, share))
    return found


def _carries_content(shape: Any) -> bool:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
        return True
    if getattr(shape, "has_table", False) or getattr(shape, "has_chart", False):
        return True
    return bool(shape.shape_type == MSO_SHAPE_TYPE.PICTURE)


def slide_boxes(data: bytes) -> list[list[Box]]:
    """For each slide, the boxes of the shapes that carry content, backgrounds left out."""
    from pptx import Presentation

    deck = Presentation(io.BytesIO(data))
    slide_area = int(deck.slide_width or 0) * int(deck.slide_height or 0)
    slides = []
    for slide in deck.slides:
        boxes = []
        for shape in slide.shapes:
            if None in (shape.left, shape.top, shape.width, shape.height) or not _carries_content(shape):
                continue
            box = Box(str(shape.name), int(shape.left), int(shape.top), int(shape.width), int(shape.height))
            if slide_area and box.area >= BACKGROUND * slide_area:
                continue
            boxes.append(box)
        slides.append(boxes)
    return slides


def findings(data: bytes) -> list[Finding]:
    """The overlaps of a deck, one finding per pair, slides counted from 1."""
    out = []
    for number, boxes in enumerate(slide_boxes(data), start=1):
        for a, b, share in overlapping(boxes):
            out.append(
                Finding(
                    kind="overlap",
                    message=f"On slide {number}, `{a.name}` and `{b.name}` overlap",
                    slide=number,
                    format="pptx",
                    target=f"{a.name} / {b.name}",
                    measured=round(share, 2),
                    expected=SHARE,
                )
            )
    return out


__all__ = ["BACKGROUND", "EDGE", "SHARE", "Box", "findings", "intersection", "overlapping", "slide_boxes"]
