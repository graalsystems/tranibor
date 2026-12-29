# SPDX-License-Identifier: Apache-2.0
"""A person's artifact is shared by grant (S95-06, ADR 0295 §7, §9 and §11): its grants, its first reads; and
made again on its owner's schedule (S97-11, ADR 0309 §5)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin

#: A reader reads the published version, and decides nothing (ADR 0295 §7); of an artifact's records (ADR 0314
#: §3), it reads the shared ones and reads and writes its own private ones.
VIEWER = "viewer"
#: A reader who also writes the shared records of an artifact with data (S97-09c, ADR 0314 §3, which amends
#: ADR 0295 §7). It decides nothing more: keeping, sharing, publishing and erasing stay the owner's.
EDITOR = "editor"
#: The roles a grant holds.
ROLES = (VIEWER, EDITOR)
#: Who a grant may name. `user`: a member's id. `group`: a group's name, as a person carries it for the
#: organisation (ADR 0160). `project`: a project's slug. `org`: the organisation itself, by its id.
SUBJECT_TYPES = ("user", "group", "project", "org")


class ArtifactGrant(Base, PkMixin, TimestampMixin):
    """One subject that reads the published version of one head: the shape and the vocabulary of
    `knowledge_grants` (ADR 0081), with one more subject type, the organisation.

    `owner_user_id` repeats the head's owner (the platform rewrites both together when a head changes hands:
    a merge of accounts, a departure): on PostgreSQL the policy of this table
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


class OutputPublication(Base, PkMixin, TimestampMixin):
    """What a workflow published of one output of a work item through one person, and what that person took
    back (S95-12, ADR 0295 §14): one row per work item, output name and owner of the copy.

    `workflow` names the workflow that publishes through this owner; at most one owner of an output has it
    set, and keeps it while they may act, so that its readers keep one address. `version` is the latest
    version of the WORK ITEM's output it published: nothing older is ever published again by a workflow.
    `withdrawn` is the owner's own gesture, which no workflow undoes: the subjects they stopped sharing with
    (`<subject type>:<subject>`), and `*` once they stopped altogether or erased the copy. Sharing again by
    hand takes it back. The row outlives the copy, and goes with the work item and with the person.

    Its owner's alone: on PostgreSQL a restrictive policy lets the platform scope and the owner read and
    write it, as for a grant."""

    __tablename__ = "output_publications"
    __table_args__ = (
        UniqueConstraint("work_item_id", "name", "owner_user_id", name="uq_output_publications_owner"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    workflow: Mapped[str | None] = mapped_column(String(128), nullable=True)
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    withdrawn: Mapped[list[str]] = mapped_column(Json, default=list)


class ArtifactSchedule(Base, PkMixin, TimestampMixin):
    """When a person's artifact that a make wrote is made again from its recipe (S97-11, ADR 0309 §5): one
    schedule per artifact, its owner's, read as a cron in an IANA time zone by the API's task loop, as a
    task subscription is (ADR 0137).

    `last_window` is the last fire minute a pass took (claimed by one conditional update, so that two passes
    or two replicas never both start it); the work item it opened carries the window in its key, so a window
    is one run whatever happens (ADR 0008). `stopped` says why the schedule stopped by itself (its owner left
    or lost a right, an input is gone): it is then `enabled = false` until its owner sets it again.
    `last_refusal` says why the last window started nothing while the schedule goes on (a budget spent).

    Its owner's alone: on PostgreSQL a restrictive policy lets the platform scope and the owner read and
    write it. It goes with its artifact and with its owner."""

    __tablename__ = "artifact_schedules"
    __table_args__ = (UniqueConstraint("artifact_id", name="uq_artifact_schedules_artifact"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("artifact_heads.id", ondelete="CASCADE"))
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cron: Mapped[str] = mapped_column(String(128))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    last_window: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_work_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_refusal: Mapped[str | None] = mapped_column(Text, nullable=True)
    stopped: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The revision whose recipe the schedule runs (ADR 0334 §6): the version of the artifact it was set on,
    #: or moved to. Null for a schedule set before S102-06: it runs the newest revision a make wrote.
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: An administrator suspended it (ADR 0356 §4): when, who (their address) and why, as the owner is told.
    #: Null: not suspended. Apart from `enabled`, which is the owner's: a resume gives back what they had set.
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
