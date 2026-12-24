# SPDX-License-Identifier: Apache-2.0
"""The audit log as a file (ADR 0357): the list's filters and scope, streamed in keyset batches, capped,
and itself audited before the first byte leaves.

Not the SIEM export (`tranibor_api.audit_export`, ADR 0207), which ships the chains with their hashes."""

from __future__ import annotations

import csv
import heapq
import io
import json
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from itertools import islice
from typing import Any, Literal

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit import record
from ..db.models import AuditLog, User
from ..db.session import in_platform_scope, name_the_user, session_scope
from ..rbac import Principal
from .audit_reading import AuditAccess, AuditFilters, Row, entry_of, page_of

#: The most entries one file holds: the newest. Beyond it, narrow the dates and export again.
MAX_ROWS = 100_000
#: How many entries one read of the stream holds in memory.
BATCH = 1_000
Format = Literal["csv", "ndjson"]
MEDIA_TYPES: dict[str, str] = {"csv": "text/csv; charset=utf-8", "ndjson": "application/x-ndjson"}
COLUMNS = (
    "id",
    "ts",
    "org",
    "actor_kind",
    "actor_id",
    "actor_email",
    "actor_name",
    "actor_withheld",
    "action",
    "target_type",
    "target_id",
    "payload",
)
#: What makes a spreadsheet run a cell as a formula.
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class Export:
    filters: AuditFilters
    rows: int
    truncated: bool


async def _count(
    session: AsyncSession, access: AuditAccess, filters: AuditFilters
) -> tuple[Counter[str | None], bool]:
    """How many entries the file will hold per organisation (`None`: the platform), and whether the cap
    cut it. Only the keys are read."""

    async def keys(rows: ColumnElement[bool]) -> list[Any]:
        query = (
            select(AuditLog.ts, AuditLog.id, AuditLog.org_id)
            .where(rows, *filters.clauses(access.reader))
            .order_by(AuditLog.ts.desc(), AuditLog.id.desc())
            .limit(MAX_ROWS + 1)
        )
        return list((await session.execute(query)).all())

    organisations = await keys(access.organisation_rows()) if access.org_ids else []
    platform: list[Any] = []
    if access.reads_platform:
        async with in_platform_scope(session):
            platform = await keys(access.platform_rows())
    merged = heapq.merge(organisations, platform, key=lambda row: (row[0], row[1]), reverse=True)
    counts: Counter[str | None] = Counter(row[2] for row in islice(merged, MAX_ROWS))
    return counts, len(organisations) + len(platform) > MAX_ROWS


async def _filters_to_record(session: AsyncSession, filters: AuditFilters, rows: int) -> dict[str, Any]:
    """The filters as the log may keep them: it cannot be erased, so nothing a person typed goes in. A
    value that matched entries is a name the platform itself wrote; anything else is only said to have
    been set, and searched words always."""
    kept: dict[str, Any] = {}
    if filters.action:
        kept["action_filter"] = filters.action if rows else True
    if filters.target_type:
        kept["target_type_filter"] = filters.target_type if rows else True
    if filters.actor:
        person = (
            await session.execute(
                select(User.id).where(
                    or_(User.id == filters.actor, func.lower(User.email) == filters.actor.lower())
                )
            )
        ).scalar_one_or_none()
        kept["actor_filter"] = person or True
    if filters.person:
        kept["person_filter"] = filters.person if rows else True
    if filters.since:
        kept["since"] = filters.since.isoformat()
    if filters.until:
        kept["until"] = filters.until.isoformat()
    if filters.q:
        kept["searched"] = True
    return kept


async def prepare(
    session: AsyncSession,
    principal: Principal,
    access: AuditAccess,
    filters: AuditFilters,
    format_: Format,
) -> Export:
    """Count the file and audit the export, in the request's transaction: it commits before the response
    starts, so a download cut short is on record too."""
    # What is written from now on, this export's own entries first, is not part of the file.
    now = utcnow()
    bounded = replace(filters, until=min(filters.until, now) if filters.until else now)
    counts, truncated = await _count(session, access, bounded)
    total = sum(counts.values())
    kept = await _filters_to_record(session, filters, total)
    chains: list[str | None] = list(access.org_ids)
    if access.platform_admin or counts[None]:
        chains.append(None)
    async with in_platform_scope(session):
        for org_id in chains:
            await record(
                session,
                principal,
                "audit.export",
                org_id=org_id,
                target_type="audit_log",
                format=format_,
                rows=counts[org_id],
                truncated=truncated,
                **kept,
            )
        await session.flush()
    return Export(filters=bounded, rows=total, truncated=truncated)


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(_FORMULA) else text


def _csv_line(values: list[Any]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer).writerow([_cell(value) for value in values])
    return buffer.getvalue()


def _line(row: Row, format_: Format, reader: str) -> str:
    entry = entry_of(*row, reader=reader).model_dump(mode="json")
    if format_ == "ndjson":
        return json.dumps(entry, ensure_ascii=False) + "\n"
    entry["payload"] = json.dumps(entry["payload"], ensure_ascii=False, sort_keys=True)
    return _csv_line([entry[column] for column in COLUMNS])


async def stream(
    principal: Principal, access: AuditAccess, export: Export, format_: Format
) -> AsyncIterator[str]:
    """The file, a batch at a time. The request's session is closed by now: each batch opens its own, with
    the request's scope."""
    from ..deps import Page  # `deps` imports the services

    if format_ == "csv":
        yield _csv_line(list(COLUMNS))
    left, cursor = export.rows, None
    while left > 0:
        async with session_scope(orgs=list(principal.org_roles)) as session:
            await name_the_user(session, principal.user_id)
            window, meta = await page_of(
                session, access, export.filters, Page(cursor=cursor, limit=min(BATCH, left))
            )
            chunk = "".join(_line(row, format_, access.reader) for row in window)
        if not window:
            return
        yield chunk
        left -= len(window)
        cursor = meta.next_cursor
        if cursor is None:
            return
