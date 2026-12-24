# SPDX-License-Identifier: Apache-2.0
"""A window found too late is skipped, and said to be."""

from __future__ import annotations

from datetime import UTC, datetime

from tranibor_orchestrator.activities.schedules import last_missed, window_of


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute, tzinfo=UTC)


def test_the_latest_skipped_window_is_found() -> None:
    assert last_missed("0 6 * * *", _at(1, 6), _at(4, 9)) == _at(4, 6)
    assert last_missed("0 6 * * mon", _at(5, 6), _at(21, 9)) == _at(19, 6)
    assert last_missed("0 0 1 * *", datetime(2026, 9, 1, tzinfo=UTC), _at(3, 9)) == _at(1, 0)


def test_nothing_is_missed_when_the_last_window_was_served_or_can_still_open() -> None:
    assert last_missed("0 6 * * *", _at(4, 6), _at(4, 9)) is None
    # Twenty minutes late: the pass still opens it.
    assert last_missed("0 6 * * *", _at(3, 6), _at(4, 6, 20)) is None


def test_the_window_is_read_back_from_the_key() -> None:
    assert window_of("RESEARCH-weekly-20261019T0600Z") == _at(19, 6)
    assert window_of("something-else") is None
