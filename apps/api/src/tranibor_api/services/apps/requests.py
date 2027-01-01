# SPDX-License-Identifier: Apache-2.0
"""One gesture of an app done once, whatever the network repeats (S112-26).

The row of `app_requests` and the work are ONE transaction. The row is inserted first: a second request with
the same key waits on it (PostgreSQL waits for the transaction that holds the unique key), then reads what
the first one was answered. When the work fails or is refused, the transaction rolls back and the row goes
with it: a refusal is never kept as an answer, so a person who fixes the cause tries again, with the same key
or another.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import artifact_digest

from ...app_sessions import AppContext
from ...config import Settings
from ...db.models import AppRequest
from ...db.session import session_scope
from ...errors import ApiError

#: How long an answer is kept: far longer than a client keeps a key.
KEPT: Final = timedelta(days=7)
#: The `code` of the 409 of a key already used for something else.
KEY_REUSED: Final = "key_reused"


async def once(
    session: AsyncSession,
    ctx: AppContext,
    key: str,
    body: Mapping[str, Any],
    work: Callable[[], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """The answer of `work`, run once for this person's `key` in this installation: the same key with the same
    `body` (JSON, naming the operation) answers the first answer, with another one 409 `key_reused`."""
    # A key may be longer than the column, and is never read back.
    kept_key = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()
    digest = artifact_digest(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())
    insert = postgresql_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    claimed = (
        await session.execute(
            insert(AppRequest)
            .values(
                org_id=ctx.installation.org_id,
                installation_id=ctx.installation.id,
                user_id=ctx.principal.user_id,
                key=kept_key,
                digest=digest,
            )
            .on_conflict_do_nothing(index_elements=["installation_id", "user_id", "key"])
            .returning(AppRequest.id)
        )
    ).scalar_one_or_none()
    if claimed is None:
        row = (
            await session.execute(
                select(AppRequest.digest, AppRequest.answer).where(
                    AppRequest.installation_id == ctx.installation.id,
                    AppRequest.user_id == ctx.principal.user_id,
                    AppRequest.key == kept_key,
                )
            )
        ).one()
        if row.digest != digest or row.answer is None:
            raise ApiError(
                409,
                "Conflict",
                "this Idempotency-Key was used for another request",
                extra={"code": KEY_REUSED},
            )
        return dict(row.answer)
    answer = await work()
    stored = await session.get(AppRequest, claimed)
    assert stored is not None, "the row this transaction inserted"
    stored.answer = answer
    return answer


async def purge(settings: Settings, *, now: datetime) -> int:
    """Delete the rows of `app_requests` older than seven days.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it deleted.
    """
    async with session_scope(orgs="*") as session:
        gone = await session.execute(
            delete(AppRequest).where(AppRequest.created_at < now - KEPT).returning(AppRequest.id)
        )
        return len(gone.all())
