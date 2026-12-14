"""The colour arithmetic of the budget, checked against known values (and the JavaScript digits)."""

from __future__ import annotations

import pytest
from tranibor_api import theme_color as c


def test_hex_round_trips_through_oklch() -> None:
    for value in ("#000000", "#ffffff", "#665edf", "#35d399", "#ff9f43"):
        assert c.to_hex_color(c.parse_color(value)) == value


def test_known_oklch_values() -> None:
    assert c.to_hex_color(c.parse_color("oklch(1 0 0)")) == "#ffffff"
    assert c.to_hex_color(c.parse_color("oklch(0 0 0)")) == "#000000"
    assert c.to_hex_color(c.parse_color("oklch(0.628 0.2577 29.23)")) == "#ff0000"


def test_a_mix_is_the_share_of_the_first_colour() -> None:
    white, black = c.parse_color("#ffffff"), c.parse_color("#000000")
    assert c.mix_oklab(white, black, 1) == white and c.mix_oklab(white, black, 0) == black
    middle = c.to_hex_color(c.mix_oklab(white, black, 0.5))
    assert middle == "#636363"  # OKLab midpoint of white and black, as CSS color-mix computes it


def test_a_mix_with_transparent_keeps_the_hue_of_the_opaque_colour() -> None:
    mixed = c.mix_oklab(c.parse_color("#ffffff"), c.TRANSPARENT, 0.14)
    assert mixed.alpha == pytest.approx(0.14) and c.to_hex_color(mixed) == "#ffffff"


@pytest.mark.parametrize(
    "bad", ["red", "#12", "oklch(2 0 0)", "oklch(0.5 -1 0)", "oklch(0.5 0.1)", "rgb(1,2,3)"]
)
def test_anything_else_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="invalid colour"):
        c.parse_color(bad)


def test_rounding_is_half_up_like_javascript() -> None:
    assert c.to_hex((0.5 / 255 * 1, 0.0, 0.0)) == "#010000"  # 0.5 rounds up, Python's round() gives 0


def test_gamut() -> None:
    assert c.is_in_srgb_gamut(c.parse_color("oklch(0.55 0.2 275)"))
    assert not c.is_in_srgb_gamut(c.parse_color("oklch(0.6 0.4 145)"))


def test_colour_vision_distance() -> None:
    red, green = c.hex_to_rgb("#ff0000"), c.hex_to_rgb("#00aa00")
    assert c.delta_e(red, green) > c.delta_e(red, green, "deuteranopia") > 0
    assert c.delta_e(red, red, "tritanopia") == 0
