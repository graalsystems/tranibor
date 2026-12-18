# SPDX-License-Identifier: Apache-2.0
"""A revision's render check (ADR 0309 §6, S97-04): `render-check.schema.json`.

A page or an Office export is opened before it is delivered, in a sandbox with no network, never in the API's
process; what it showed is recorded once on the revision (`checks`), outside its digest, shown to the person
and handed back to the model, which writes again at most `MAX_REWRITES` times.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal

from pydantic import Field

from .workflow import Strict

RenderCheckStatus = Literal["running", "passed", "failed", "not_checked"]
RenderFindingKind = Literal[
    "script_error", "policy_refusal", "overflow", "empty_chart", "low_contrast", "overlap", "render_failed"
]
RenderMode = Literal["light", "dark"]
RenderFormat = Literal["pptx", "docx", "xlsx"]
#: How many times the model writes an artifact again on findings, in one response (ADR 0309 §6).
MAX_REWRITES: Final = 2
MAX_RENDER_FINDINGS: Final = 50
MAX_RENDER_IMAGES: Final = 3


class RenderFinding(Strict):
    """One thing the check saw, and in which render."""

    kind: RenderFindingKind
    message: str = Field(max_length=300)
    #: null in both modes, or for an export.
    mode: RenderMode | None = None
    #: The window's width in CSS pixels; null at every width, or for an export.
    width: int | None = Field(default=None, ge=1)
    #: The slide or the page of an export, from 1.
    slide: int | None = Field(default=None, ge=1)
    format: RenderFormat | None = None
    target: str | None = Field(default=None, max_length=200)
    measured: float | None = None
    expected: float | None = None


class RenderImage(Strict):
    """An image the check drew, by its name and digest."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,79}\.png$")
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    width: int = Field(ge=0)
    height: int = Field(ge=0)
    mode: RenderMode | None = None
    viewport: int | None = Field(default=None, ge=1)
    slide: int | None = Field(default=None, ge=1)
    format: RenderFormat | None = None


class RenderCheck(Strict):
    """What a revision showed when the platform opened it before delivering it."""

    status: RenderCheckStatus
    reason: str | None = Field(default=None, max_length=300)
    attempt: int = Field(default=0, ge=0, le=MAX_REWRITES)
    turn: int | None = Field(default=None, ge=0)
    checked_at: datetime | None = None
    findings: list[RenderFinding] = Field(default_factory=list, max_length=MAX_RENDER_FINDINGS)
    images: list[RenderImage] = Field(default_factory=list, max_length=MAX_RENDER_IMAGES)


__all__ = [
    "MAX_RENDER_FINDINGS",
    "MAX_RENDER_IMAGES",
    "MAX_REWRITES",
    "RenderCheck",
    "RenderCheckStatus",
    "RenderFinding",
    "RenderFindingKind",
    "RenderFormat",
    "RenderImage",
    "RenderMode",
]
