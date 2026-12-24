# SPDX-License-Identifier: Apache-2.0
"""A person's artifact, their own or shared with them, named with `@` (ADR 0362 §10).

Every head comes from a door of `services.person_artifacts`; nothing here selects one. Naming it notes no
read; opening it goes through `readable_head`, so a reader's first read of a version is audited as the
console's is (ADR 0295 §11)."""

from __future__ import annotations

from typing import Any

from ...db.models import AgentSessionRecord, ArtifactRecord
from ...mcp.tools import ToolRefused, _readable_text
from .. import person_artifacts
from ..conversation_web import FILE_REASON, forget_which_bases, taint
from .base import Asker, Named, NamedKind, Query
from .matching import SCAN
from .ranking import best, bounded, rank, title_of, words_of


def _named(opened: person_artifacts.Opened) -> Named:
    head = opened.head
    if opened.is_owner:
        layout = head.layout if head.layout in person_artifacts.LAYOUTS else None
        return Named("artifact", head.id, title_of(head.title or head.name), layout=layout)
    return Named("artifact", head.id, title_of(person_artifacts.published_title(head)))


class _Artifacts:
    kind = "artifact"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        heads = await person_artifacts.search_heads(
            who.session, who.principal, who.organisation, words, SCAN, kept=None
        )
        ranked = []
        for one in heads:
            found = rank(words, one.title)
            if found is not None:
                named = Named("artifact", one.id, title_of(one.title), one.owner_name, layout=one.layout)
                ranked.append((found, named))
        return best(ranked, query.limit)

    async def _opened(self, who: Asker, ref: str) -> person_artifacts.Opened | None:
        opened = await person_artifacts.read_again(who.session, who.principal, ref)
        if opened is None or opened.head.org_id != who.organisation.id:
            return None
        return opened

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        opened = await self._opened(who, ref)
        return _named(opened) if opened is not None else None

    async def _revision(self, who: Asker, opened: person_artifacts.Opened) -> ArtifactRecord | None:
        """The revision the person reads: the latest of their own, the published one of another's."""
        if opened.is_owner:
            version = (await person_artifacts.shown(who.session, opened.head)).version
        else:
            version = opened.head.published_version
        if version is None:
            return None
        return await person_artifacts.revision_for(who.session, opened, version)

    async def describe(self, who: Asker, named: Named) -> str:
        if await self._opened(who, named.ref) is None:
            return ""
        opened = await person_artifacts.readable_head(who.session, who.principal, named.ref)
        row = await self._revision(who, opened)
        if row is None:
            return "This artifact has no version yet."
        whose = "the person's own" if opened.is_owner else f"shared by {opened.owner_name or 'a member'}"
        head = f"Artifact, version {row.version}, {row.type}, {title_of(whose)}."
        try:
            text, _ = await _readable_text(row, "this artifact")
        except ToolRefused as refused:
            return f"{head}\n{refused}"
        return bounded(f"{head}\n\n{text}")

    async def mark(self, who: Asker, record: AgentSessionRecord, named: Named) -> None:
        """A restricted revision marks the discussion with the bases it is known to come from; one made from
        a person's files marks it as reading a file does (ADR 0238)."""
        opened = await self._opened(who, named.ref)
        row = await self._revision(who, opened) if opened is not None else None
        if opened is None or row is None:
            return
        sources: list[dict[str, Any]] = (row.provenance or {}).get("sources") or []
        if any(source.get("kind") == "file" for source in sources):
            taint(record, FILE_REASON)
        if not row.restricted:
            return
        bases = {
            str(source["ref"].get("base"))
            for source in sources
            if source.get("kind") == "knowledge" and source.get("restricted") and source["ref"].get("base")
        }
        item = await person_artifacts.copied_from(who.session, opened)
        if item is not None:
            bases.update(item.restricted_knowledge or [])
        taint(record, "restricted_passage", sorted(bases))
        if not bases:
            forget_which_bases(record)


KIND: NamedKind = _Artifacts()
