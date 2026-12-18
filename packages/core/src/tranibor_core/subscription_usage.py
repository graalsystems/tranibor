# SPDX-License-Identifier: Apache-2.0
"""What the vendor's CLI says a subscription run used: tokens, and how full its person's plan is (ADR 0304).

No gateway counts the calls of a run on its person's own subscription, so the CLI is asked: it totals the
tokens of each turn by model, and it relays what the vendor says of the plan's usage windows with each answer.
The runner reads both, writes two lines in the run's journal, numbers only (`MODEL_USAGE_EVENT`,
`PLAN_USAGE_EVENT`), and the platform reads those lines. Both sides go through this module: what a CLI, or a
runner on a person's machine, writes is data, and only bounded numbers come out of it.

The plan's windows are in a field the vendor calls internal (`unifiedWindows`, read from the pinned CLI and
seen in a real answer on 2026-12-15): a release that drops it leaves the plan's usage unknown, nothing else.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

#: One line per turn: the tokens it used, by model (`{"models": {id: counters}}`).
MODEL_USAGE_EVENT: Final = "model.usage"
#: What the vendor said of the plan (`{"windows": {name: {"used", "resets_at"}}}`).
PLAN_USAGE_EVENT: Final = "subscription.usage"

#: The plan's windows this platform names: five hours, a week, and a week of one model family.
WINDOWS: Final[tuple[str, ...]] = ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet")

#: The furthest reset kept: the longest window is a week. One said to end later would put an account aside,
#: for its person's reserve, long after the plan was whole again.
FURTHEST_RESET: Final = timedelta(days=8)

#: A run's token counters, as the ledger counts them: `tokens_in` holds the cache's reads and writes.
COUNTERS: Final[tuple[str, ...]] = ("tokens_in", "tokens_out", "tokens_cached", "tokens_cache_write")
#: The most a counter holds, a line's and a run's: what the ledger's columns do.
MAX_COUNT: Final = 2**31 - 1
#: The most models one line names.
MAX_MODELS: Final = 20


@dataclass(frozen=True, slots=True)
class WindowUse:
    """How full one of the plan's windows was when the vendor last said so."""

    #: 0 to 1; above 1 when the vendor lets the plan go past it.
    used: float
    resets_at: datetime

    def now_used(self, now: datetime) -> float:
        """Nothing of it is used once it was reset."""
        return self.used if now < self.resets_at else 0.0


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= MAX_COUNT:
        return 0
    return int(value)


def _counters(tally: Any, names: Mapping[str, str]) -> dict[str, int]:
    held = tally if isinstance(tally, dict) else {}
    plain, out, read, written = (_count(held.get(names[k])) for k in ("plain", "out", "read", "written"))
    return {
        "tokens_in": plain + read + written,
        "tokens_out": out,
        "tokens_cached": read,
        "tokens_cache_write": written,
    }


#: The CLI's running total of a session, by model (`modelUsage`).
_BY_MODEL: Final = {
    "plain": "inputTokens",
    "out": "outputTokens",
    "read": "cacheReadInputTokens",
    "written": "cacheCreationInputTokens",
}
#: The CLI's count of one turn, its main agent's only (`usage`).
_OF_THE_TURN: Final = {
    "plain": "input_tokens",
    "out": "output_tokens",
    "read": "cache_read_input_tokens",
    "written": "cache_creation_input_tokens",
}


class TurnTally:
    """The tokens each turn added, out of the running total the CLI gives at its end.

    A session opened here starts from nothing. One that was reloaded continues the total its transcript kept,
    earlier turns included: its first reading is only a reference, and that turn counts what the CLI says of
    the turn itself, its main agent's calls. A total that went down started again from nothing."""

    def __init__(self) -> None:
        self.reloaded = False
        self._last: dict[str, dict[str, int]] | None = None

    def turn(self, result: Mapping[str, Any]) -> dict[str, dict[str, int]]:
        """What the turn that ended with `result` (the CLI's message) used, by model; empty for nothing."""
        usage = result.get("modelUsage")
        rows = list(usage.items())[:MAX_MODELS] if isinstance(usage, dict) else []
        total = {str(model)[:200]: _counters(tally, _BY_MODEL) for model, tally in rows}
        before, self._last = self._last, total
        if before is None and self.reloaded:
            model = next(iter(total)) if len(total) == 1 else "unknown"
            return _kept({model: _counters(result.get("usage"), _OF_THE_TURN)})
        return _kept({model: _since(tally, (before or {}).get(model)) for model, tally in total.items()})


def _since(total: dict[str, int], before: dict[str, int] | None) -> dict[str, int]:
    if before is None:
        return total
    added = {name: total[name] - before[name] for name in COUNTERS}
    return total if any(count < 0 for count in added.values()) else added


def _kept(models: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    return {model: tally for model, tally in models.items() if any(tally.values())}


def turn_requests(result: Mapping[str, Any]) -> int | None:
    """The model round trips of the turn that ended with `result` (the CLI's message), as the CLI counts them
    (`num_turns`: "model round-trips within one turn"); None when it says nothing readable."""
    value = result.get("num_turns")
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNT:
        return None
    return value


def requests_used(payloads: Iterable[Any]) -> int | None:
    """A run's model round trips, from the `requests` of its `MODEL_USAGE_EVENT` lines (ADR 0326); None when
    none of its lines says it: unknown, not zero. A line that does not say it counts for nothing."""
    total: int | None = None
    for payload in payloads:
        said = payload.get("requests") if isinstance(payload, dict) else None
        if isinstance(said, bool) or not isinstance(said, int) or not 0 <= said <= MAX_COUNT:
            continue
        total = min((total or 0) + said, MAX_COUNT)
    return total


def tokens_used(payloads: Iterable[Any]) -> dict[str, int] | None:
    """What a run used, all models and turns, from its `MODEL_USAGE_EVENT` lines; None when it has none: its
    use is then unknown, not zero."""
    total: dict[str, int] | None = None
    for payload in payloads:
        models = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(models, dict) or not models:  # a line that says its round trips only says no token
            continue
        total = total or dict.fromkeys(COUNTERS, 0)
        for tally in list(models.values())[:MAX_MODELS]:
            held = tally if isinstance(tally, dict) else {}
            for name in COUNTERS:
                total[name] = min(total[name] + _count(held.get(name)), MAX_COUNT)
    return total


def _moment(value: Any) -> datetime | None:
    """A reset time, the CLI's epoch seconds or a line's ISO text."""
    try:
        if isinstance(value, str):
            read = datetime.fromisoformat(value)
            return read if read.tzinfo is not None else read.replace(tzinfo=UTC)
        if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
            return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError):
        return None
    return None


def _share(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 100:
        return None
    return round(float(value), 4)


def plan_usage(info: Any) -> dict[str, dict[str, Any]]:
    """The windows a CLI's `rate_limit_info` tells, as a `PLAN_USAGE_EVENT` line holds them: the per-window
    field, else the one window the answer names, full when it was refused. Empty when it tells none."""
    if not isinstance(info, dict):
        return {}
    told = info.get("unifiedWindows")
    rows = dict(told) if isinstance(told, dict) else {}
    named = info.get("rateLimitType")
    if isinstance(named, str) and named not in rows:
        full = 1.0 if info.get("status") == "rejected" else None
        rows[named] = {"utilization": info.get("utilization", full), "resetsAt": info.get("resetsAt")}
    windows: dict[str, dict[str, Any]] = {}
    for name in WINDOWS:
        row = rows.get(name)
        if not isinstance(row, dict):
            continue
        used, resets_at = _share(row.get("utilization")), _moment(row.get("resetsAt"))
        if used is not None and resets_at is not None:
            windows[name] = {"used": used, "resets_at": resets_at.isoformat()}
    return windows


def windows_of(stored: Any) -> dict[str, WindowUse]:
    """The windows of a `PLAN_USAGE_EVENT` line, or of what the platform kept of them."""
    held = stored.get("windows") if isinstance(stored, dict) else None
    read: dict[str, WindowUse] = {}
    for name in WINDOWS:
        row = held.get(name) if isinstance(held, dict) else None
        if not isinstance(row, dict):
            continue
        used, resets_at = _share(row.get("used")), _moment(row.get("resets_at"))
        if used is not None and resets_at is not None:
            read[name] = WindowUse(used, resets_at)
    return read


def fullest(windows: Mapping[str, WindowUse], now: datetime) -> WindowUse | None:
    """The window that leaves the least, none when nothing is known or every one was reset."""
    open_ = [window for window in windows.values() if now < window.resets_at]
    return max(open_, key=lambda window: window.used, default=None)


__all__ = [
    "COUNTERS",
    "FURTHEST_RESET",
    "MODEL_USAGE_EVENT",
    "PLAN_USAGE_EVENT",
    "WINDOWS",
    "TurnTally",
    "WindowUse",
    "fullest",
    "plan_usage",
    "requests_used",
    "tokens_used",
    "turn_requests",
    "windows_of",
]
