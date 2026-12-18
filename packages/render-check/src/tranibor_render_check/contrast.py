# SPDX-License-Identifier: Apache-2.0
"""The contrast budget: WCAG 2.2 AA, on the colours a browser computed for each element that holds text.

The page reports, per element, its text colour, the background colours of it and of its ancestors up to the
first opaque one, its font size and weight (`probe.js`). The colours are laid over each other here, as the
browser composites them, and the ratio is WCAG's: 4.5:1 for normal text, 3:1 for large text (at least 24 px,
or 18.66 px in bold). An element over an image or a gradient is not judged: its background is not one colour.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

#: WCAG 2.2, success criterion 1.4.3 (AA).
NORMAL: Final = 4.5
LARGE: Final = 3.0
#: 18 pt and 14 pt bold, in CSS pixels.
LARGE_PX: Final = 24.0
LARGE_BOLD_PX: Final = 18.66
BOLD: Final = 700
#: What Chromium paints under a page that paints nothing, by the page's colour scheme.
WHITE: Final = (255.0, 255.0, 255.0, 1.0)
DARK_CANVAS: Final = (18.0, 18.0, 18.0, 1.0)

_RGB = re.compile(r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)")

Rgba = tuple[float, float, float, float]


def parse(colour: str) -> Rgba | None:
    """`rgb(…)` or `rgba(…)` as a browser computes it; None for anything else (a `color()` or `oklch()` value,
    which this check does not convert, and `transparent` is `rgba(0, 0, 0, 0)`)."""
    found = _RGB.fullmatch(colour.strip())
    if found is None:
        return None
    r, g, b, a = found.groups()
    alpha = 1.0
    if a is not None:
        alpha = float(a[:-1]) / 100 if a.endswith("%") else float(a)
    return float(r), float(g), float(b), max(0.0, min(1.0, alpha))


def over(top: Rgba, bottom: Rgba) -> Rgba:
    """`top` painted over an opaque `bottom`."""
    a = top[3]
    return (
        top[0] * a + bottom[0] * (1 - a),
        top[1] * a + bottom[1] * (1 - a),
        top[2] * a + bottom[2] * (1 - a),
        1.0,
    )


def _channel(value: float) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(colour: Rgba) -> float:
    """WCAG's relative luminance of an opaque colour."""
    return 0.2126 * _channel(colour[0]) + 0.7152 * _channel(colour[1]) + 0.0722 * _channel(colour[2])


def ratio(one: Rgba, other: Rgba) -> float:
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def required(size_px: float, weight: int) -> float:
    """The ratio the text needs: 3:1 when it is large, 4.5:1 otherwise."""
    large = size_px >= LARGE_PX or (size_px >= LARGE_BOLD_PX and weight >= BOLD)
    return LARGE if large else NORMAL


@dataclass(frozen=True)
class Sample:
    """One element's text as the page reported it (`probe.js`, `texts`)."""

    target: str
    text: str
    colour: str
    #: Its own background colour first, then its ancestors', up to the first opaque one.
    backgrounds: tuple[str, ...]
    size_px: float
    weight: int
    #: An image or a gradient lies under the text between it and the first opaque colour.
    over_image: bool = False


def measured(sample: Sample, canvas: Rgba) -> tuple[float, float] | None:
    """`(ratio, required)` of a sample, or None when it cannot be told (a colour this check does not read, an
    image under the text, an invisible text)."""
    if sample.over_image:
        return None
    text = parse(sample.colour)
    if text is None or text[3] == 0:
        return None
    ground = canvas
    for layer in reversed(sample.backgrounds):
        colour = parse(layer)
        if colour is None:
            return None
        ground = over(colour, ground)
    return ratio(over(text, ground), ground), required(sample.size_px, sample.weight)


__all__ = [
    "DARK_CANVAS",
    "LARGE",
    "NORMAL",
    "WHITE",
    "Sample",
    "measured",
    "over",
    "parse",
    "ratio",
    "required",
]
