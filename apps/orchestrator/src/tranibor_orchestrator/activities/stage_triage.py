# SPDX-License-Identifier: Apache-2.0
"""What a triage step sees of the project's open work items (#3251).

A triage's `duplicate_of` is filled from what the triager can see, and it saw only the memory's neighbours:
four work items for one dependency advisory were each triaged "no duplicate found". The triage's context
pack now lists the project's open work items, newest first, as related items (key, title, state, and what
filed it), so that a duplicate can be named by its key. A work item marked as restricted (ADR 0114) is never
listed to another work item's agent.
"""

from __future__ import annotations

from typing import Any

from tranibor_contracts import ContextPack

from .findings import open_items_of

#: The role whose context lists the open work items.
TRIAGE_ROLE = "triage"


async def with_open_items(session: Any, item: Any, pack: ContextPack, role: str) -> ContextPack:
    """The pack of a triage with the project's open work items among its related items (a key the memory
    already named keeps the memory's entry); any other role's pack as it is."""
    if role != TRIAGE_ROLE:
        return pack
    known = {related.key for related in pack.related_items}
    added = [related for related in await open_items_of(session, item) if related.key not in known]
    return pack.model_copy(update={"related_items": [*pack.related_items, *added]}) if added else pack


__all__ = ["TRIAGE_ROLE", "with_open_items"]
