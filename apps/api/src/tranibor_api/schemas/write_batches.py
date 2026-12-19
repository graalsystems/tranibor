# SPDX-License-Identifier: Apache-2.0
"""A recipe's batch of writes, as its owner reads it (ADR 0334 §4, S102-04): the DTOs of `openapi.yaml`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from .base import Dto

WriteBatchState = Literal["waiting", "confirmed", "refused", "expired", "void"]
WriteLineState = Literal["proposed", "already_done", "played", "not_played", "refused"]
WriteLineOutcome = Literal[
    "waiting", "already_done", "not_played", "refused", "playing", "written", "failed", "in_doubt"
]


class WriteBatchLine(Dto):
    """One write of the batch, in the order the script called it, and what became of it: `state` is the
    line's, `outcome` its action's once played, `sentence` the reason or the server's answer."""

    position: int
    connector: str
    operation: str
    key: str
    action_key: str
    summary: str
    arguments: dict[str, Any]
    state: WriteLineState
    outcome: WriteLineOutcome
    sentence: str | None = None
    action_id: str | None = None


class WriteBatch(Dto):
    """A recipe's batch of writes: proposed once its run ended (`waiting`), decided once by its owner
    (`confirmed`, `refused`) or `expired` after 7 days; `void` when the run proposed nothing (`reason`)."""

    id: str
    state: WriteBatchState
    reason: str | None = None
    work_item_id: str
    run_id: str
    recipe_digest: str
    proposed_at: datetime | None = None
    expires_at: datetime | None = None
    decided_at: datetime | None = None
    decided_by: str | None = None
    lines: list[WriteBatchLine]
    created_at: datetime


class WriteBatchList(Dto):
    """The caller's batches, the newest first."""

    items: list[WriteBatch]
