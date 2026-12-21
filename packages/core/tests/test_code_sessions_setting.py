"""The organisation's settings of code sessions (ADR 0344 §2, §4): what is unreadable opens nothing."""

from __future__ import annotations

import pytest
from tranibor_core.code_sessions_setting import (
    code_session_budget_usd_of,
    code_session_max_hours_of,
    code_sessions_enabled_of,
    code_sessions_of,
)


@pytest.mark.parametrize(
    ("stored", "expected"), [("on", True), ("off", False), (True, False), ("ON", False), (None, False)]
)
def test_only_on_opens_them(stored: object, expected: bool) -> None:
    assert code_sessions_enabled_of({"code_sessions": stored}) is expected
    assert code_sessions_of({"code_sessions": stored}) == ("on" if expected else "off")
    assert code_sessions_enabled_of(None) is False and code_sessions_enabled_of({}) is False


@pytest.mark.parametrize(
    ("stored", "expected"),
    [(7.5, 7.5), (500, 500.0), (0, 20.0), (-1, 20.0), (501, 20.0), ("9", 20.0), (True, 20.0), (None, 20.0)],
)
def test_the_budget_is_read_within_its_bounds(stored: object, expected: float) -> None:
    assert code_session_budget_usd_of({"code_session_budget_usd": stored}) == expected


@pytest.mark.parametrize(
    ("stored", "expected"), [(1, 1), (12, 12), (0, 8), (13, 8), (2.5, 8), (True, 8), (None, 8)]
)
def test_the_hours_are_read_within_their_bounds(stored: object, expected: int) -> None:
    assert code_session_max_hours_of({"code_session_max_hours": stored}) == expected
