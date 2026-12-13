# SPDX-License-Identifier: Apache-2.0
"""Colour arithmetic of the theme budget: OKLCH to sRGB, OKLab mixing, WCAG contrast, colour blindness.

A port of `@graalsystems/tokens/color` (the graal design system), line for line: the matrices are
Bjorn Ottosson's OKLab (adopted by CSS Color 4) and Machado, Oliveira and Fernandes (2009) at severity 1,
so both implementations reach the same digits and `tests/test_theme_conformance.py` can ask for the
same verdicts. Pure functions, no dependency, no I/O.

Two places differ from the obvious Python spelling on purpose: rounding to a channel is "half up" like
JavaScript's `Math.round` (Python's `round` is banker's rounding), and the regular expressions are ASCII.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal

Rgb = tuple[float, float, float]
Vision = Literal["normal", "deuteranopia", "protanopia", "tritanopia"]

#: A chroma below this is achromatic (hue 0).
_ACHROMATIC = 1e-6

_HEX = re.compile(r"^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$", re.ASCII)
_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?"
_OKLCH = re.compile(
    rf"^oklch\(\s*({_NUMBER})(%?)\s+({_NUMBER})\s+({_NUMBER})(?:deg)?\s*(?:/\s*({_NUMBER})(%?)\s*)?\)$",
    re.ASCII,
)


@dataclass(frozen=True)
class Oklch:
    """A colour in OKLCH: lightness 0..1, chroma >= 0, hue in degrees, opacity 0..1."""

    l: float  # noqa: E741 - the name of the channel
    c: float
    h: float
    alpha: float = 1.0


TRANSPARENT = Oklch(0.0, 0.0, 0.0, 0.0)


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


def srgb_channel_to_linear(value: float) -> float:
    """Gamma-encoded sRGB channel to linear light (threshold 0.04045), the input clamped to [0, 1]."""
    channel = _clamp01(value)
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def _linear_channel_to_srgb(value: float) -> float:
    """Linear light to gamma-encoded sRGB: sign-preserving and NOT clamped (out of gamut stays visible)."""
    sign = -1.0 if value < 0 else 1.0
    magnitude = abs(value)
    return sign * (12.92 * magnitude if magnitude <= 0.0031308 else 1.055 * magnitude ** (1 / 2.4) - 0.055)


def srgb_to_oklab(rgb: Rgb) -> tuple[float, float, float]:
    red, green, blue = (srgb_channel_to_linear(v) for v in rgb)
    long = math.cbrt(0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue)
    medium = math.cbrt(0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue)
    short = math.cbrt(0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue)
    return (
        0.2104542553 * long + 0.793617785 * medium - 0.0040720468 * short,
        1.9779984951 * long - 2.428592205 * medium + 0.4505937099 * short,
        0.0259040371 * long + 0.7827717662 * medium - 0.808675766 * short,
    )


def _lab_to_oklch(lightness: float, a: float, b: float, alpha: float) -> Oklch:
    chroma = math.hypot(a, b)
    if chroma < _ACHROMATIC:
        return Oklch(lightness, 0.0, 0.0, alpha)
    return Oklch(lightness, chroma, (math.degrees(math.atan2(b, a)) + 360) % 360, alpha)


def _oklch_to_lab(color: Oklch) -> tuple[float, float, float]:
    radians = math.radians(color.h)
    return (color.l, color.c * math.cos(radians), color.c * math.sin(radians))


def parse_color(value: str) -> Oklch:
    """`#rgb|#rgba|#rrggbb|#rrggbbaa|oklch(L C H [/ A])` and nothing else; `ValueError` otherwise."""
    text = value.strip().lower()
    hex_match = _HEX.match(text)
    if hex_match:
        digits = hex_match.group(1)
        if len(digits) <= 4:
            digits = "".join(d + d for d in digits)

        def channel(index: int) -> float:
            return int(digits[index * 2 : index * 2 + 2], 16) / 255

        alpha = channel(3) if len(digits) == 8 else 1.0
        return _lab_to_oklch(*srgb_to_oklab((channel(0), channel(1), channel(2))), alpha)
    match = _OKLCH.match(text)
    if match:
        lightness = float(match.group(1)) / (100 if match.group(2) else 1)
        chroma = float(match.group(3))
        hue = float(match.group(4))
        alpha = 1.0 if match.group(5) is None else float(match.group(5)) / (100 if match.group(6) else 1)
        values = (lightness, chroma, hue, alpha)
        if not all(math.isfinite(v) for v in values) or not (
            0 <= lightness <= 1 and chroma >= 0 and 0 <= alpha <= 1
        ):
            raise ValueError(f"invalid colour: {value!r}")
        return Oklch(lightness, chroma, hue % 360 if not 0 <= hue < 360 else hue, alpha)
    raise ValueError(f"invalid colour: {value!r}")


def oklch_to_srgb(color: Oklch) -> Rgb:
    """Gamma-encoded sRGB, NOT clamped."""
    lightness, a, b = _oklch_to_lab(color)
    long = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    medium = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    short = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3
    return (
        _linear_channel_to_srgb(4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short),
        _linear_channel_to_srgb(-1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short),
        _linear_channel_to_srgb(-0.0041960863 * long - 0.7034186147 * medium + 1.707614701 * short),
    )


def is_in_srgb_gamut(color: Oklch, epsilon: float = 0.0005) -> bool:
    return all(-epsilon <= v <= 1 + epsilon for v in oklch_to_srgb(color))


def mix_oklab(first: Oklch, second: Oklch, share: float) -> Oklch:
    """`color-mix(in oklab, first share%, second)`; `share` is the part of the FIRST colour, in [0, 1]."""
    if not 0 <= share <= 1:
        raise ValueError(f"mix share must be in [0, 1], got {share}")
    if share == 1:
        return first
    if share == 0:
        return second
    l1, a1, b1 = _oklch_to_lab(first)
    l2, a2, b2 = _oklch_to_lab(second)
    rest = 1 - share
    if first.alpha == 1 and second.alpha == 1:
        return _lab_to_oklch(l1 * share + l2 * rest, a1 * share + a2 * rest, b1 * share + b2 * rest, 1.0)
    # Premultiplied alpha, as CSS Color 4 interpolates.
    weight_a = first.alpha * share
    weight_b = second.alpha * rest
    alpha = weight_a + weight_b
    if alpha == 0:
        return TRANSPARENT
    return _lab_to_oklch(
        (l1 * weight_a + l2 * weight_b) / alpha,
        (a1 * weight_a + a2 * weight_b) / alpha,
        (b1 * weight_a + b2 * weight_b) / alpha,
        alpha,
    )


def to_hex(rgb: Rgb) -> str:
    """Lower-case `#rrggbb`, each channel clamped then rounded half up (JavaScript's `Math.round`)."""
    return "#" + "".join(f"{math.floor(_clamp01(v) * 255 + 0.5):02x}" for v in rgb)


def hex_to_rgb(value: str) -> Rgb:
    return (int(value[1:3], 16) / 255, int(value[3:5], 16) / 255, int(value[5:7], 16) / 255)


def to_hex_color(color: Oklch) -> str:
    """The displayable `#rrggbb` of a colour (clamped to the sRGB gamut)."""
    return to_hex(oklch_to_srgb(color))


def relative_luminance(rgb: Rgb) -> float:
    red, green, blue = (srgb_channel_to_linear(v) for v in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first: Rgb, second: Rgb) -> float:
    la = relative_luminance(first)
    lb = relative_luminance(second)
    light, dark = (la, lb) if la > lb else (lb, la)
    return (light + 0.05) / (dark + 0.05)


_Matrix = tuple[Rgb, Rgb, Rgb]

#: Machado, Oliveira and Fernandes (2009), severity 1.0, applied in linear sRGB.
_MACHADO_2009: dict[str, _Matrix] = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.01182, 0.04294, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.3039),
    ),
}


def _linear_to_srgb_clamped(rgb: Rgb) -> Rgb:
    def one(value: float) -> float:
        channel = _clamp01(value)
        return 12.92 * channel if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055

    return (one(rgb[0]), one(rgb[1]), one(rgb[2]))


def simulate_cvd(rgb: Rgb, vision: Vision) -> Rgb:
    if vision == "normal":
        return (_clamp01(rgb[0]), _clamp01(rgb[1]), _clamp01(rgb[2]))
    red, green, blue = (srgb_channel_to_linear(v) for v in rgb)
    matrix = _MACHADO_2009[vision]
    return _linear_to_srgb_clamped(
        (
            matrix[0][0] * red + matrix[0][1] * green + matrix[0][2] * blue,
            matrix[1][0] * red + matrix[1][1] * green + matrix[1][2] * blue,
            matrix[2][0] * red + matrix[2][1] * green + matrix[2][2] * blue,
        )
    )


def delta_e(first: Rgb, second: Rgb, vision: Vision = "normal") -> float:
    """Euclidean OKLab distance times 100, after simulating the vision on both colours."""
    l1, a1, b1 = srgb_to_oklab(simulate_cvd(first, vision))
    l2, a2, b2 = srgb_to_oklab(simulate_cvd(second, vision))
    return 100 * math.hypot(l1 - l2, a1 - a2, b1 - b2)
