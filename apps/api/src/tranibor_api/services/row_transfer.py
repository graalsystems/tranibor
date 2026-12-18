# SPDX-License-Identifier: Apache-2.0
"""Re-pointing the rows that name one person to another, with a tally (ADR 0325).

Used when two accounts of one person are merged: each table's module decides what moves and calls `transfer`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement


class Tally:
    """What a merge did, per table: `moved`, `dropped` (the target already held the same, or a credential
    ended) and `kept` (left on the source, which stays as a retired row)."""

    def __init__(self) -> None:
        self.moved: dict[str, int] = {}
        self.dropped: dict[str, int] = {}
        self.kept: dict[str, int] = {}

    def add(self, bucket: dict[str, int], table: str, count: int = 1) -> None:
        if count:
            bucket[table] = bucket.get(table, 0) + count


async def transfer(
    session: AsyncSession,
    tally: Tally,
    model: Any,
    column: str,
    people: tuple[str, str],
    *,
    key: tuple[str, ...] = (),
    conflict_keeps: bool = False,
    where: ColumnElement[bool] | None = None,
) -> None:
    """Re-point the rows of `model` whose `column` is `source`. A row whose `key` the target already holds
    is dropped (the target's wins), or left on the source with `conflict_keeps` (what is worth more than a
    duplicate: a personal space, a runner, a memory)."""
    source, target = people
    table = model.__tablename__
    criteria = [getattr(model, column) == source]
    if where is not None:
        criteria.append(where)
    rows = list((await session.execute(select(model).where(*criteria))).scalars())
    if not rows:
        return
    held: set[tuple[Any, ...]] = set()
    if key:
        target_criteria = [getattr(model, column) == target]
        if where is not None:
            target_criteria.append(where)
        held = {
            tuple(getattr(row, name) for name in key)
            for row in (await session.execute(select(model).where(*target_criteria))).scalars()
        }
    for row in rows:
        marker = tuple(getattr(row, name) for name in key)
        if key and marker in held:
            if conflict_keeps:
                tally.add(tally.kept, table)
            else:
                await session.delete(row)
                tally.add(tally.dropped, table)
            continue
        setattr(row, column, target)
        held.add(marker)
        tally.add(tally.moved, table)
    await session.flush()
