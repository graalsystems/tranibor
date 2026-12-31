# SPDX-License-Identifier: Apache-2.0
"""The rows of what lives under a work item, those the person reads only (ADR 0114): a marked one is neither
listed, counted nor hinted at."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...db.models import WorkItem
from ...knowledge.marked import readable_ids
from .base import Asker
from .matching import SCAN, STEP


async def first_readable(
    who: Asker, query: Any, item_of: Callable[[Any], WorkItem | None], limit: int
) -> tuple[list[Any], bool]:
    """The first `limit` rows of `query` whose work item (`item_of`; none: always read) the person reads, and
    whether another follows. The mark has no SQL clause: what the answer needs is read first, since a row
    carries whole objects (a run its result, a work item its documents), then `STEP` more at a time, `SCAN`
    at most, when marked rows were left out."""
    found: list[Any] = []
    offset, step = 0, limit + 1
    while offset < SCAN:
        rows = (await who.session.execute(query.offset(offset).limit(step))).all()
        items = [item for row in rows if (item := item_of(row)) is not None]
        seen = await readable_ids(who.session, who.principal, items, who.organisation.id)
        found += [row for row in rows if (item := item_of(row)) is None or item.id in seen]
        if len(found) > limit or len(rows) < step:
            break
        offset, step = offset + step, min(STEP, SCAN - offset - step)
    return found[:limit], len(found) > limit
