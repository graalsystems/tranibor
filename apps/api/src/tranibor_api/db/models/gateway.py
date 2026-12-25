# SPDX-License-Identifier: Apache-2.0
"""The model gateway: backend registry, gateway keys and the model catalogue."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class BackendRegistryRow(Base, PkMixin, TimestampMixin):
    """State of the ACP backends: enabled, conformance results (S2-11)."""

    __tablename__ = "agent_backends"

    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    capabilities: Mapped[list[str]] = mapped_column(Json, default=list)
    conformance: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    disabled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class GatewayKeyRow(Base, PkMixin, TimestampMixin):
    __tablename__ = "gateway_keys"

    key_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    # Same length as `runs.id`: this column copies it without a foreign key (the key
    # outlives the run it capped).
    run_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    budget_usd: Mapped[float] = mapped_column(Float, default=0.0)
    spend_usd: Mapped[float] = mapped_column(Float, default=0.0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class ModelCatalogueRow(Base, PkMixin, TimestampMixin):
    """One model of the organisation's catalogue (ADR 0060): what the organisation decided about a
    model the gateway routes — enabled or not, for which stage roles and usages, at which price —
    plus a snapshot of what the gateway said about it. Rows are never deleted by a sync: a model
    that leaves the gateway keeps its settings and gets `missing_since`."""

    __tablename__ = "model_catalogue"
    __table_args__ = (UniqueConstraint("org_id", "model_name", name="uq_model_catalogue_org_model"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    model_name: Mapped[str] = mapped_column(String(200))
    #: The declared provider that serves the model (ADR 0258 §5); null: the legacy single gateway.
    provider_name: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(16), default="gateway")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    #: Stage roles allowed to use it; empty = all.
    allowed_roles: Mapped[list[str]] = mapped_column(Json, default=list)
    usages: Mapped[list[str]] = mapped_column(Json, default=lambda: ["agent"])
    input_per_1k_override: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_per_1k_override: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: What a cached input token costs as a multiple of the input price (S4-12, ADR 0200); null: the
    #: gateway's cached-input price (read only), else the provider family's default.
    cache_read_multiplier: Mapped[float | None] = mapped_column(Float, nullable=True)
    cache_write_5m_multiplier: Mapped[float | None] = mapped_column(Float, nullable=True)
    cache_write_1h_multiplier: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: The most a voice session of the model may spend per minute it lasts (S41-15); null: no rate.
    max_usd_per_minute: Mapped[float | None] = mapped_column(Float, nullable=True)
    gateway_facts: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: The administrator's labels, which a data policy may name (ADR 0351); sorted, never touched by a sync.
    tags: Mapped[list[str]] = mapped_column(Json, default=list, server_default="[]")
    #: What the administrator attests of the model's data handling, key by key (ADR 0350); null: nothing.
    data_handling_override: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    missing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ModelCatalogueGrantRow(Base, PkMixin):
    """A model of the catalogue granted to one project (ADR 0384): an entry that is not enabled is usable
    in the projects that hold a grant for it, and nowhere else. Written by `services.model_grants` only."""

    __tablename__ = "model_catalogue_grants"
    __table_args__ = (
        UniqueConstraint("entry_id", "project_id", name="uq_model_catalogue_grants_entry_project"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    entry_id: Mapped[str] = mapped_column(ForeignKey("model_catalogue.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    granted_by: Mapped[str] = mapped_column(String(320))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    #: The request whose approval wrote the grant; null: an administrator edited the list.
    request_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_requests.id", ondelete="SET NULL"), nullable=True
    )


class ModelRequestRow(Base, PkMixin, TimestampMixin):
    """A member's request for a model in a project (ADR 0384): `pending`, then `approved`, `refused` or
    `withdrawn`, once. One pending request per entry and project."""

    __tablename__ = "model_requests"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'refused', 'withdrawn')", name="status"),
        CheckConstraint("decision_scope IN ('project', 'organisation')", name="decision_scope"),
        Index("ix_model_requests_org_id_status", "org_id", "status"),
        Index(
            "uq_model_requests_pending",
            "entry_id",
            "project_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    entry_id: Mapped[str] = mapped_column(ForeignKey("model_catalogue.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    #: The email of the person who asks.
    requested_by: Mapped[str] = mapped_column(String(320))
    reason: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    #: In `report` and `off`, the sentence `enforce` would have refused the request with.
    data_warning: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: `project` (a grant) or `organisation` (the entry enabled), on an approved request.
    decision_scope: Mapped[str | None] = mapped_column(String(16), nullable=True)
