# SPDX-License-Identifier: Apache-2.0
"""Of several open requests of one step, a person is shown the one the interpreter waits for (2026-12-19).

LEARNING-22 held two open `scope_change` requests of `t-implement`. The interpreter waits for the oldest
(`create_human_request` reuses it), the console showed the newest by default, and a decision on it would
have been dropped as stale: the work item would have waited on a request nobody was shown.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from tranibor_api.services.pending_requests import by_default
from tranibor_core import utcnow
from tranibor_core.dsl import load_template


def _row(name: str, transition: str, kind: str, minutes_ago: int) -> Any:
    return SimpleNamespace(
        id=name, transition_id=transition, kind=kind, requested_at=utcnow() - timedelta(minutes=minutes_ago)
    )


def test_of_two_open_requests_of_one_step_the_oldest_is_shown() -> None:
    workflow = load_template("default-simple")
    older = _row("older", "t-implement", "scope_change", 30)
    newer = _row("newer", "t-implement", "scope_change", 1)

    assert by_default(workflow, [newer, older]).id == "older"


def test_requests_of_different_steps_keep_the_newest_first() -> None:
    workflow = load_template("default-simple")
    older = _row("older", "t-implement", "scope_change", 30)
    newer = _row("newer", "t-review", "approval", 1)

    assert by_default(workflow, [newer, older]).id == "newer"


def test_no_open_request_shows_none() -> None:
    assert by_default(load_template("default-simple"), []) is None
