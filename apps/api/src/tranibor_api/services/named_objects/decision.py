# SPDX-License-Identifier: Apache-2.0
"""A request that waits for the person's own answer (`decision_drafts.own_requests`)."""

from __future__ import annotations

from ...db.models import HumanRequest
from ..decision_drafts import OwnRequest, own_requests, waiting_names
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
        """The names first, for the whole backlog; then the requests the answer needs, each held to the
        decision's own rule: a name the person may not answer is neither offered nor counted."""
        within = query.within
        names = await waiting_names(
            who.session,
            who.principal,
            org_id=who.organisation.id,
            work_item_id=within.row.id if within and within.kind == "work_item" else None,
            project_slug=within.ref if within and within.kind == "project" else None,
        )
        first = who.project.id if who.project else None
        rows = [
            (n.request_id, (f"{n.key} {n.title}", n.item_title), n.project_id == first)
            for n in reversed(names)  # the newest first
        ]
        wanted, _ = ranked(query.words, rows, len(rows))
        found: list[Named] = []
        at, step = 0, query.limit + 1
        while at < len(wanted) and len(found) <= query.limit:
            ids = wanted[at : at + step]
            own = await own_requests(
                who.session, who.principal, org_id=who.organisation.id, request_ids=ids, limit=step
            )
            mine = {one.request.id: one for one in own}
            found += [_named(mine[one]) for one in ids if one in mine]
            at, step = at + step, SCAN
        return found[: query.limit], len(found) > query.limit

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
