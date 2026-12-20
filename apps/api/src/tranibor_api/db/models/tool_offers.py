# SPDX-License-Identifier: Apache-2.0
"""A tool is offered to groups (ADR 0338 §1, S102-11): one revision of a person's automation, offered by its
owner, approved by an administrator, taken by members of the groups it names."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class ToolOffer(Base, PkMixin, TimestampMixin):
    """One revision of an automation its owner offers to groups of the organisation (ADR 0338 §1).

    The offer keeps what it offers whole: the revision's recipe (`tranibor_core.make.Recipe`, its script, its
    `tools`, its `parameters`), the values a member starts from (`params`), the groups that may take it and a
    description. `artifact_id` is the owner's artifact it comes from, as text with no foreign key, so that an
    offer and the copies taken from it outlive it. `state` is `pending` until an administrator decides,
    `approved` (`decided_by`, `decided_at`, for the digest `script_digest` only) or `refused` (with `reason`);
    an approved one is `withdrawn` by its owner (taken copies keep running) or `revoked` by an administrator
    (every copy's schedule stops, `reason` says why). A row is never deleted by a decision: the copies and
    the audit read it."""

    __tablename__ = "tool_offers"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    #: The owner's artifact the offered revision is a version of (no foreign key: see above).
    artifact_id: Mapped[str] = mapped_column(String(36), index=True)
    #: The version of that artifact whose recipe is offered.
    version: Mapped[int] = mapped_column(Integer)
    script_digest: Mapped[str] = mapped_column(String(80))
    #: The revision's recipe as it was offered (`Recipe.model_dump`), the owner's outputs never in it.
    recipe: Mapped[dict[str, Any]] = mapped_column(Json)
    #: The values of its parameters a member starts from (empty for a recipe without a form).
    params: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: The groups whose members may take it (the identity provider's names, as a connector's `user_groups`).
    groups: Mapped[list[str]] = mapped_column(Json, default=list)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    #: The assistant installation whose discussions made the revision: a member's copy runs under it.
    installation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    #: The address of the administrator who approved, refused or revoked it, and when.
    decided_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
