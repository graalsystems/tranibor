# SPDX-License-Identifier: Apache-2.0
"""What the platform keeps and for how long, for the platform administrator (ADR 0358). Read-only: the
rules are the deployment's, set in its chart."""

from __future__ import annotations

from fastapi import APIRouter

from ..db.session import in_platform_scope
from ..deps import Config, Db, Me, require_platform_admin
from ..schemas.data_retention import DataCompaction, DataRetention, DataRetentionKind
from ..services import data_retention

router = APIRouter(tags=["admin"])


@router.get("/platform/data-retention", response_model=DataRetention, operation_id="getDataRetention")
async def get_data_retention(session: Db, principal: Me, settings: Config) -> DataRetention:
    """Each kind of data: its size, its rows, its oldest entry, its rule and what the last pass removed."""
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        found = await data_retention.stats(session, settings)
        compaction = await data_retention.last_compaction(session)
    return DataRetention(
        items=[
            DataRetentionKind(
                kind=item.kind,
                days=item.days,
                min_days=item.min_days,
                size_bytes=item.size_bytes,
                rows=item.rows,
                oldest=item.oldest,
                last_pass_at=item.last_pass_at,
                last_deleted=item.last_deleted,
                last_failed=item.last_failed,
            )
            for item in found
        ],
        compaction=DataCompaction(
            enabled=settings.data_compaction,
            after_hours=settings.data_compaction_after_hours,
            last_pass_at=compaction[0],
            last_deleted=compaction[1],
            last_failed=compaction[2],
        ),
    )
