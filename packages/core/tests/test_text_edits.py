# SPDX-License-Identifier: Apache-2.0
"""A text changed by passages found exactly once (ADR 0341 §2, S102-17; `edit_artifact`, S95-03)."""

from __future__ import annotations

import pytest
from tranibor_core.text_edits import (
    AMBIGUOUS,
    MISSING,
    Edit,
    EditRefusedError,
    apply_edits,
    found,
    read_edits,
    unified,
)


def test_edits_apply_in_order_each_to_what_the_ones_before_it_left() -> None:
    text = "total = a + b\nprint(total)\n"
    edits = [Edit("a + b", "a + c"), Edit("a + c", "(a + c) / 2"), Edit("print(total)\n", "")]
    assert apply_edits(text, edits) == "total = (a + c) / 2\n"


def test_a_missing_or_ambiguous_passage_is_refused_naming_its_index() -> None:
    with pytest.raises(EditRefusedError) as missing:
        apply_edits("x = 1\n", [Edit("x", "y"), Edit("x", "z")])
    assert (missing.value.index, missing.value.why) == (1, MISSING)
    with pytest.raises(EditRefusedError) as twice:
        apply_edits("x = x + 1\n", [Edit("x", "y")])
    assert (twice.value.index, twice.value.why) == (0, AMBIGUOUS)
    with pytest.raises(EditRefusedError) as overlapping:
        apply_edits("aaa", [Edit("aa", "b")])
    assert overlapping.value.why == AMBIGUOUS, "overlapping occurrences are two"
    assert (found("aaa", "aa"), found("a b a", "a"), found("abc", "d")) == (2, 2, 0)


def test_the_edits_are_read_as_given_or_refused() -> None:
    assert read_edits([{"old": "a", "new": ""}], most=2) == [Edit("a", "")]
    for value, said in (
        ([], "one edit at least"),
        ("a", "one edit at least"),
        ([{"old": "a", "new": "b"}] * 3, "at most 2 edits"),
        ([{"old": "", "new": "b"}], "edit 0"),
        ([{"old": "a", "new": "b"}, {"old": "a"}], "edit 1"),
        ([{"old": "a", "new": "b", "why": "x"}], "edit 0"),
        ([{"old": "a", "new": 3}], "edit 0"),
    ):
        with pytest.raises(ValueError, match=said):
            read_edits(value, most=2)


def test_the_diff_is_unified_and_cut_at_the_end_of_a_line() -> None:
    diff, cut = unified("a\nb\n", "a\nc\n", before_name="v1", after_name="v2", cap=1_000)
    assert (diff, cut) == ("--- v1\n+++ v2\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n", False)
    no_newline, _ = unified("a", "b", before_name="v1", after_name="v2", cap=1_000)
    assert no_newline.endswith("-a\n+b\n")
    long, cut = unified(
        "", "".join(f"line {n}\n" for n in range(200)), before_name="v1", after_name="v2", cap=100
    )
    assert cut is True and len(long) <= 100 and long.endswith("\n")
