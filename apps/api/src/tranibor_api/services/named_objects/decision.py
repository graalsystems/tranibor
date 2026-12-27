# SPDX-License-Identifier: Apache-2.0
"""A request that waits for the person's own answer (`decision_drafts.own_requests`)."""

from __future__ import annotations

from ...db.models import HumanRequest
from ..decision_drafts import OwnRequest, own_requests
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import SCAN, ranked


def _named(own: OwnRequest) -> Named:
    asked = (own.request.payload or {}).get("title") or own.item.title
    return Named(
        "decision",
        own.request.id,
        f"{own.item.tracker_key} {asked}",
        codes=(own.request.kind,),
        project=own.project.slug,
        marks=tuple(own.item.restricted_knowledge or ()),
        row=own,
    )


class _Decisions:
    kind = "decision"
    inside = frozenset({"project", "work_item"})
    reader = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        within = query.within
        waiting = await own_requests(
            who.session,
            who.principal,
            org_id=who.organisation.id,
            work_item_id=within.row.id if within and within.kind == "work_item" else None,
            project_slug=within.ref if within and within.kind == "project" else None,
            limit=SCAN,
        )
        first = who.project.id if who.project else None
        named = [_named(own) for own in reversed(waiting)]  # the newest first
        rows = [(n, (n.title, n.row.item.title), n.row.project.id == first) for n in named]
        return ranked(query.words, rows, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        request = await who.session.get(HumanRequest, ref)
        if request is None or request.decided_at is not None:
            return None
        waiting = await own_requests(
            who.session,
            who.principal,
            org_id=who.organisation.id,
            work_item_id=request.work_item_id,
            limit=SCAN,
        )
        return next((_named(own) for own in waiting if own.request.id == ref), None)

    async def describe(self, who: Asker, named: Named) -> str:
        own: OwnRequest = named.row
        payload = own.request.payload or {}
        said = (payload.get(key) for key in ("question", "summary", "instructions"))
        lines = [f"Request waiting for the person: {named.title} ({own.request.kind})", *filter(None, said)]
        return "\n".join(map(str, lines))[:DESCRIBED_MAX]


KIND = _Decisions()
