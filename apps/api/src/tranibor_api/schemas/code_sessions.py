# SPDX-License-Identifier: Apache-2.0
"""A person's coding CLI on a project, as the API speaks it (ADR 0344, S104-02): the DTOs of `openapi.yaml`.

Nothing here holds content, and nothing but `CodeSessionAccess` holds a secret: that one is in the answer
that opens a session and in no other."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto, PageMeta

CodeSessionTool = Literal["claude-code", "opencode"]
CodeSessionPlace = Literal["local", "platform"]
CodeSessionCredential = Literal["gateway", "subscription"]
CodeSessionStatus = Literal["open", "closed", "expired", "revoked", "failed"]
CodeSessionReason = Literal["closed", "expired", "no_heartbeat", "revoked", "budget_exceeded", "failed"]
CodeSessionThen = Literal["rerun", "resume", "keep"]
#: The credential a person may ask for: the organisation's gateway key, or their own lent account.
CodeSessionAsked = Literal["organisation", "personal"]


class CodeSessionClient(Dto):
    """What the CLI declares about itself, for the record."""

    cli_version: str | None = Field(default=None, max_length=64)
    tool_version: str | None = Field(default=None, max_length=64)


class CodeSessionOpen(Dto):
    project: str = Field(min_length=1, max_length=120)
    work_item: str | None = Field(default=None, max_length=128)
    tool: CodeSessionTool = "claude-code"
    place: CodeSessionPlace = "local"
    credential: CodeSessionAsked | None = None
    model: str | None = Field(default=None, max_length=200)
    repository: str | None = Field(default=None, max_length=500)
    client: CodeSessionClient | None = None


class CodeSessionTokens(Dto):
    input: int = Field(ge=0)
    output: int = Field(ge=0)
    cache_read: int = Field(ge=0)
    cache_write: int = Field(ge=0)


class CodeSessionDto(Dto):
    id: str
    org: str
    project: str
    project_id: str
    work_item_id: str | None
    work_item_key: str | None
    user_id: str
    user_display: str | None
    tool: CodeSessionTool
    place: CodeSessionPlace
    credential: CodeSessionCredential
    provider: str | None
    model: str | None
    status: CodeSessionStatus
    reason: CodeSessionReason | None
    budget_usd: float | None
    spent_usd: float | None
    tokens: CodeSessionTokens | None
    opened_at: datetime
    expires_at: datetime
    last_seen_at: datetime
    closed_at: datetime | None
    repository: str | None
    final_head: str | None
    commits: int | None
    files_changed: int | None
    pushed: bool | None
    then: CodeSessionThen | None
    no_change: bool
    revoked_by: str | None
    revoke_reason: str | None


class CodeSessionAccess(Dto):
    """What the CLI needs to run the tool: in the answer that opens the session and nowhere else."""

    model_door_url: str | None
    model_key: str | None
    model: str | None
    mcp_url: str
    mcp_token: str
    expires_at: datetime
    heartbeat_seconds: int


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
    """What a person needs to take a work item over in a code session (ADR 0344). Nothing secret."""

    work_item_id: str
    key: str | None
    title: str
    state: str
    state_display: str
    paused: bool
    fields: dict[str, Any]
    repository: HandoffRepository | None
    specification: str | None
    recap: HandoffRecap | None
    refused_gates: list[HandoffRefusedGate]
    ci_log: HandoffCiLog | None
    pending_question: HandoffPendingQuestion | None
    held_by: HandoffHeldBy | None
    last_run: HandoffLastRun | None


class CodeSessionOpened(Dto):
    session: CodeSessionDto
    access: CodeSessionAccess
    handoff: WorkItemHandoff | None


class CodeSessionBeat(Dto):
    status: CodeSessionStatus
    expires_at: datetime
    reason: CodeSessionReason | None
    revoke_reason: str | None
    spent_usd: float | None


class CodeSessionClose(Dto):
    final_head: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    commits: int = Field(ge=0)
    files_changed: int = Field(ge=0)
    pushed: bool
    then: CodeSessionThen | None = None


class CodeSessionClosed(Dto):
    session: CodeSessionDto
    handed_back: CodeSessionThen | None
    work_item_action: Literal["rerun_stage", "resume"] | None


class CodeSessionRevoke(Dto):
    reason: str = Field(min_length=1, max_length=500)


class CodeSessionPage(Dto):
    """One page of code sessions (ADR 0206)."""

    items: list[CodeSessionDto]
    meta: PageMeta
