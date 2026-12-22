# SPDX-License-Identifier: Apache-2.0
"""The pages of a knowledge base that OCR read (ADR 0354 §7).

A page is read once: its row is kept by the file's digest, the page's number, the model and its version, and
the digest of the settings that shape the reading (the languages). Converting the same file again, in the same
base, reads its text here and pays nothing; a new model, a new version or new languages read it afresh. A row
keeps what a reading cost, so a base's OCR spend of the month is a sum over its rows.
"""

from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin, TimestampMixin


class KnowledgeOcrPage(Base, PkMixin, TimestampMixin):
    """A page one OCR model read, with or without text: an unread page (`error`) is not read again either."""

    __tablename__ = "knowledge_ocr_pages"
    __table_args__ = (
        UniqueConstraint(
            "knowledge_base_id", "digest", "page", "model", "model_version", "settings_digest",
            name="uq_knowledge_ocr_pages_reading",
        ),
    )  # fmt: skip

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), index=True
    )
    #: sha256 of the file, as `knowledge_documents.digest`: the reading outlives a document deleted and added
    digest: Mapped[str] = mapped_column(String(80))
    #: 1-based
    page: Mapped[int] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(200))
    model_version: Mapped[str] = mapped_column(String(64))
    #: sha256 of what else shapes the reading (the languages), so that a change reads the page again
    settings_digest: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text, default="")
    #: the model's own confidence, 0-100, when it gives one
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: why the page has no text: a confidence under the floor, a model's failure
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
