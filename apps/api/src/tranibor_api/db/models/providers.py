# SPDX-License-Identifier: Apache-2.0
"""Model providers declared in the console (ADR 0258)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class ModelProviderRow(Base, PkMixin, TimestampMixin):
    """A provider the platform or an organisation calls for its models (ADR 0258).

    `org_id` is null for a platform provider, seen by every organisation. The key is one envelope sealed
    under the deployment's key (ADR 0058), bound by its additional data to the level, the name and the
    version, so it cannot be moved onto another provider: no plaintext, no hash, no fingerprint, and no
    column that any answer, log or audit row reads."""

    __tablename__ = "model_providers"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_model_providers_org_name"),
        Index(
            "uq_model_providers_platform_name",
            "name",
            unique=True,
            sqlite_where=text("org_id IS NULL"),
            postgresql_where=text("org_id IS NULL"),
        ),
    )

    org_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(32))
    display_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    base_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    egress_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    capabilities: Mapped[list[str]] = mapped_column(Json, default=list)
    #: `untested`, `ok` or `error`: the last test; `no_key` and `disabled` are derived.
    test_status: Mapped[str] = mapped_column(String(16), default="untested")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    nonce: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    wrapped_dek: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    dek_nonce: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    kek_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: +1 at every set; 0 when none was ever set.
    key_version: Mapped[int] = mapped_column(Integer, default=0)
    key_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    key_set_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: `gateway`: the deployment's gateway routes this provider's models (ADR 0350); `direct`: it does not.
    served_through: Mapped[str] = mapped_column(String(16), default="direct", server_default="direct")
    #: The kind's route prefixes the gateway listed at the last test or refresh (S106-21); null: unread.
    served_prefixes: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    #: What the provider said of the account behind the key at the last test; null until read.
    account: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
