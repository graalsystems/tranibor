# SPDX-License-Identifier: Apache-2.0
"""What runs in the person's name (`space_automations`): theirs alone, an administrator included."""

from __future__ import annotations

from .. import space_automations
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import ranked


async def _own(who: Asker) -> list[Named]:
    rows = await space_automations.named_by(who.session, who.principal, who.organisation)
    return [
        Named("automation", ref, title, detail=trigger, row=(trigger, enabled))
        for ref, title, trigger, enabled in rows
    ]


class _Automations:
    kind = "automation"
    inside: frozenset[str] = frozenset()
    reader = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        return ranked(query.words, [(one, (one.title,), False) for one in await _own(who)], query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        return next((one for one in await _own(who) if one.ref == ref), None)

    async def describe(self, who: Asker, named: Named) -> str:
        trigger, enabled = named.row
        state = "on" if enabled else "off"
        return f"Automation {named.title}\nruns: {trigger}\nswitched {state}"[:DESCRIBED_MAX]


KIND = _Automations()
