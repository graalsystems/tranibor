# SPDX-License-Identifier: Apache-2.0
"""Why a run did not succeed, as one of a few words: the `cause` label of `tranibor_runs_total`.

A result's `reason` is free text (an agent writes its own), so it is never a label: it is folded into
`CAUSES`. What no list here names is the agent's own failure (tests, scope, a missing output).
"""

from __future__ import annotations

from tranibor_core.exit_codes import PLATFORM_ERROR

CAUSES = ("platform", "model", "agent", "budget", "person", "unknown")

#: The reasons the platform itself records, by the cause they stand for.
_REASONS = {
    PLATFORM_ERROR: "platform",
    "lost": "platform",
    "runner_lease_lost": "platform",
    "queue_timeout": "platform",
    "waiting_capacity": "platform",
    "decision_unreachable": "model",
    "content_blocked": "model",
    "budget": "budget",
    "budget_exceeded": "budget",
    "timeout": "budget",
    "max_stages": "budget",
    "stopped_by_person": "person",
}


def cause_of(status: str, reason: str | None, stage_status: str | None) -> str:
    """The cause of a run in `status` whose result says `reason` and `stage_status`; empty for a run that
    did not end badly, which Prometheus reads as no label at all."""
    if status == "cancelled":
        return "person"
    if status not in ("failed", "timed_out"):
        return ""
    if stage_status in ("needs_human", "blocked"):
        return "person"
    if known := _REASONS.get(reason or ""):
        return known
    if status == "timed_out":
        return "budget"
    return "agent" if stage_status else "unknown"
