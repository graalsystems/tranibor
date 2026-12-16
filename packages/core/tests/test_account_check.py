"""An account check's names, states and windows (ADR 0306)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from tranibor_core.account_check import (
    CHECK_MODELS,
    LOST,
    PROMPT_SECONDS,
    RUNNING,
    WAIT,
    check_run_id,
    merged_windows,
    parse_check_run_id,
    state_now,
)
from tranibor_core.subscription_usage import FURTHEST_RESET, PLAN_USAGE_EVENT

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)


def _line(**windows: tuple[float, timedelta]) -> dict[str, Any]:
    told = {
        name: {"used": used, "resets_at": (NOW + delta).isoformat()}
        for name, (used, delta) in windows.items()
    }
    return {"windows": told}


def test_a_check_s_run_id_is_read_back_and_no_other_is_one() -> None:
    assert parse_check_run_id(check_run_id("a1")) == "a1"
    for other in ("", "check-", "run-1", "session-1", "turn-c-1", "a-check-1"):
        assert parse_check_run_id(other) is None, other


def test_a_worker_waits_longer_than_the_cli_and_a_check_is_lost_after_the_worker() -> None:
    assert timedelta(seconds=PROMPT_SECONDS) < WAIT < LOST
    assert CHECK_MODELS == {"anthropic": "haiku"} and PLAN_USAGE_EVENT


@pytest.mark.parametrize(
    ("state", "age", "now"),
    [
        (RUNNING, timedelta(0), RUNNING),
        (RUNNING, LOST, "failed"),
        ("ok", LOST * 9, "ok"),
        ("limited", timedelta(0), "limited"),
        ("invented", timedelta(0), None),
        (None, timedelta(0), None),
    ],
)
def test_a_stored_check_reads_as_it_stands_now(state: str | None, age: timedelta, now: str | None) -> None:
    read = state_now(state, NOW - age, NOW)
    assert (read and read[0]) == now
    assert state_now(state, None, NOW) is None


def test_windows_are_merged_until_they_are_reset() -> None:
    stored = _line(five_hour=(0.9, timedelta(hours=-1)), seven_day=(0.4, timedelta(days=2)))
    merged = merged_windows(stored, [_line(seven_day_opus=(0.2, timedelta(days=3)))], NOW)
    assert merged is not None and set(merged["windows"]) == {"seven_day", "seven_day_opus"}
    assert merged["at"] == NOW.isoformat()


def test_nothing_told_or_a_reset_too_far_ahead_changes_nothing() -> None:
    assert merged_windows(None, [], NOW) is None
    assert merged_windows(None, [{}, "x"], NOW) is None
    assert merged_windows(None, [_line(seven_day=(0.4, FURTHEST_RESET + timedelta(days=1)))], NOW) is None
