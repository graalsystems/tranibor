# SPDX-License-Identifier: Apache-2.0
"""Personal use in the organisation's cost report: a total for everyone, named to its person alone
(ADR 0344 §9, ADR 0348 §7).

**What is personal.** A ledger line booked in a member's space: their discussions (the one about a team
project too, ADR 0348 §11: that project reads an amount and a count, never who), what runs in their name,
their assistants' tasks. And a line that names a person and no project any more: what an erased space leaves
(an erased project's code session cannot be told from it, so it counts as personal too). Every other line is
a team's.

**What another reader gets of it.** Never anything that could point to one person, unless `MINIMUM_PEOPLE`
people are behind it:

- by person, one row, `Personal use`;
- by project, work item, run or code session, one row, `Spaces`;
- by agent, workflow or assistant, under its name only when enough people are behind that value, else in
  `Personal use`;
- narrowed to an agent, a workflow, a work item or an assistant, left out of the report altogether unless
  enough people are behind what is left.

The reader's own lines are theirs: named by person, and counted whatever the filter."""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from ..db.models import CostLedger, Project
from ..schemas import CostRow
from .assistant_usage import MINIMUM_PEOPLE
from .cost_rows import cost_rows, merged_rows

#: The row of others' personal use, and the row of what is in a space; neither is a name a reader gave.
PERSONAL_USE = "Personal use"
SPACES = "Spaces"
#: The groupings whose every value is one thing of one space (or the space, which names its owner).
ONE_SPACE_ROW = frozenset({"project", "work_item", "run", "code_session"})
#: The groupings whose values one person alone may be behind.
NAMED_WITH_ENOUGH = frozenset({"agent", "workflow", "assistant"})


def _unlinked() -> ColumnElement[bool]:
    return and_(CostLedger.project_id.is_(None), CostLedger.user_id.is_not(None))


def team_lines(org_id: str, teams: list[str], spaces: list[str]) -> list[Any]:
    """The organisation's team projects' lines, and its own (a distillation of a base with no owning
    project, ADR 0092): never a space's, nor what an erased one left."""
    return [
        or_(CostLedger.project_id.in_(teams or [""]), CostLedger.org_id == org_id),
        or_(CostLedger.project_id.is_(None), CostLedger.project_id.not_in(spaces or [""])),
        ~_unlinked(),
    ]


async def personal_rows(
    session: AsyncSession,
    *,
    org_id: str,
    spaces: list[str],
    reader: str,
    group_by: str,
    column: Any,
    filters: list[Any],
    narrowed: bool,
) -> list[CostRow]:
    """The rows `reader` gets of the organisation's personal use, to add to the teams' rows. `filters` are the
    report's own, `narrowed` says one of them names an agent, a workflow, a work item or an assistant. Called
    in the platform scope (row-level security shows a space to its owner only, ADR 0134); only sums leave."""
    # A space's line is its owner's, whether or not it names a person (an automation's run does not).
    owner = func.coalesce(Project.owner_user_id, CostLedger.user_id)
    personal = or_(CostLedger.project_id.in_(spaces or [""]), and_(_unlinked(), CostLedger.org_id == org_id))
    own = owner == reader
    other = or_(owner.is_(None), owner != reader)
    where = [personal, *filters]
    if narrowed:
        behind = await session.scalar(
            select(func.count(func.distinct(owner)))
            .select_from(CostLedger)
            .outerjoin(Project, Project.id == CostLedger.project_id)
            .where(*where, other)
        )
        if (behind or 0) < MINIMUM_PEOPLE:
            where.append(own)

    async def read(*more: Any, by: Any = column, key: str | None = None) -> list[CostRow]:
        return await cost_rows(session, where=[*where, *more], column=by, joined=Project, key=key)

    if group_by in ONE_SPACE_ROW:
        return await read(key=SPACES)
    if group_by == "person":
        return merged_rows(await read(own, key=reader), await read(other, key=PERSONAL_USE))
    if group_by not in NAMED_WITH_ENOUGH:
        return await read()
    enough = (
        (
            await session.execute(
                select(column)
                .select_from(CostLedger)
                .outerjoin(Project, Project.id == CostLedger.project_id)
                .where(*where, other, column.is_not(None))
                .group_by(column)
                .having(func.count(func.distinct(owner)) >= MINIMUM_PEOPLE)
            )
        )
        .scalars()
        .all()
    )
    rows = merged_rows(await read(own), await read(other, column.in_(enough)))
    rest = or_(column.is_(None), column.not_in(enough))
    return merged_rows(rows, await read(other, rest, key=PERSONAL_USE))
