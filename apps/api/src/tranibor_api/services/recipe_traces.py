# SPDX-License-Identifier: Apache-2.0
"""A recipe's run keeps the result of each tool call it made (ADR 0341 §1, S102-16).

The API answers a recipe's script through the tool bridge (`routers/internal.call_tool`); right after it
booked a call, it writes the call into the run's **trace** (`record_call`): the operation, its arguments and
what it answered, masked and bounded (`tranibor_core.recipe_trace.trace_entry`), with the SHA-256 of the
arguments as the script sent them, which is what a replay matches a call by (ADR 0341 §3).

**Where it is kept.** A run's outputs are revisions of its work item (`artifacts`, ADR 0049): an inline value
in the database, a file's bytes in the object store. The trace is an inline output of the same work item,
named `trace`, one revision per call in the order they were made (its version is the call's position), never
a file: an entry is small JSON read by position, and the object store holds the bytes of documents. So the
trace has, by construction, the access and the retention of the run's outputs: read only through its
owner's run page (`automations.run`, the owner alone, 404 for anyone else), deleted with the run's outputs
by the purge of a person's task artifacts (`task_erasure.purge_task_artifacts`, the installation's
retention), by an erasure of the person or of a subject, and with its work item; it is listed in an export by
subject. The make's delivery reads only `made` and the files it lists: the trace never becomes a revision of
the person's artifact.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.recipe_trace import TRACE, cut_sentence, trace_entry

from ..db.models import ArtifactRecord, Run, WorkItem
from ..keyset import decode_cursor, encode_cursor
from ..logging import get_logger
from ..schemas import PageMeta

logger = get_logger("tranibor.recipe_traces")

__all__ = ["TRACE", "TraceCall", "call_at", "calls_page", "kept_bytes", "record_call", "recorded", "summary"]


@dataclass(frozen=True, slots=True)
class TraceCall:
    """One call of a run as its trace keeps it: masked, bounded, and why its result was cut."""

    position: int
    connector: str
    operation: str
    access: Literal["read", "write"]
    status_code: int
    arguments: dict[str, Any]
    arguments_sha256: str
    result: Any
    head: str | None
    bytes: int
    cut: Literal["call", "run"] | None
    at: str

    @property
    def tool(self) -> str:
        return f"{self.connector}__{self.operation}" if self.operation else self.connector

    @property
    def cut_sentence(self) -> str | None:
        return cut_sentence(self.cut)


def _call(row: ArtifactRecord) -> TraceCall:
    content: dict[str, Any] = row.content if isinstance(row.content, dict) else {}
    tool = str(content.get("tool") or "")
    connector, _, operation = tool.partition("__")
    cut = content.get("cut")
    arguments = content.get("arguments")
    return TraceCall(
        position=row.version,
        connector=connector,
        operation=operation,
        access="write" if content.get("access") == "write" else "read",
        status_code=int(content.get("status_code") or 0),
        arguments=dict(arguments) if isinstance(arguments, dict) else {},
        arguments_sha256=str(content.get("arguments_sha256") or ""),
        result=content.get("result"),
        head=str(content["head"]) if content.get("head") is not None else None,
        bytes=int(content.get("bytes") or 0),
        cut=cut if cut in ("call", "run") else None,
        at=str(content.get("at") or row.created_at.isoformat()),
    )


async def kept_bytes(session: AsyncSession, item_id: str) -> int:
    """What the run's trace holds so far, in bytes: what its bound is measured against."""
    found = await session.execute(
        select(func.coalesce(func.sum(ArtifactRecord.size), 0)).where(
            ArtifactRecord.work_item_id == item_id, ArtifactRecord.name == TRACE
        )
    )
    return int(found.scalar_one())


async def record_call(  # noqa: PLR0913 - one call, field by field, keyword-only
    session: AsyncSession,
    *,
    recipe: object | None,
    org_id: str,
    item: WorkItem,
    run: Run,
    tool: str,
    access: Literal["read", "write"],
    arguments: dict[str, Any],
    status_code: int,
    result: Any,
) -> None:
    """Writes one call of a recipe's run into its trace, in the transaction that books it; nothing for a run
    that is not a recipe's (`recipe` is None). A trace that cannot be written is said in the log and never
    fails the call: the script got its answer."""
    if recipe is None:
        return
    try:
        entry = trace_entry(
            tool=tool,
            access=access,
            arguments=arguments,
            status_code=status_code,
            result=result,
            kept_bytes=await kept_bytes(session, item.id),
            at=utcnow().isoformat(),
        )
        from .artifacts import record_entry

        await record_entry(session, org_id=org_id, item=item, run=run, name=TRACE, content=entry)
    except Exception as failure:
        logger.warning(
            "recipe_trace.not_recorded",
            run_id=run.id,
            work_item=item.tracker_key,
            tool=tool,
            error=type(failure).__name__,
        )


async def summary(session: AsyncSession, item_id: str) -> tuple[int, int]:
    """How many calls the run's trace holds, and its size in bytes."""
    found = await session.execute(
        select(func.count(), func.coalesce(func.sum(ArtifactRecord.size), 0)).where(
            ArtifactRecord.work_item_id == item_id, ArtifactRecord.name == TRACE
        )
    )
    count, size = found.one()
    return int(count), int(size)


async def calls_page(
    session: AsyncSession, item_id: str, *, cursor: str | None, limit: int
) -> tuple[list[TraceCall], PageMeta]:
    """One page of the run's calls, in the order they were made."""
    after = 0
    if cursor:
        (value,) = decode_cursor(cursor)[:1]
        after = value if isinstance(value, int) else 0
    rows = list(
        (
            await session.execute(
                select(ArtifactRecord)
                .where(
                    ArtifactRecord.work_item_id == item_id,
                    ArtifactRecord.name == TRACE,
                    ArtifactRecord.version > after,
                )
                .order_by(ArtifactRecord.version)
                .limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    calls = [_call(row) for row in rows[:limit]]
    return calls, PageMeta(
        has_more=more, next_cursor=encode_cursor(calls[-1].position) if more and calls else None
    )


async def call_at(session: AsyncSession, item_id: str, position: int) -> TraceCall | None:
    """The call at `position` in the run's trace, or None."""
    row = (
        await session.execute(
            select(ArtifactRecord).where(
                ArtifactRecord.work_item_id == item_id,
                ArtifactRecord.name == TRACE,
                ArtifactRecord.version == position,
            )
        )
    ).scalar_one_or_none()
    return _call(row) if row is not None else None


async def recorded(session: AsyncSession, item_id: str, tool: str, digest: str) -> TraceCall | None:
    """The first call of the run's trace made of `tool` with the arguments whose SHA-256 is `digest` (what a
    replay answers from, ADR 0341 §3), or None."""
    rows = await session.execute(
        select(ArtifactRecord)
        .where(ArtifactRecord.work_item_id == item_id, ArtifactRecord.name == TRACE)
        .order_by(ArtifactRecord.version)
    )
    for row in rows.scalars():
        call = _call(row)
        if call.tool == tool and call.arguments_sha256 == digest:
            return call
    return None
