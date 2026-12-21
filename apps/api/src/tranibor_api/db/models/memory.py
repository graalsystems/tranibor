# SPDX-License-Identifier: Apache-2.0
"""The memory stores, their profiles and their facts (moved out of `knowledge.py`, which kept the knowledge
bases under the 400-line ceiling of `tests/architecture/test_models_split.py`)."""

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
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class MemoryStore(Base, PkMixin, TimestampMixin):
    """A named memory (S40-11, ADR 0075): `global` (the organisation's, curated by an administrator,
    with a reach) or `project` (a project's, curated by its owners, read by its runs only).

    The implicit memories of a project (`shared`, `own`) are never rows.
    """

    __tablename__ = "memory_stores"
    __table_args__ = (
        UniqueConstraint("org_id", "owner_key", "slug", name="uq_memory_stores_owner_slug"),
        CheckConstraint("(scope = 'project') = (project_id IS NOT NULL)", name="ck_memory_stores_scope"),
        CheckConstraint(
            "(scope IN ('installation', 'user', 'user_subject')) = (installation_id IS NOT NULL)",
            name="installation",
        ),
        CheckConstraint("(scope IN ('user', 'user_subject')) = (user_id IS NOT NULL)", name="owner"),
        CheckConstraint(
            "(scope = 'user_subject') = (subject_type IS NOT NULL AND subject_key IS NOT NULL)",
            name="subject",
        ),
        CheckConstraint("kind IN ('facts', 'profile')", name="kind"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: global | project
    scope: Mapped[str] = mapped_column(String(16))
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: `org`, or the project's id: a unique key without NULLs.
    owner_key: Mapped[str] = mapped_column(String(36))
    #: For a global memory, whose runs may read it: `org` (every project) or `projects` (listed).
    reach: Mapped[str | None] = mapped_column(String(16), nullable=True)
    projects: Mapped[list[str]] = mapped_column(Json, default=list)
    #: active | archived
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # -- an assistant's spaces (S63-09, ADR 0136): `installation` | `user` | `user_subject` scopes ------
    installation_id: Mapped[str | None] = mapped_column(
        ForeignKey("assistant_installations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: The owner of a `user` or `user_subject` space: the only person who reads it.
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    subject_type: Mapped[str | None] = mapped_column(String(63), nullable=True)
    subject_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    #: facts | profile
    kind: Mapped[str] = mapped_column(String(16), default="facts", server_default="facts")
    #: The JSON schema a `profile` document conforms to (the manifest's, copied at creation).
    schema: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: agent | agent_proposes | user_only | owner_only
    writes: Mapped[str | None] = mapped_column(String(16), nullable=True)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_facts: Mapped[int | None] = mapped_column(Integer, nullable=True)


class MemoryProfile(Base, PkMixin, TimestampMixin):
    """One version of a `profile` space's document (S63-09, ADR 0136 point 2). The active version is the
    highest one whose `status` is `active`; a proposed one waits for the person."""

    __tablename__ = "memory_profiles"
    __table_args__ = (UniqueConstraint("memory_store_id", "version", name="uq_memory_profiles_version"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    memory_store_id: Mapped[str] = mapped_column(
        ForeignKey("memory_stores.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    document: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: proposed | active | rejected | superseded
    status: Mapped[str] = mapped_column(String(16), default="active")
    updated_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class MemoryFact(Base, PkMixin, TimestampMixin):
    """Lexical fallback: memory stored in Tranibor when Ecphoria is not deployed.

    `embedding` is a `Json`, not a vector: the similarity is a dot product between
    bags of words, computed in Python. The connector used to be called `pgvector`, which promised
    something else."""

    __tablename__ = "memory_facts"
    __table_args__ = (
        Index("ix_memory_facts_project_subject", "project_id", "subject"),
        CheckConstraint(
            "project_id IS NOT NULL OR memory_store_id IS NOT NULL", name="ck_memory_facts_has_a_home"
        ),
    )

    #: The organisation the fact belongs to (S40-11): what the row-level security keys on, since a
    #: global memory's facts belong to no project.
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    #: `None` for the facts of a global memory (they carry `memory_store_id` only).
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=True
    )
    #: The named memory the fact is in (S40-11); `None` for a project's shared memory and for an
    #: agent's own memory.
    memory_store_id: Mapped[str | None] = mapped_column(
        ForeignKey("memory_stores.id", ondelete="CASCADE"), index=True, nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), index=True)
    subject: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provenance: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    proposed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    embedding: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    paths: Mapped[list[str]] = mapped_column(Json, default=list)
    #: The agent whose own memory this is (S32-02, `memory: agent`); `None` for the project's
    #: shared memory. An agent's facts are read by that agent only, in this project only.
    agent_slug: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
