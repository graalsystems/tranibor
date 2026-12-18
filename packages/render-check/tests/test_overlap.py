# SPDX-License-Identifier: Apache-2.0
"""Overlapping shapes on a slide, from the deck's own geometry (ADR 0309 §6)."""

from __future__ import annotations

from tranibor_render_check import overlap
from tranibor_render_check.overlap import EDGE, Box

from ._checker import deck


def test_two_boxes_that_overlap_are_one_finding_and_the_background_is_left_out() -> None:
    (found,) = overlap.findings(deck(overlap=True))
    assert (found.kind, found.slide, found.format, found.target) == ("overlap", 1, "pptx", "Title / Body")
    assert found.measured is not None and found.measured > 0.05
    assert "slide 1" in found.message


def test_a_slide_whose_boxes_stand_apart_has_no_overlap() -> None:
    assert overlap.findings(deck(overlap=False)) == []
    assert overlap.findings(deck(overlap=False, background=False)) == []


def test_boxes_that_touch_or_barely_meet_are_within_the_tolerance() -> None:
    a = Box("a", 0, 0, 1_000_000, 1_000_000)
    touching = Box("b", 1_000_000, 0, 1_000_000, 1_000_000)
    sliver = Box("c", 1_000_000 - EDGE // 2, 0, 1_000_000, 1_000_000)
    deep = Box("d", 500_000, 500_000, 1_000_000, 1_000_000)
    assert overlap.overlapping([a, touching]) == []
    assert overlap.overlapping([a, sliver]) == []
    ((first, second, share),) = overlap.overlapping([a, deep])
    assert (first.name, second.name) == ("a", "d") and share == 0.25
