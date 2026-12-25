# SPDX-License-Identifier: Apache-2.0
"""Moving originals between PostgreSQL and the object store, and deleting the objects nothing names
(ADR 0365). Platform work: every session here sees every organisation.

One document per transaction, its row locked: a stopped move leaves each document wholly in one place, and
running it again takes what is left.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core import utcnow

from ..db.models import KnowledgeDocument, Organization
from ..db.models.object_deletions import ObjectDeletion
from ..db.session import session_scope
from ..logging import get_logger
from ..object_store import object_store
from .originals import OriginalUnavailableError, key_for, put, read

logger = get_logger("tranibor.originals")

SWEEP_BATCH = 500
#: The longest wait before a refused deletion is asked again: how long an erased original may stay once a
#: store that was down is back.
RETRY_MAX_MINUTES = 10


@dataclass
class Report:
    """What a move did, or would do."""

    documents: int = 0
    bytes: int = 0
    failed: list[str] = field(default_factory=list)


def _waiting(back: bool, orgs: list[str]) -> list[Any]:
    document = KnowledgeDocument
    where: list[Any] = [document.object_key.is_not(None) if back else document.content.is_not(None)]
    if orgs:
        where.append(document.org_id.in_(select(Organization.id).where(Organization.slug.in_(orgs))))
    return where


async def plan(*, back: bool = False, orgs: list[str] | None = None) -> Report:
    """What a move would take: documents and their bytes."""
    async with session_scope(orgs="*") as session:
        count, size = (
            await session.execute(
                select(func.count(), func.coalesce(func.sum(KnowledgeDocument.size_bytes), 0)).where(
                    *_waiting(back, orgs or [])
                )
            )
        ).one()
    return Report(int(count), int(size))


async def move(
    *, back: bool = False, orgs: list[str] | None = None, batch: int = 50, limit: int = 0
) -> Report:
    """Move originals to the object store (`back`: out of it), `limit` documents at most (0: all).

    A document that fails is named in the report and left where it was; the others go on."""
    report, after = Report(), ""
    while True:
        async with session_scope(orgs="*") as session:
            ids = list(
                (
                    await session.execute(
                        select(KnowledgeDocument.id)
                        .where(*_waiting(back, orgs or []), KnowledgeDocument.id > after)
                        .order_by(KnowledgeDocument.id)
                        .limit(batch)
                    )
                ).scalars()
            )
        for document_id in ids:
            if limit and report.documents >= limit:
                return report
            try:
                moved = await (_restore(document_id) if back else _move(document_id))
            except Exception as error:
                logger.warning("originals.move_failed", document=document_id, error=str(error)[:300])
                report.failed.append(f"{document_id}: {type(error).__name__}: {error}"[:300])
                continue
            if moved is not None:
                report.documents += 1
                report.bytes += moved
        if len(ids) < batch:
            return report
        after = ids[-1]


async def _move(document_id: str) -> int | None:
    """One original into the store, read back and compared before the column is cleared."""
    d = KnowledgeDocument
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(d.org_id, d.mime, d.content, d.updated_at).where(d.id == document_id).with_for_update()
            )
        ).first()
        if row is None or row.content is None:
            return None
        data, key = bytes(row.content), key_for(row.org_id)
        digest = hashlib.sha256(data).hexdigest()
        await put(session, key, data, row.mime)
        if hashlib.sha256(await object_store().get(key)).hexdigest() != digest:
            raise OriginalUnavailableError("read back, the object differs from the column: nothing cleared")
        cleared = await session.execute(
            update(d)
            .where(d.id == document_id, d.updated_at == row.updated_at)
            .values(content=None, object_key=key, content_sha256=digest, updated_at=d.updated_at)
        )
        return len(data) if cleared.rowcount else None  # type: ignore[attr-defined]


async def _restore(document_id: str) -> int | None:
    """One original back into its column, its digest checked; the trigger then lists the object."""
    d = KnowledgeDocument
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(d.org_id, d.content, d.object_key, d.content_sha256)
                .where(d.id == document_id)
                .with_for_update()
            )
        ).first()
        if row is None or row.object_key is None:
            return None
        data = await read(row.org_id, row.content, row.object_key, row.content_sha256)
        await session.execute(
            update(d)
            .where(d.id == document_id)
            .values(content=data, object_key=None, content_sha256=None, updated_at=d.updated_at)
        )
        return len(data or b"")


async def sweep(*, batch: int = SWEEP_BATCH) -> int:
    """Delete the objects that are due and that no document names; returns how many were deleted.

    A store that refuses one keeps its row, tried again later: `RETRY_MAX_MINUTES` apart at most, for ever."""
    deleted = 0
    while True:
        async with session_scope(orgs="*") as session:
            due = (
                await session.execute(
                    select(ObjectDeletion.id, ObjectDeletion.key, ObjectDeletion.attempts)
                    .where(or_(ObjectDeletion.not_before.is_(None), ObjectDeletion.not_before <= utcnow()))
                    .order_by(ObjectDeletion.id)
                    .limit(batch)
                )
            ).all()
            named = set(
                (
                    await session.execute(
                        select(KnowledgeDocument.object_key).where(
                            KnowledgeDocument.object_key.in_([entry.key for entry in due])
                        )
                    )
                ).scalars()
            )
        # No transaction held while the store is asked. A key is never reused, and nothing names again a key
        # that no row names once its put's grace period is over.
        done: list[int] = []
        refused: list[tuple[int, int]] = []
        for entry_id, key, attempts in due:
            if not key.startswith("knowledge/"):
                # Never an artifact or an export, whatever the table says: the row goes, the object stays.
                logger.error("originals.delete_refused", key=key)
            elif key not in named:
                try:
                    await object_store().delete(key)
                except ObjectStoreError as error:
                    logger.warning("originals.delete_failed", key=key, error=str(error)[:300])
                    refused.append((entry_id, attempts))
                    continue
                deleted += 1
            done.append(entry_id)
        async with session_scope(orgs="*") as session:
            await session.execute(delete(ObjectDeletion).where(ObjectDeletion.id.in_(done)))
            for entry_id, attempts in refused:
                wait = timedelta(minutes=min(2 ** min(attempts, 11), RETRY_MAX_MINUTES))
                await session.execute(
                    update(ObjectDeletion)
                    .where(ObjectDeletion.id == entry_id)
                    .values(attempts=attempts + 1, not_before=utcnow() + wait)
                )
        if len(due) < batch:
            return deleted


async def sweep_loop(interval_s: float) -> None:
    """The API's loop: deletions reach the store within `interval_s` of their commit."""
    while True:
        try:
            await sweep()
        except Exception as error:
            logger.warning("originals.sweep_failed", error=str(error)[:300])
        await asyncio.sleep(interval_s)
