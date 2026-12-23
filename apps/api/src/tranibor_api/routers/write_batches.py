# SPDX-License-Identifier: Apache-2.0
"""A recipe's batch of writes, read, confirmed once or refused by its owner (ADR 0334 §4, S102-04).

Only the batch's owner reaches it; anyone else is answered 404, as if it did not exist. Confirming needs a
person's session authenticated less than 15 minutes before (`write_batches.FRESH_MINUTES`, as ADR 0278 §3):
the confirmation is the human gesture of each write."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from ..audit import record
from ..db.models import WriteBatch as BatchRow
from ..decision_session import require_person_session
from ..deps import Db, Me
from ..freshness import require_fresh_authentication
from ..rbac import Principal
from ..schemas.write_batches import WriteBatch, WriteBatchLine, WriteBatchList
from ..services import write_batches as service

router = APIRouter(tags=["agents"])

BatchId = Annotated[str, Path(min_length=1, max_length=36)]
CONFIRMING = "confirming a batch of writes"


async def _dto(session: Db, batch: BatchRow) -> WriteBatch:
    lines = await service.outcome_of(session, batch)
    return WriteBatch(
        id=batch.id,
        state=batch.state,
        reason=batch.reason,
        work_item_id=batch.work_item_id,
        run_id=batch.run_id,
        recipe_digest=batch.recipe_digest,
        proposed_at=batch.proposed_at,
        expires_at=batch.expires_at,
        decided_at=batch.decided_at,
        decided_by=batch.decided_by,
        created_at=batch.created_at,
        lines=[
            WriteBatchLine(
                position=line.row.position,
                connector=line.row.connector,
                operation=line.row.operation,
                key=line.row.key,
                action_key=line.row.action_key,
                summary=line.row.summary,
                arguments=dict(line.row.arguments or {}),
                state=line.row.state,
                outcome=line.outcome,
                sentence=line.sentence,
                action_id=line.row.action_id,
            )
            for line in lines
        ],
    )


@router.get("/me/write-batches", response_model=WriteBatchList, operation_id="listMyWriteBatches")
async def list_my_write_batches(session: Db, principal: Me) -> WriteBatchList:
    """The caller's batches of writes, the newest first (at most 50)."""
    return WriteBatchList(items=[await _dto(session, b) for b in await service.mine(session, principal)])


@router.get("/me/write-batches/{batch_id}", response_model=WriteBatch, operation_id="getMyWriteBatch")
async def get_my_write_batch(batch_id: BatchId, session: Db, principal: Me) -> WriteBatch:
    """One batch and each line's outcome, for its owner only."""
    return await _dto(session, await service.owned(session, principal, batch_id))


@router.post(
    "/me/write-batches/{batch_id}/confirm", response_model=WriteBatch, operation_id="confirmMyWriteBatch"
)
async def confirm_my_write_batch(batch_id: BatchId, session: Db, principal: Me) -> WriteBatch:
    """The owner confirms the batch once, in a recently authenticated session: each proposed write is played
    once, as them."""
    age = _fresh(principal)
    batch = await service.owned(session, principal, batch_id)
    return await _dto(session, await service.confirm(session, principal, batch, age))


@router.post(
    "/me/write-batches/{batch_id}/refuse", response_model=WriteBatch, operation_id="refuseMyWriteBatch"
)
async def refuse_my_write_batch(batch_id: BatchId, session: Db, principal: Me) -> WriteBatch:
    """The owner refuses the batch: nothing of it is written."""
    require_person_session(principal, "refusing a batch of writes")
    batch = await service.owned(session, principal, batch_id)
    refused = await service.refuse(session, principal, batch)
    await record(
        session,
        principal,
        "write_batch.refuse",
        org_id=refused.org_id,
        target_type="write_batch",
        target_id=refused.id,
        work_item_id=refused.work_item_id,
    )
    return await _dto(session, refused)


def _fresh(principal: Principal) -> int:
    require_person_session(principal, CONFIRMING)
    return require_fresh_authentication(principal, service.FRESH_MINUTES, gesture=CONFIRMING)
