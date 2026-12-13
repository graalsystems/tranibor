# SPDX-License-Identifier: Apache-2.0
"""A person's artifact is shared by grant (S95-06, ADR 0295 §7, §9 and §11): its grants, its first reads."""

from __future__ import annotations

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin, TimestampMixin

#: The only role of ADR 0295: a reader reads the published version, and decides nothing.
VIEWER = "viewer"
#: Who a grant may name. `user`: a member's id. `group`: a group's name, as a person carries it for the
#: organisation (ADR 0160). `project`: a project's slug. `org`: the organisation itself, by its id.
SUBJECT_TYPES = ("user", "group", "project", "org")


class ArtifactGrant(Base, PkMixin, TimestampMixin):
    """One subject that reads the published version of one head: the shape and the vocabulary of
    `knowledge_grants` (ADR 0081), with one more subject type, the organisation.

    `owner_user_id` repeats the head's owner, who never changes: on PostgreSQL the policy of this table
    names the owner without reading `artifact_heads`, whose own policy reads this table (a policy that read
    the other back would recurse). A row is visible to the platform scope, to the head's owner and to a
    session that names its subject (`app.current_subjects`); only the first two write it.
    """

    __tablename__ = "artifact_grants"
    __table_args__ = (
        UniqueConstraint("head_id", "subject_type", "subject", name="uq_artifact_grants_subject"),
        Index("ix_artifact_grants_named", "org_id", "subject_type", "subject"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    head_id: Mapped[str] = mapped_column(ForeignKey("artifact_heads.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject_type: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(16), default=VIEWER, server_default=VIEWER)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ArtifactRead(Base, PkMixin, TimestampMixin):
    """That one reader has read one version of one head: what makes `artifact.read` an audit row of the
    FIRST read only (ADR 0295 §11). Unique on head, version and reader; no content, no date of a later
    read. Its reader's own, like a personal notice: no administrator reads it, the audit row is the record.
    """

    __tablename__ = "artifact_reads"
    __table_args__ = (
        UniqueConstraint("head_id", "version", "reader_user_id", name="uq_artifact_reads_reader"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    head_id: Mapped[str] = mapped_column(ForeignKey("artifact_heads.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    reader_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
