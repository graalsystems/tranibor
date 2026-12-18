# SPDX-License-Identifier: Apache-2.0
"""Asking an AI account a person lent whether it still answers, without a run (ADR 0306).

The vendor says how full a plan is with each answer it gives, and nothing calls it but its own CLI. So a check
is one short prompt to that CLI, on the vendor's smallest model, in a runner of the platform, for the
account's own person. Its pod speaks as `check-{id}`, which is no run: it reaches the vendor's hosts and
one route.

The API, the executor's worker and the runner read the same names here.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Final, Literal, get_args

from .subscription_stop import SUBSCRIPTION_LIMIT, SUBSCRIPTION_LOGIN_REQUIRED
from .subscription_usage import FURTHEST_RESET, windows_of

#: The run id a check's pod speaks as.
CHECK_RUN_PREFIX: Final = "check-"
#: The runner's command that makes one.
CHECK_COMMAND: Final = "check-subscription"
#: The vendor's smallest model, by the name its CLI gives the latest one.
CHECK_MODELS: Final[dict[str, str]] = {"anthropic": "haiku"}

#: How a check ended: the account answered; its vendor refused the token; its plan is at its usage limit; or
#: nothing was learnt of it.
Verdict = Literal["ok", "signed_out", "limited", "failed"]
VERDICTS: Final[tuple[str, ...]] = get_args(Verdict)
OK: Final = "ok"
SIGNED_OUT: Final = "signed_out"
LIMITED: Final = "limited"
FAILED: Final = "failed"
#: A check that was asked for and has not ended.
RUNNING: Final = "running"
CheckState = Literal["running", "ok", "signed_out", "limited", "failed"]

#: What a verdict says of the account's next runs, in the words a run's own stop uses.
STOPS: Final[dict[str, str]] = {SIGNED_OUT: SUBSCRIPTION_LOGIN_REQUIRED, LIMITED: SUBSCRIPTION_LIMIT}

#: How long the CLI has to answer, once its pod runs.
PROMPT_SECONDS: Final = 60.0
#: How long the executor's worker waits for the pod to end, its start included.
WAIT: Final = timedelta(minutes=4)
#: After this long, a check that never ended has failed: its worker, or its pod, was lost.
LOST: Final = timedelta(minutes=6)


def check_run_id(check_id: str) -> str:
    return f"{CHECK_RUN_PREFIX}{check_id}"


def parse_check_run_id(run_id: str) -> str | None:
    """The check a pod speaks for; None for a run, a session or a turn."""
    return run_id.removeprefix(CHECK_RUN_PREFIX) or None if run_id.startswith(CHECK_RUN_PREFIX) else None


def state_now(state: str | None, at: datetime | None, now: datetime) -> tuple[str, datetime] | None:
    """A stored check as it reads now: one still `running` long after it was asked for has failed."""
    if at is None or (state != RUNNING and state not in VERDICTS):
        return None
    return (FAILED if state == RUNNING and now >= at + LOST else str(state)), at


def merged_windows(stored: Any, news: list[Any], now: datetime) -> dict[str, Any] | None:
    """`lent_accounts.plan_usage` once `news` (lines of `PLAN_USAGE_EVENT`, in order) was said; None when it
    says nothing. The windows not named again are kept until they are reset: an answer names those that count
    for its model. One said to be reset too far ahead is dropped."""
    told = {
        name: window
        for line in news
        for name, window in windows_of(line).items()
        if window.resets_at <= now + FURTHEST_RESET
    }
    if not told:
        return None
    kept = {name: window for name, window in windows_of(stored).items() if now < window.resets_at}
    return {
        "windows": {
            name: {"used": window.used, "resets_at": window.resets_at.isoformat()}
            for name, window in (kept | told).items()
        },
        "at": now.isoformat(),
    }


__all__ = [
    "CHECK_COMMAND",
    "CHECK_MODELS",
    "CHECK_RUN_PREFIX",
    "FAILED",
    "LIMITED",
    "LOST",
    "OK",
    "PROMPT_SECONDS",
    "RUNNING",
    "SIGNED_OUT",
    "STOPS",
    "VERDICTS",
    "WAIT",
    "CheckState",
    "Verdict",
    "check_run_id",
    "merged_windows",
    "parse_check_run_id",
    "state_now",
]
