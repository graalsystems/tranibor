# SPDX-License-Identifier: Apache-2.0
"""The records an artifact with data keeps (S97-09b, ADR 0314 §2): beside its head, not in a revision; and the
first opening of each revision by its owner (S97-09e, ADR 0314 §6)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin

#: A record every reader of the artifact reads, and one only its reader reads.
SHARED = "shared"
PRIVATE = "private"


class ArtifactDataRecord(Base, PkMixin, TimestampMixin):
    """One record of one collection a page declares (ADR 0314 §1), kept by the artifact's head: a new revision
    of the page runs on the same records, and they are not part of any revision's bytes or digest.

    `scope` is the collection's when the record was written: `shared`, read by every reader of the head, or
    `private`, its reader's own (`owner_user_id`, null for a shared record). `record_id` is the id the page
    gave it, unique in its collection (per reader for a private one). `data` is the record's value, a JSON
    object checked against the collection's schema when it is written; a record that no longer matches a later
    schema is kept. `version` counts its writes, from 1: a write that names another version is stale and
    refused. `updated_by` is who wrote it last, a user's id, pseudonymised once that person's membership ends
    (ADR 0314 §9), so it holds no foreign key; `updated_at` is when.

    On PostgreSQL it is under its head's row-level security (`20261217_1000_artifact_records`): a session
    reads a record of a head it reads, shared or its own private one, and writes its own private ones; a
    shared one is written by the head's owner, or by a session an `editor` grant names (S97-09c)."""

    __tablename__ = "artifact_records"
    __table_args__ = (
        CheckConstraint(
            "(scope = 'shared' AND owner_user_id IS NULL) "
            "OR (scope = 'private' AND owner_user_id IS NOT NULL)",
            name="shared_or_owned",
        ),
        Index(
            "uq_artifact_records_shared",
            "head_id",
            "collection",
            "record_id",
            unique=True,
            postgresql_where=text("scope = 'shared'"),
            sqlite_where=text("scope = 'shared'"),
        ),
        Index(
            "uq_artifact_records_private",
            "head_id",
            "collection",
            "owner_user_id",
            "record_id",
            unique=True,
            postgresql_where=text("scope = 'private'"),
            sqlite_where=text("scope = 'private'"),
        ),
        Index("ix_artifact_records_collection", "head_id", "collection", "created_at"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    head_id: Mapped[str] = mapped_column(ForeignKey("artifact_heads.id", ondelete="CASCADE"))
    collection: Mapped[str] = mapped_column(String(64))
    scope: Mapped[str] = mapped_column(String(16))
    owner_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True
    )
    record_id: Mapped[str] = mapped_column(String(64))
    data: Mapped[dict[str, Any]] = mapped_column(Json)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[str] = mapped_column(String(64))


class ArtifactPageOpening(Base, PkMixin):
    """The first time the owner of a person's artifact opened one revision of its page (S97-09e, ADR 0314 §6):
    until then no other reader's page gets a channel to the artifact's records, so that no code reaches
    existing records before the person who owns them has seen it run. One row per revision, never changed;
    it goes with the revision and the head.

    On PostgreSQL (`20261217_2000_artifact_page_openings`): read by a session that reads the head, written by
    its owner alone."""

    __tablename__ = "artifact_page_openings"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    head_id: Mapped[str] = mapped_column(ForeignKey("artifact_heads.id", ondelete="CASCADE"), index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("artifacts.id", ondelete="CASCADE"), unique=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
