# SPDX-License-Identifier: Apache-2.0
"""What a `continue_as_new` hands the interpreter's next execution, besides `InterpreterInput`'s own
fields: what a person asked or the platform counted, and has not played yet.

Every attribute of `WorkflowInterpreter` is named here or in `InterpreterInput`, carried or left behind
with its reason (`test_continue_as_new.py`)."""

from __future__ import annotations

from collections import Counter, deque
from typing import Any

from .base import InterpreterBase

#: Attributes carried as they are (JSON values).
CARRIED_AS_IS = (
    "paused",
    "stopped",
    "stale_decisions",
    "rerun_requested",
    "resume_lookup_pending",
    "workflow_override",
    "state_mapping",
    "migration",
    "migrations",
    "findings_count",
    "settled_actions",
    "failure_signatures",
    "pending_request",
    "last_run",
    "last_outcome",
    "ledger_run",
    "resumptions",
    "children_settled",
    "entered_by",
)
#: Attributes carried through another shape.
CARRIED_QUEUES = ("decisions", "inbox")
CARRIED_OTHER = ("platform_retries", "to_the_platform")
#: Attributes `InterpreterInput`'s own fields carry, or that the new execution reads from them.
IN_THE_INPUT = (
    "state",
    "cost_usd",
    "attempts",
    "attempt_resets",
    "resume_point",
    "suspension",
    "awaited",
    "last_outputs",
    "last_stage",
    "prompt_documents_declared",
    "project_id",
    "work_item_id",
)
#: Attributes left behind, and why.
LEFT_BEHIND = {
    "current_run": "no step runs between two steps",
    "accepted_versions": "published before the history is renewed",
    "human_choice": "of the step just decided",
    "decided_request": "of the step just decided",
    "waiting": "of the step being waited on",
    "current_action": "of the step being waited on",
    "waiting_on": "no activity waits between two steps",
    "outage_waits": "no activity waits between two steps",
    "fields": "read again with the context",
    "fields_version": "read again with the context",
    "ceilings": "read again with the context",
    "train_visits": "names patch markers of one execution",
    "train_waits": "names patch markers of one execution",
    "resume_lookups": "names patch markers of one execution",
}


class CarriedMixin(InterpreterBase):
    """What crosses a `continue_as_new`."""

    def _carried(self) -> dict[str, Any]:
        """Only what differs from a fresh interpreter's, so an ordinary renewal hands nothing."""
        carried = {name: getattr(self, name) for name in CARRIED_AS_IS if getattr(self, name)}
        carried |= {name: list(getattr(self, name)) for name in CARRIED_QUEUES if getattr(self, name)}
        if self.platform_retries:
            carried["platform_retries"] = dict(self.platform_retries)
        if self.to_the_platform:
            carried["to_the_platform"] = sorted(self.to_the_platform)
        return carried

    def _restore_carried(self, carried: dict[str, Any]) -> None:
        """Before any signal of the new execution is handled: what arrives then adds to it."""
        for name in CARRIED_AS_IS:
            if name in carried:
                setattr(self, name, carried[name])
        for name in CARRIED_QUEUES:
            if name in carried:
                setattr(self, name, deque(carried[name]))
        if "platform_retries" in carried:
            self.platform_retries = Counter(carried["platform_retries"])
        if "to_the_platform" in carried:
            self.to_the_platform = set(carried["to_the_platform"])
