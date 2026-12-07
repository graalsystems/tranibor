# SPDX-License-Identifier: Apache-2.0
"""The outpost executor's port over the door's runs lane (ADR 0262 §6).

`tranibor_adapters.executor.outpost_runs.OutpostRunExecutor` offers a run to its work owner's runner through
a `RunOffers` port; this is the platform's, over `services.outpost_runs` (`offer_run`, `status`,
`withdraw`). Each call is a transaction of its own under the platform's scope, as the orchestrator works,
committed before it returns: an offer exists for the door from then on, and a replayed start meets it.

Whose runner: the work owner's, in the run's organisation, and no one else's (ADR 0262 §8). The offer is
placed on the personal outpost whose `owner_user_id` is the work owner the executor names, and `offer_run`
checks that again. A person without a runner there is refused, not retried.

A session reads an offer only while it names the offer's outpost (`outpost_runs_org_isolation`), so the
executor keeps the outpost in its reference and hands it back to `status` and `withdraw`. `status` lets a
lapsed lease lose the offer and closes a lost offer's run through ADR 0143 (`services.outpost_runs.status`):
the platform's scope sees the run's row.

The door does not import this module: it holds the port's types from the adapters, which the door's
directory has no use for (ADR 0148 §12).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.executor.outpost_runs import NO_RUNNER, OfferSeen, RunNotOffered, RunOffer
from tranibor_contracts.enums import RunCredential

from ..db.models import Outpost, Project, Run, User
from ..db.session import ALL_ORGS
from ..logging import get_logger
from . import outpost_runs

logger = get_logger("tranibor.outposts.run_offers")

#: Why nothing was offered, beyond `services.outpost_runs`' own reasons; `NO_RUNNER` is the port's word, the
#: fake's as this one's (ADR 0005).
NO_RUN: Final = "no_run"

Sessions = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def _platform_session() -> AbstractAsyncContextManager[AsyncSession]:
    # Read when called: the suites replace `session_scope` to run on PostgreSQL.
    from ..db import session as db_session

    return db_session.session_scope(orgs=ALL_ORGS)


async def _named(session: AsyncSession, user_id: str | None) -> str:
    """How a person is named to whoever sees the run: their display name, else their address."""
    if not user_id:
        return "its owner"
    row = (
        await session.execute(select(User.display_name, User.email).where(User.id == user_id))
    ).one_or_none()
    if row is None:
        return "its owner"
    return str(row.display_name or row.email)


def _seen(offer: outpost_runs.Offer, owner: str) -> OfferSeen:
    return OfferSeen(
        outpost_id=offer.outpost_id,
        run_id=offer.id,
        state=offer.state.value,
        owner=owner,
        exit_code=offer.exit_code,
        claimed_at=offer.claimed_at,
        finished_at=offer.finished_at,
    )


class DatabaseRunOffers:
    """`RunOffers` over the door's `outpost_runs`, under the platform's scope."""

    def __init__(self, sessions: Sessions | None = None) -> None:
        self._sessions: Sessions = sessions or _platform_session

    async def offer(self, offer: RunOffer) -> OfferSeen:
        async with self._sessions() as session:
            run = await session.get(Run, offer.run_id)
            project = await session.get(Project, run.project_id) if run is not None else None
            if run is None or project is None:
                raise RunNotOffered(NO_RUN, f"no run `{offer.run_id}` to offer")
            runner = (
                await session.execute(
                    select(Outpost).where(
                        Outpost.org_id == project.org_id, Outpost.owner_user_id == offer.work_owner_user_id
                    )
                )
            ).scalar_one_or_none()
            owner = await _named(session, offer.work_owner_user_id)
            if runner is None:
                raise RunNotOffered(
                    NO_RUNNER,
                    f"{owner} has no runner in this organisation: the run waits for no machine, and a person "
                    "enrols one from `/me/runners`",
                )
            try:
                placed = await outpost_runs.offer_run(
                    session,
                    runner,
                    offer_id=offer.run_id,
                    work_owner_user_id=offer.work_owner_user_id,
                    project_id=project.id,
                    project_slug=offer.project_slug,
                    work_item_key=offer.work_item_key,
                    api_url=offer.api_url,
                    credential=RunCredential.SUBSCRIPTION,
                    provider=offer.provider,
                    isolation=offer.isolation,
                    max_minutes=offer.max_minutes,
                    env=dict(offer.env),
                    queue_minutes=(
                        offer.queue_minutes
                        if offer.queue_minutes is not None
                        else outpost_runs.DEFAULT_QUEUE_MINUTES
                    ),
                )
            except outpost_runs.NotOffered as refused:
                raise RunNotOffered(refused.reason, str(refused)) from None
            logger.info(
                "outpost_runs.placed",
                run_id=offer.run_id,
                project=offer.project_slug,
                work_item=offer.work_item_key,
                outpost=runner.id,
                created=placed.created,
            )
            return _seen(placed, owner)

    async def status(self, outpost_id: str, run_id: str) -> OfferSeen | None:
        async with self._sessions() as session:
            found = await outpost_runs.status(session, outpost_id, run_id)
            if found is None:
                return None
            runner = await session.get(Outpost, outpost_id)
            return _seen(found, await _named(session, runner.owner_user_id if runner is not None else None))

    async def withdraw(self, outpost_id: str, run_id: str) -> str | None:
        async with self._sessions() as session:
            left = await outpost_runs.withdraw(session, outpost_id, run_id)
        if left is not None:
            logger.info("outpost_runs.withdrawn", run_id=run_id, outpost=outpost_id, state=left.value)
        return left.value if left is not None else None


__all__ = ["NO_RUN", "NO_RUNNER", "DatabaseRunOffers"]
