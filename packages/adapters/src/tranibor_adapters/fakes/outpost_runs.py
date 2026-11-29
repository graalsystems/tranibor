# SPDX-License-Identifier: Apache-2.0
"""The outpost executor's port in memory (`executor/outpost_runs.py`, ADR 0005): offers a test places and
then moves as the door would, a machine claiming one, ending it, losing it, or nobody claiming it in time."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from tranibor_core import utcnow

from ..executor.outpost_runs import (
    CANCELLED,
    CLAIMED,
    ENDED,
    EXPIRED,
    LOST,
    NO_WORK_OWNER,
    OFFERED,
    OfferSeen,
    RunNotOffered,
    RunOffer,
)


class FakeRunOffers:
    """Scriptable offers. Every person has a runner (`personal-<their id>`) unless `runners` names who does;
    `names` says how each person is shown (their id otherwise)."""

    def __init__(
        self, runners: Mapping[str, str] | None = None, names: Mapping[str, str] | None = None
    ) -> None:
        self.runners = dict(runners) if runners is not None else None
        self.names = dict(names or {})
        #: What each `offer` was asked, in order, a replay included.
        self.asked: list[RunOffer] = []
        #: The offers, by run id.
        self.offers: dict[str, OfferSeen] = {}
        #: The run ids withdrawn, in order.
        self.withdrawn: list[str] = []

    def _runner_of(self, person: str) -> str | None:
        if self.runners is None:
            return f"personal-{person}"
        return self.runners.get(person)

    async def offer(self, offer: RunOffer) -> OfferSeen:
        self.asked.append(offer)
        if offer.run_id in self.offers:
            return self.offers[offer.run_id]
        outpost_id = self._runner_of(offer.work_owner_user_id)
        if outpost_id is None:
            raise RunNotOffered(NO_WORK_OWNER, f"{offer.work_owner_user_id} has no runner")
        seen = OfferSeen(
            outpost_id=outpost_id,
            run_id=offer.run_id,
            state=OFFERED,
            owner=self.names.get(offer.work_owner_user_id, offer.work_owner_user_id),
        )
        self.offers[offer.run_id] = seen
        return seen

    async def status(self, outpost_id: str, run_id: str) -> OfferSeen | None:
        seen = self.offers.get(run_id)
        return seen if seen is not None and seen.outpost_id == outpost_id else None

    async def withdraw(self, outpost_id: str, run_id: str) -> str | None:
        seen = await self.status(outpost_id, run_id)
        if seen is None:
            return None
        self.withdrawn.append(run_id)
        if seen.state in {OFFERED, CLAIMED}:
            self._move(run_id, CANCELLED, finished=True)
        return self.offers[run_id].state

    def _move(self, run_id: str, state: str, *, finished: bool = False) -> OfferSeen:
        seen = self.offers[run_id]
        moved = replace(seen, state=state, finished_at=utcnow() if finished else seen.finished_at)
        self.offers[run_id] = moved
        return moved

    # ── what the door and the owner's machine do ──

    def claim(self, run_id: str) -> None:
        self.offers[run_id] = replace(self._move(run_id, CLAIMED), claimed_at=utcnow())

    def end(self, run_id: str, exit_code: int | None) -> None:
        self.offers[run_id] = replace(self._move(run_id, ENDED, finished=True), exit_code=exit_code)

    def lose(self, run_id: str) -> None:
        self._move(run_id, LOST, finished=True)

    def expire(self, run_id: str) -> None:
        self._move(run_id, EXPIRED, finished=True)


__all__ = ["FakeRunOffers"]
