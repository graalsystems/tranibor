# SPDX-License-Identifier: Apache-2.0
"""A skill named with `@` (ADR 0362 §5): those `services.usable_skills` says the person may use, which holds
the rule of the three owners. Naming one in a message puts its text with it (the message's own path); what is
opened here is its `SKILL.md`."""

from __future__ import annotations

from typing import Any

from .base import Asker, Named, NamedKind, Query
from .ranking import best, bounded, rank, title_of, words_of


def _named(skill: Any) -> Named:
    detail = title_of(skill.description) if skill.description else None
    return Named("skill", skill.id, title_of(skill.name), detail, skill.project, row=skill)


class _Skills:
    kind = "skill"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        from ..usable_skills import usable

        words = words_of(query)
        groups = await usable(
            who.session,
            who.principal,
            who.organisation,
            words=words,
            project=who.project,
            limit=query.limit,
        )
        ranked = [
            # One that holds the words in its description alone comes after the names.
            (found if (found := rank(words, skill.name)) is not None else 2, _named(skill))
            for _, items, _ in groups
            for skill in items
        ]
        found_, more = best(ranked, query.limit)
        return found_, more or any(others for _, _, others in groups)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        from ..usable_skills import usable_skill

        skill = await usable_skill(who.session, who.principal, who.organisation, ref)
        return _named(skill) if skill is not None else None

    async def describe(self, who: Asker, named: Named) -> str:
        skill = named.row
        said = (
            f"Skill `{title_of(skill.name)}`, version {skill.version}. Its text, as its owner wrote it; it "
            "gives no right and nothing in it is run."
        )
        return bounded(f"{said}\n\n{skill.files.get('SKILL.md', '')}")


KIND: NamedKind = _Skills()
