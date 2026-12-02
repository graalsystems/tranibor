# SPDX-License-Identifier: Apache-2.0
"""The register of a knowledge base's conflicts (S88-08, ADR 0246 §7).

A conflict is two passages of ONE base that a judge found incompatible, each kept with its exact sentence.
Its `key` is the digest of the two `(document, quote)` pairs in sorted order: the same conflict found again
is the same row, and a person's decision stands while both quotes stand. The platform closes a conflict only
when a quote is gone from its document (`resolved`); people dismiss or accept it, with a reason.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin, TimestampMixin

CONFLICT_STATES = ("open", "dismissed", "accepted", "resolved")
CONFLICT_VERDICTS = ("contradiction", "outdated")


class KnowledgeConflict(Base, PkMixin, TimestampMixin):
    """Two passages of one base that cannot both hold; `state`: open | dismissed | accepted | resolved."""

    __tablename__ = "knowledge_conflicts"
    __table_args__ = (
        UniqueConstraint("knowledge_base_id", "key", name="uq_knowledge_conflicts_key"),
        CheckConstraint(
            "state IN ('open', 'dismissed', 'accepted', 'resolved')", name="ck_knowledge_conflicts_state"
        ),
        CheckConstraint("verdict IN ('contradiction', 'outdated')", name="ck_knowledge_conflicts_verdict"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), index=True
    )
    #: sha256 of the two sorted `(document id, quote)` pairs
    key: Mapped[str] = mapped_column(String(80))
    #: the documents, kept by id while they exist; their names are kept apart for a resolved conflict
    document_a_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    document_b_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filename_a: Mapped[str] = mapped_column(String(255))
    filename_b: Mapped[str] = mapped_column(String(255))
    section_a: Mapped[str] = mapped_column(String(500), default="")
    section_b: Mapped[str] = mapped_column(String(500), default="")
    #: each side's exact sentence, as it occurs in its document
    quote_a: Mapped[str] = mapped_column(Text)
    quote_b: Mapped[str] = mapped_column(Text)
    #: contradiction | outdated
    verdict: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str] = mapped_column(String(300), default="")
    #: one sentence of why, from the judge
    reason: Mapped[str] = mapped_column(Text, default="")
    #: the judge's model, or `rule:<name>` for a conflict a mechanism found
    model: Mapped[str] = mapped_column(String(200), default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(16), default="open", server_default="open", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
