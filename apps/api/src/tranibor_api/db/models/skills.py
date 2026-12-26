# SPDX-License-Identifier: Apache-2.0
"""The skill library (ADR 0033)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class Skill(Base, PkMixin, TimestampMixin):
    """A skill of the organisation: a folder (`SKILL.md` and its files) that an agent carries. What
    it contains lives in its versions, which are immutable."""

    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("org_id", "slug", name="uq_skills_org_slug"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active")


class SkillVersion(Base, PkMixin, TimestampMixin):
    """The files of a skill version (at most 256, 5 MiB in all) and their digest, which the runner
    checks before laying them down."""

    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version", name="uq_skill_versions_skill_version"),)

    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    files: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    digest: Mapped[str] = mapped_column(String(80))
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: Where the version comes from when it was imported from git (S32-05): `repo`, `sha`, `path`,
    #: `licence`. `None` for a zip, the console or a template.
    source: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The supply-chain gate (S32-06, ADR 0050): `low`, `medium` or `high`; `None` for a version
    #: published before the gate existed.
    risk: Mapped[str | None] = mapped_column(String(8), nullable=True)
    #: What the static scan and the licence check found: `{code, severity, detail, file, line}`.
    findings: Mapped[list[Any] | None] = mapped_column(Json, nullable=True)
    #: `approved`, or `pending_review` for a high-risk version until an administrator who is not its
    #: importer approves it. A pending version is pinned by no agent and reaches no run.
    review_status: Mapped[str] = mapped_column(String(16), default="approved", server_default="approved")
    reviewed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScopedSkill(Base, PkMixin, TimestampMixin):
    """A skill of a project or of a person (ADR 0362 §1), used by discussions only. Kept apart from `skills`
    on purpose (§2): whatever finds a skill by organisation and slug, for an agent or a run, cannot find one
    of these. A personal one is read by its owner alone."""

    __tablename__ = "scoped_skills"
    __table_args__ = (
        CheckConstraint("scope IN ('personal', 'project')", name="scope"),
        CheckConstraint("(scope = 'project') = (project_id IS NOT NULL)", name="scope_project"),
        CheckConstraint("(scope = 'personal') = (owner_id IS NOT NULL)", name="scope_owner"),
        CheckConstraint("status IN ('active', 'archived')", name="status"),
        # A null is distinct from another: each constraint holds for its own scope only.
        UniqueConstraint("project_id", "slug", name="uq_scoped_skills_project_slug"),
        UniqueConstraint("org_id", "owner_id", "slug", name="uq_scoped_skills_owner_slug"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(16))
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    owner_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    slug: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")
    #: When the owner's last membership of the organisation ended: what the retention counts from.
    owner_left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScopedSkillVersion(Base, PkMixin, TimestampMixin):
    """A version of a project's or a person's skill: immutable, as `SkillVersion`. One the gate finds `high`
    is never stored (ADR 0362 §3), so there is no review to wait for."""

    __tablename__ = "scoped_skill_versions"
    __table_args__ = (
        UniqueConstraint("skill_id", "version", name="uq_scoped_skill_versions_skill_version"),
        CheckConstraint("risk IN ('low', 'medium')", name="risk"),
    )

    skill_id: Mapped[str] = mapped_column(ForeignKey("scoped_skills.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    files: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    digest: Mapped[str] = mapped_column(String(80))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    risk: Mapped[str] = mapped_column(String(8))
    findings: Mapped[list[Any] | None] = mapped_column(Json, nullable=True)


class SkillShareRequest(Base, PkMixin, TimestampMixin):
    """A copy of one version asked for, to a project or to the organisation, by who may not write there (ADR
    0362 §4). A share made at once by who may is a row too, already accepted. One pending per skill."""

    __tablename__ = "skill_share_requests"
    __table_args__ = (
        CheckConstraint("target_scope IN ('org', 'project')", name="target_scope"),
        CheckConstraint("(target_scope = 'project') = (project_id IS NOT NULL)", name="target_project"),
        CheckConstraint("status IN ('pending', 'accepted', 'refused', 'withdrawn')", name="status"),
        Index(
            "uq_skill_share_requests_pending",
            "skill_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[str] = mapped_column(ForeignKey("scoped_skills.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    target_scope: Mapped[str] = mapped_column(String(16))
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    asked_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
