# SPDX-License-Identifier: Apache-2.0
"""An administrator grants a service connector's reads to named members' automations (ADR 0334 §10,
S102-09)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class AutomationGrant(Base, PkMixin, TimestampMixin):
    """Read operations of a connector that answers under its own identity only, granted by an organisation
    administrator to named members and groups for their recipes: each operation with an optional argument
    constraint (ADR 0128's grammar, `{name, arguments}`), until `expires_at` (at most a year after it was
    granted) or until it is revoked (`revoked_at`). A write is never granted. A row is never deleted by a
    revocation: the audit and the refusals read it. It goes with its connector."""

    __tablename__ = "automation_grants"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    connector_id: Mapped[str] = mapped_column(ForeignKey("org_connectors.id", ondelete="CASCADE"), index=True)
    #: `[{"name": <operation>, "arguments": <JSON Schema> | null}]`: the read operations granted.
    operations: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    #: The members granted by name (user ids).
    user_ids: Mapped[list[str]] = mapped_column(Json, default=list)
    #: The groups granted (the identity provider's names, as a connector's `user_groups`).
    groups: Mapped[list[str]] = mapped_column(Json, default=list)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The address of the administrator who granted it.
    granted_by: Mapped[str] = mapped_column(String(320))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
