# SPDX-License-Identifier: Apache-2.0
"""Objects of the object store that may have to go (ADR 0365), and what writes them down.

A row says: delete the object at `key`, unless a document still names it. The database writes one in the
transaction that removes or replaces a document's `object_key` (a key of that document's organisation), so
every path that deletes a document is covered, cascades included, and a rolled-back deletion leaves none. The
API writes one BEFORE it puts an object, due after a grace period, so that a put whose transaction never
commits leaves no orphan.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Integer, String, event, func
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base


class ObjectDeletion(Base):
    """One object to delete once nothing names it; `not_before` null: due now."""

    __tablename__ = "object_deletions"
    #: whatever writes here, the sweeper is only ever asked for an original: never an artifact or an export
    __table_args__ = (CheckConstraint("key LIKE 'knowledge/%'", name="knowledge_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(200))
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


#: SQLite's triggers, as the migration writes them for it; `create_all()` lays them through the event below.
SQLITE_TRIGGERS: tuple[str, ...] = (
    "CREATE TRIGGER IF NOT EXISTS knowledge_documents_object_deleted AFTER DELETE ON knowledge_documents "
    "FOR EACH ROW WHEN OLD.object_key LIKE 'knowledge/' || OLD.org_id || '/%' "
    "BEGIN INSERT INTO object_deletions (key) VALUES (OLD.object_key); END",
    "CREATE TRIGGER IF NOT EXISTS knowledge_documents_object_replaced AFTER UPDATE OF object_key "
    "ON knowledge_documents FOR EACH ROW WHEN OLD.object_key LIKE 'knowledge/' || OLD.org_id || '/%' "
    "AND OLD.object_key IS NOT NEW.object_key "
    "BEGIN INSERT INTO object_deletions (key) VALUES (OLD.object_key); END",
)


@event.listens_for(Base.metadata, "after_create")
def _lay_the_sqlite_triggers(_metadata: Any, connection: Connection, **_kw: Any) -> None:
    if connection.dialect.name == "sqlite":
        for statement in SQLITE_TRIGGERS:
            connection.exec_driver_sql(statement)
