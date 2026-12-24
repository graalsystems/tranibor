# SPDX-License-Identifier: Apache-2.0
"""The rows of a cost report: ledger lines summed by one value, and two sets of rows added together."""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import CostLedger, Project
from ..schemas import CostRow


async def cost_rows(
    session: AsyncSession,
    *,
    where: list[Any],
    column: Any,
    joined: Any = None,
    key: str | None = None,
    subjects: bool = False,
) -> list[CostRow]:
    """The ledger lines of `where`, one row per value of `column`; with `joined`, outer joined to the line's
    project, for a column that reads it; with `key`, one row of that name for them all (none when there is no
    line). With `subjects`, a row whose discussion lines are all about one project names it
    (`subject_project`, ADR 0348 §11): for the report of a space, read by its owner, never for the
    organisation's (its administrator reads amounts and counts only)."""
    if key is not None:
        column = literal(key)
    query = select(
        column.label("key"),
        func.sum(CostLedger.cost_usd),
        func.sum(CostLedger.cost_eur),
        func.sum(CostLedger.tokens_in),
        func.sum(CostLedger.tokens_out),
        func.sum(CostLedger.tokens_cached),
        func.sum(CostLedger.tokens_cache_write),
        func.sum(CostLedger.tokens_cache_write_1h),
        func.count(CostLedger.id),
        # What an imported demonstration history contributes to the line (ADR 0216): never measured.
        func.sum(case((CostLedger.imported.is_(True), CostLedger.cost_usd), else_=0.0)),
        # The projects the row's discussion lines are about, and its discussion lines about none.
        func.count(func.distinct(CostLedger.subject_project_id)),
        func.min(CostLedger.subject_project_id),
        func.sum(
            case(
                (CostLedger.session_id.is_not(None) & CostLedger.subject_project_id.is_(None), 1),
                else_=0,
            )
        ),
    ).select_from(CostLedger)
    if joined is not None:
        query = query.outerjoin(joined, joined.id == CostLedger.project_id)
    query = query.where(*where)
    if key is None:
        query = query.group_by(column).order_by(column)
    rows = [row for row in (await session.execute(query)).all() if row[8]]
    report_rows = [
        CostRow(
            key=str(row[0] if row[0] is not None else "—"),
            cost_usd=round(float(row[1] or 0), 6),
            cost_eur=round(float(row[2] or 0), 6),
            tokens_in=int(row[3] or 0),
            tokens_out=int(row[4] or 0),
            tokens_cached=int(row[5] or 0),
            tokens_cache_write=int(row[6] or 0),
            tokens_cache_write_1h=int(row[7] or 0),
            runs=int(row[8] or 0),
            imported_usd=round(float(row[9] or 0), 6),
            subject_project=str(row[11]) if subjects and row[10] == 1 and not row[12] else None,
        )
        for row in rows
    ]
    if subjects:
        await _subject_slugs(session, report_rows)
    return report_rows


async def _subject_slugs(session: AsyncSession, rows: list[CostRow]) -> None:
    """A row's subject is named by the project's slug, read in the reader's own scope: a project they can
    no longer read is not named."""
    ids = {row.subject_project for row in rows if row.subject_project}
    if not ids:
        return
    found = (await session.execute(select(Project.id, Project.slug).where(Project.id.in_(ids)))).all()
    slugs = {str(project_id): str(slug) for project_id, slug in found}
    for row in rows:
        if row.subject_project:
            row.subject_project = slugs.get(row.subject_project)


def merged_rows(rows: list[CostRow], more: list[CostRow], *, by_day: bool = False) -> list[CostRow]:
    """`more` added to `rows`, line by line where their keys meet (a person who spent in a team project and in
    their space is one line)."""
    lines = {row.key: row for row in rows}
    for row in more:
        line = lines.get(row.key)
        if line is None:
            lines[row.key] = row
            continue
        line.cost_usd = round(line.cost_usd + row.cost_usd, 6)
        line.cost_eur = round(line.cost_eur + row.cost_eur, 6)
        line.imported_usd = round(line.imported_usd + row.imported_usd, 6)
        for count in (
            "tokens_in",
            "tokens_out",
            "tokens_cached",
            "tokens_cache_write",
            "tokens_cache_write_1h",
        ):
            setattr(line, count, getattr(line, count) + getattr(row, count))
        line.runs += row.runs
    merged = list(lines.values())
    return sorted(merged, key=lambda row: row.key) if by_day else merged
