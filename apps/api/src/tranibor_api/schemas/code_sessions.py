# SPDX-License-Identifier: Apache-2.0
"""A person's coding CLI on a project, as the API speaks it (ADR 0344, S104-02): the DTOs of `openapi.yaml`.

Nothing here holds content, and nothing but `CodeSessionAccess` holds a secret: that one is in the answer
that opens a session and in no other."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto, PageMeta
from .work_item_handoff import WorkItemHandoff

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
    workspace_url: str | None = Field(default=None, max_length=500)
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
    #: True when `tokens` is the person's declaration on a subscription session, never a measure.
    tokens_declared: bool
    opened_at: datetime
    expires_at: datetime
    last_seen_at: datetime
    closed_at: datetime | None
    workspace_url: str | None
    final_head: str | None
    revisions: int | None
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
    revisions: int = Field(ge=0)
    files_changed: int = Field(ge=0)
    pushed: bool
    then: CodeSessionThen | None = None
    #: A subscription session only: what the vendor CLI reported, declared by the person (422 otherwise).
    declared_tokens: CodeSessionTokens | None = None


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
