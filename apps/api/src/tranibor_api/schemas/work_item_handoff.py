# SPDX-License-Identifier: Apache-2.0
"""`GET /work-items/{id}/handoff`: what a person needs to take a work item over in a session (ADR 0344)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from .base import Dto


class HandoffRepository(Dto):
    url: str
    name: str
    base_branch: str
    work_branch: str | None
    head: str | None


class HandoffRecap(Dto):
    run_id: str
    stage: str
    text: str
    truncated: bool
    withheld: bool


class HandoffRefusedGate(Dto):
    name: str
    detail: str
    annotations: dict[str, Any]


class HandoffCiLog(Dto):
    lines: list[str]
    truncated: bool
    ref: str | None


class HandoffPendingQuestion(Dto):
    request_id: str
    kind: str
    text: str


class HandoffHeldBy(Dto):
    code_session_id: str
    user_display: str | None
    since: datetime


class HandoffLastRun(Dto):
    id: str
    stage: str | None
    status: str
    ended_at: datetime | None


class WorkItemHandoff(Dto):
    work_item_id: str
    key: str | None
    title: str
    state: str
    state_display: str
    paused: bool
    fields: dict[str, Any] = Field(default_factory=dict)
    repository: HandoffRepository | None
    specification: str | None
    recap: HandoffRecap | None
    refused_gates: list[HandoffRefusedGate]
    ci_log: HandoffCiLog | None
    pending_question: HandoffPendingQuestion | None
    held_by: HandoffHeldBy | None
    last_run: HandoffLastRun | None
