"""What a subscription run used is read from its vendor's CLI (S89-94, ADR 0304).

The pure half: the tokens of each turn out of a running total, how full the plan's windows are, and what is
read back of the two journal lines. What a CLI or a runner writes is data: anything that is not a bounded
number is dropped, never raised. `SAID` is what the pinned CLI sent on 2026-12-15 for one real answer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from tranibor_core.lent_choice import REST, LentChoice
from tranibor_core.subscription_stop import SUBSCRIPTION_LIMIT, SUBSCRIPTION_LOGIN_REQUIRED
from tranibor_core.subscription_usage import (
    MAX_COUNT,
    TurnTally,
    WindowUse,
    fullest,
    plan_usage,
    requests_used,
    tokens_used,
    turn_requests,
    windows_of,
)

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
RESET = datetime(2026, 12, 18, 20, tzinfo=UTC)
SAID: dict[str, Any] = {
    "status": "allowed",
    "resetsAt": 1797624000,
    "rateLimitType": "seven_day",
    "unifiedWindows": {"seven_day": {"utilization": 0.45, "resetsAt": 1797624000}},
}


def _usage(plain: int = 0, out: int = 0, read: int = 0, written: int = 0) -> dict[str, int]:
    """One model's row of the CLI's `modelUsage`."""
    return {
        "inputTokens": plain,
        "outputTokens": out,
        "cacheReadInputTokens": read,
        "cacheCreationInputTokens": written,
    }


def _counted(tokens_in: int, out: int, cached: int = 0, written: int = 0) -> dict[str, int]:
    return {
        "tokens_in": tokens_in,
        "tokens_out": out,
        "tokens_cached": cached,
        "tokens_cache_write": written,
    }


# ───────────────────────── the tokens of each turn ─────────────────────────


def test_each_turn_counts_what_it_added_to_the_session_s_total() -> None:
    tally = TurnTally()
    assert tally.turn({"modelUsage": {"sonnet": _usage(10, 5, 100, 20)}}) == {
        "sonnet": _counted(130, 5, 100, 20)
    }, "the tokens in hold the cache's reads and writes, as the gateway's do"
    second = {"sonnet": _usage(12, 9, 250, 20), "haiku": _usage(40, 2)}
    assert tally.turn({"modelUsage": second}) == {
        "sonnet": _counted(152, 4, 150, 0),
        "haiku": _counted(40, 2),
    }
    assert tally.turn({"modelUsage": second}) == {}, "a turn that called no model adds no line"


def test_a_reloaded_conversation_s_earlier_turns_are_not_counted_again() -> None:
    """The total a transcript kept holds the turns of the run before: the first reading is a reference, and
    that turn counts what the CLI says of the turn itself."""
    tally = TurnTally()
    tally.reloaded = True
    first = {
        "modelUsage": {"sonnet": _usage(1000, 500, 9000, 0)},
        "usage": {"input_tokens": 3, "output_tokens": 7, "cache_read_input_tokens": 20},
    }
    assert tally.turn(first) == {"sonnet": _counted(23, 7, 20)}
    assert tally.turn({"modelUsage": {"sonnet": _usage(1001, 502, 9000, 0)}}) == {"sonnet": _counted(1, 2)}


def test_a_total_that_went_down_started_again() -> None:
    tally = TurnTally()
    tally.turn({"modelUsage": {"sonnet": _usage(100, 50)}})
    assert tally.turn({"modelUsage": {"sonnet": _usage(8, 3)}}) == {"sonnet": _counted(8, 3)}


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"modelUsage": None},
        {"modelUsage": ["sonnet"]},
        {"modelUsage": {"sonnet": None}},
        {"modelUsage": {"sonnet": {"inputTokens": "12", "outputTokens": -4, "cacheReadInputTokens": True}}},
        {"modelUsage": {"sonnet": {"inputTokens": float("nan"), "outputTokens": 10**12}}},
    ],
)
def test_a_total_that_says_nothing_readable_counts_nothing(result: dict[str, Any]) -> None:
    assert TurnTally().turn(result) == {}


def test_a_run_s_tokens_are_its_lines_summed_and_unknown_without_any() -> None:
    lines = [
        {"models": {"sonnet": _counted(130, 5, 100, 20), "haiku": _counted(40, 2)}},
        {"models": {"sonnet": _counted(10, 1)}},
        None,
        {"models": "sonnet"},
        {"models": {"forged": {"tokens_in": -5, "tokens_out": "9"}, "worse": 3}},
    ]
    assert tokens_used(lines) == _counted(180, 8, 100, 20)
    assert tokens_used([]) is None and tokens_used([{"note": "x"}]) is None, "unknown, never zero"
    huge = {"models": {"a": _counted(MAX_COUNT, 0), "b": _counted(MAX_COUNT, 0)}}
    assert tokens_used([huge]) == _counted(MAX_COUNT, 0), "what the ledger's column holds, at most"


def test_a_line_that_says_its_round_trips_only_says_no_token() -> None:
    assert tokens_used([{"models": {}, "requests": 3}]) is None


@pytest.mark.parametrize(
    ("said", "read"),
    [(5, 5), (0, 0), (None, None), ("5", None), (True, None), (-1, None), (2.5, None), (MAX_COUNT + 1, None)],
)
def test_a_turn_s_round_trips_are_the_cli_s_num_turns_when_readable(said: Any, read: int | None) -> None:
    """ADR 0326: the CLI counts a turn's round trips (`num_turns`); a subscription run has no gateway to."""
    assert turn_requests({"type": "result", "num_turns": said}) == read


def test_a_run_s_round_trips_are_its_lines_summed_and_unknown_without_any() -> None:
    lines = [{"models": {}, "requests": 5}, {"models": {"s": _counted(1, 1)}}, {"requests": "9"}, None]
    assert requests_used([*lines, {"models": {}, "requests": 32}]) == 37
    assert requests_used(lines[1:]) is None, "no line says it: unknown, never zero"
    assert requests_used([{"requests": MAX_COUNT}, {"requests": 4}]) == MAX_COUNT


# ───────────────────────── how full the plan is ─────────────────────────


def test_the_plan_s_windows_are_read_from_a_real_answer() -> None:
    line = {"windows": plan_usage(SAID)}
    assert line == {"windows": {"seven_day": {"used": 0.45, "resets_at": RESET.isoformat()}}}
    assert windows_of(line) == {"seven_day": WindowUse(0.45, RESET)}


def test_a_refusal_s_window_is_full_when_its_share_is_not_given() -> None:
    refused = {"status": "rejected", "rateLimitType": "five_hour", "resetsAt": RESET.timestamp()}
    assert windows_of({"windows": plan_usage(refused)}) == {"five_hour": WindowUse(1.0, RESET)}
    allowed = {**refused, "status": "allowed"}
    assert plan_usage(allowed) == {}, "a window whose share nobody gave is unknown"


@pytest.mark.parametrize(
    "window",
    [
        None,
        [0.4, 1],
        {"utilization": 0.4},
        {"utilization": "0.4", "resetsAt": 1797624000},
        {"utilization": True, "resetsAt": 1797624000},
        {"utilization": -0.1, "resetsAt": 1797624000},
        {"utilization": float("nan"), "resetsAt": 1797624000},
        {"utilization": 1e9, "resetsAt": 1797624000},
        {"utilization": 0.4, "resetsAt": 0},
        {"utilization": 0.4, "resetsAt": 1e30},
        {"utilization": 0.4, "resetsAt": float("nan")},
        {"utilization": 0.4, "resetsAt": "soon"},
    ],
)
def test_a_window_that_is_not_two_bounded_numbers_is_dropped(window: Any) -> None:
    assert plan_usage({"unifiedWindows": {"seven_day": window}}) == {}


def test_only_the_windows_the_platform_names_are_kept() -> None:
    told = {"unifiedWindows": {"a_day": SAID["unifiedWindows"]["seven_day"]}, "rateLimitType": "overage"}
    assert plan_usage(told) == {} and plan_usage("allowed") == {} and plan_usage({}) == {}
    assert windows_of({"windows": {"a_day": {"used": 0.4, "resets_at": RESET.isoformat()}}}) == {}
    assert windows_of(None) == {} and windows_of({"windows": []}) == {}


def test_a_window_that_was_reset_is_empty() -> None:
    windows = {
        "five_hour": WindowUse(0.9, NOW - timedelta(minutes=1)),
        "seven_day": WindowUse(0.3, RESET),
    }
    assert windows["five_hour"].now_used(NOW) == 0 and windows["seven_day"].now_used(NOW) == 0.3
    assert fullest(windows, NOW) == windows["seven_day"]
    assert fullest(windows, RESET) is None


# ───────────────────────── what is kept for its person, and after a limit ─────────────────────────


def _choice(used: float, *, resets_at: datetime = RESET, **choice: Any) -> LentChoice:
    return LentChoice(windows={"seven_day": WindowUse(used, resets_at)}, **choice)


@pytest.mark.parametrize(("used", "kept"), [(0.79, False), (0.8, True), (1.0, True)])
def test_the_reserve_begins_where_its_person_set_it(used: float, kept: bool) -> None:
    choice = _choice(used, reserve_percent=20)
    assert (choice.reserved(NOW) is not None) is kept
    assert choice.reserved(RESET) is None, "until the window is reset"


def test_nothing_is_reserved_unless_its_person_asked_or_when_nothing_is_known() -> None:
    assert _choice(1.0).reserved(NOW) is None
    assert LentChoice(reserve_percent=50).reserved(NOW) is None


def test_an_account_at_its_limit_rests_until_the_full_window_is_reset() -> None:
    stop: dict[str, Any] = {
        "on_stop": "organisation",
        "stopped_reason": SUBSCRIPTION_LIMIT,
        "stopped_at": NOW,
    }
    full = _choice(1.0, **stop)
    assert full.resting(NOW + timedelta(days=2)) and not full.resting(RESET)
    unknown = _choice(0.6, **stop)
    assert unknown.resting(NOW + REST - timedelta(seconds=1)) and not unknown.resting(NOW + REST), (
        "no window is known to be full: the fixed rest"
    )
    assert not _choice(1.0, **{**stop, "on_stop": "ask"}).resting(NOW), "its person asked to be asked"
    signed_out = {**stop, "stopped_reason": SUBSCRIPTION_LOGIN_REQUIRED}
    assert _choice(0.0, **signed_out).resting(RESET + timedelta(days=30))
