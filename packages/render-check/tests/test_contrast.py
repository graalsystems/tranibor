# SPDX-License-Identifier: Apache-2.0
"""The contrast budget is WCAG AA's, on the colours as the browser composites them (ADR 0309 §6)."""

from __future__ import annotations

import pytest
from tranibor_render_check import contrast
from tranibor_render_check.contrast import DARK_CANVAS, WHITE, Sample, measured


def _sample(
    colour: str, *backgrounds: str, size: float = 16, weight: int = 400, image: bool = False
) -> Sample:
    return Sample("p", "Opening hours", colour, tuple(backgrounds), size, weight, image)


def test_the_ratio_is_wcags() -> None:
    black, white = (0.0, 0.0, 0.0, 1.0), WHITE
    assert contrast.ratio(black, white) == pytest.approx(21.0)
    assert contrast.ratio(white, white) == pytest.approx(1.0)
    grey = contrast.parse("rgb(118, 118, 118)")
    assert grey is not None and contrast.ratio(grey, white) == pytest.approx(4.54, abs=0.01)


def test_large_text_needs_three_to_one_and_normal_text_four_and_a_half() -> None:
    assert contrast.required(16, 400) == 4.5
    assert contrast.required(24, 400) == 3.0
    assert contrast.required(18.66, 700) == 3.0
    assert contrast.required(18.66, 400) == 4.5


def test_a_faint_text_on_white_is_under_the_budget_and_a_dark_one_is_not() -> None:
    faint = measured(_sample("rgb(184, 184, 184)", "rgba(0, 0, 0, 0)", "rgb(255, 255, 255)"), WHITE)
    assert faint is not None and faint[0] == pytest.approx(1.98, abs=0.01) and faint[1] == 4.5
    dark = measured(_sample("rgb(33, 33, 33)", "rgb(255, 255, 255)"), WHITE)
    assert dark is not None and dark[0] > 4.5


def test_transparent_layers_are_composited_over_the_canvas_of_the_mode() -> None:
    on_dark = measured(_sample("rgb(40, 40, 40)", "rgba(0, 0, 0, 0)"), DARK_CANVAS)
    assert on_dark is not None and on_dark[0] < 1.5, "a dark text on the dark canvas"
    veiled = measured(_sample("rgb(255, 255, 255)", "rgba(255, 255, 255, 0.5)"), DARK_CANVAS)
    assert veiled is not None and veiled[0] < 4.5


def test_what_cannot_be_told_is_not_judged() -> None:
    assert measured(_sample("rgb(184, 184, 184)", image=True), WHITE) is None, "an image under the text"
    assert measured(_sample("oklch(0.7 0.1 250)"), WHITE) is None, "a colour this check does not read"
    assert measured(_sample("rgba(0, 0, 0, 0)"), WHITE) is None, "an invisible text"
    assert contrast.parse("rgba(10, 20, 30, 50%)") == (10.0, 20.0, 30.0, 0.5)
