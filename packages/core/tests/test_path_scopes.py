# SPDX-License-Identifier: Apache-2.0
"""ADR 0390 §1: two write scopes meet when one path could be written under both, read as the scope gate
reads them (`gates.matches_any`)."""

from __future__ import annotations

import itertools

import pytest
from tranibor_core import matches_any
from tranibor_core.path_scopes import patterns_meet, shared_patterns, tells_nothing


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("src/a.py", "src/a.py"),
        ("src/**", "src/a/b.py"),
        ("src/**", "src"),  # `x/**` covers `x`, as the gate reads it
        ("src/**", "src/api/**"),
        ("apps/*/tests/**", "apps/api/tests/test_a.py"),
        ("src/*.py", "src/a/b.py"),  # `*` crosses `/`, as the gate reads it
        ("**/routes.py", "apps/api/**"),
        ("docs/?.md", "docs/a.md"),
        ("docs/[ab].md", "docs/a.md"),
        ("docs/[]a].md", "docs/].md"),
        ("a*c", "ab*"),
    ],
)
def test_scopes_that_share_a_path_meet(left: str, right: str) -> None:
    assert patterns_meet(left, right)
    assert patterns_meet(right, left)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("src/a.py", "src/b.py"),
        ("src/**", "docs/**"),
        ("src/**", "srcs/a.py"),
        ("src/*.py", "src/*.ts"),
        ("apps/api/**", "apps/web/**"),
        ("docs/?.md", "docs/ab.md"),
        ("", "a"),
    ],
)
def test_scopes_that_share_no_path_do_not(left: str, right: str) -> None:
    assert not patterns_meet(left, right)
    assert not patterns_meet(right, left)


def test_a_path_the_gate_accepts_in_both_scopes_is_always_a_meeting() -> None:
    """The comparison never misses what the scope gate would let two work items write."""
    paths = ["src", "src/a.py", "src/a/b.py", "src/a/b.ts", "docs/a.md", "docs/a/b.md", "a.md", "src/a"]
    patterns = [
        "src/**", "src/*", "src/a/**", "**/*.py", "*.md", "docs/**", "docs/*.md", "src/?.py", "src/[ab].py",
        "src/a.py", "*", "src/a*", "**/b.*", "s**",
    ]  # fmt: skip
    seen = 0
    for left, right in itertools.product(patterns, repeat=2):
        if any(matches_any(path, [left]) and matches_any(path, [right]) for path in paths):
            seen += 1
            assert patterns_meet(left, right), (left, right)
    assert seen > 50


def test_the_shared_patterns_are_the_other_scope_s_in_its_order() -> None:
    mine = ["src/api/**", "docs/usage.md"]
    theirs = ["docs/**", "web/**", "src/api/routes.py", "docs/**"]
    assert shared_patterns(mine, theirs) == ["docs/**", "src/api/routes.py"]


@pytest.mark.parametrize("scope", [None, [], ["**"], ["src/a.py", "**"], ["**/*"], ["*"]])
def test_an_absent_scope_or_one_that_covers_everything_tells_nothing(scope: list[str] | None) -> None:
    assert tells_nothing(scope)


def test_a_scope_that_names_a_part_of_the_repository_tells_something() -> None:
    assert not tells_nothing(["src/**"])


def test_a_long_pattern_full_of_stars_is_compared_quickly() -> None:
    """The patterns come from an agent's answer: no pair makes the comparison explode."""
    assert not patterns_meet("a*" * 200 + "b", "a*" * 200 + "c")
