# SPDX-License-Identifier: Apache-2.0
"""The organisation's policy for its members' spaces (ADR 0348 §6, S105-05)."""

from __future__ import annotations

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin, TimestampMixin


class OrgSpacePolicy(Base, PkMixin, TimestampMixin):
    """What an organisation allows in every member's space: who may spend there, the monthly cap per person
    (across every installation, task and automation of their space) and the cap of one run, the network,
    memory, a personal runner, a lent subscription, a search engine that may reuse queries, and how long
    runs, discussions and a frozen space are kept.

    One row per organisation; an organisation without one reads the defaults (`services.space_policy`). Each
    space's own `policies` row is derived from it (network, memory, the personal runner)."""

    __tablename__ = "org_space_policies"
    __table_args__ = (UniqueConstraint("org_id", name="uq_org_space_policies_org_id"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    #: Groups of the organisation or of the identity provider, or `@members` for every member (ADR 0236).
    audience_groups: Mapped[list[str]] = mapped_column(default=lambda: ["@members"])
    #: The monthly cap per person, in USD; NULL: none.
    month_cap_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: The cap of one run in a space, in USD; NULL: the task's or recipe's own.
    run_cap_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: `sandbox.network.allow_domains` and `deny_domains` of every space's policy.
    allow_domains: Mapped[list[str]] = mapped_column(default=list)
    deny_domains: Mapped[list[str]] = mapped_column(default=list)
    memory_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    personal_runner_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    lent_subscription_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    #: Whether a space's web search may go through an engine that reuses queries, or does not say whether
    #: it does; never wider than the organisation's ceiling (ADR 0386).
    search_query_reuse_allowed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    run_retention_days: Mapped[int] = mapped_column(Integer, default=90)
    #: NULL: the installation's retention of a discussion.
    discussion_retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frozen_retention_days: Mapped[int] = mapped_column(Integer, default=30)
    updated_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
