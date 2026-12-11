# SPDX-License-Identifier: Apache-2.0
"""The reserve a retry gets after the runner's guard stopped a stage that had done its work (ADR 0287).

A stage stopped by the guard (`loop`, `max_turns`) while its Definition-of-done evidence was green is
retried like any failed stage, but its attempt spent the work item's budget, and the retry used to start on
the remainder (FON-319: `Max budget: 0.694`). The retry now starts on a reserve: at least what a normal
attempt of the stage is allotted, bounded by an explicit cap. The facts and the words live here; the
database side is in `stage_refusals` (`_reserved_budget`), inside `prepare_stage`, so no workflow code
changes.
"""

from __future__ import annotations

from dataclasses import dataclass

from tranibor_contracts import StageResult

#: The stops of the runner's guard, `StageResult.reason` (`_stopped_by_the_guard`).
GUARD_STOPS = frozenset({"loop", "max_turns"})
#: The `reason` of the journal event (`tranibor.cost.alert`) that tells a reserve was granted or refused.
RESERVE_REASON = "retry_reserve"


def green_evidence(result: StageResult) -> bool:
    """The stopped attempt's work was done: the runner MEASURED tests that ran with none failing, lint ok,
    and a diff that is not empty. An agent's own word does not count (ADR 0045)."""
    evidence = result.evidence

    def measured(name: str) -> str | int | float | bool | None:
        return evidence.value(name) if evidence.is_measured(name) else None

    return (
        int(measured("tests_run") or 0) > 0
        and measured("tests_failed") == 0
        and measured("lint") == "ok"
        and int(measured("diff_lines") or 0) > 0
    )


def stopped_with_green_evidence(result: StageResult) -> bool:
    return result.reason in GUARD_STOPS and green_evidence(result)


@dataclass
class RetryReserve:
    """What a retry is owed. The reservation fills `left_usd` and `top_up_usd` from the work item's ledger."""

    reason: str
    previous_run: str
    spent_usd: float
    reserve_usd: float
    left_usd: float = 0.0
    top_up_usd: float = 0.0

    def words(self) -> str:
        return (
            f"the previous attempt was stopped by the runner ({self.reason}) with its checks green and spent "
            f"{self.spent_usd:.2f} $; the work item had {self.left_usd:.2f} $ left; "
            f"{self.reserve_usd:.2f} $ are reserved for the retry"
        )
