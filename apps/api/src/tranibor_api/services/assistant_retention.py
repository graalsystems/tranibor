# SPDX-License-Identifier: Apache-2.0
"""Retention applied by code (S63-16, ADR 0133 point 6): the daily purge of an assistant's data.

The platform's periodic jobs are background tasks of the API (`relay_loop`, started in the lifespan, run by
every replica; the work is idempotent, so no lock). `retention_loop` is one more: each pass deletes

- the conversations past `retention_until` (set at each turn from the installation's policy) with their
  transcript events, through the same `delete_conversation` a person's deletion uses (the ledger lines stay);
  one whose artifacts the object store will not delete is kept whole for the next pass (S95-02). One whose
  artifact has a schedule that is on, or paused by an owner who is still a member, suspended by an
  administrator or not, is held (S108-06, ADR 0356 §7 as amended): each run moves its clock (`make_again`),
  and removing the schedule, its stopping or its owner's departure gives it back. An erasure
  somebody asks for is not concerned;
- the memory facts of a `user`, `user_subject` or `installation` store older than the store's
  `retention_days`, pinned ones excepted as in `assistant_memory._expire`;
- the old versions of a profile past the newest ten (the live ones stay), `purge_profile_versions`;
- the artifacts of people that nobody kept and whose discussion is gone, thirty days after their last
  write (`person_artifacts.purge_orphans`, S95-08): they belong to nothing, and nothing else erases them;
- the copies of work items' outputs whose owner left the organisation thirty days ago
  (`person_artifacts.purge_left_copies`, S95-11): nobody reads them any more, and
  where no assistant is installed nobody could erase them;
- the artifacts shared by someone who has held no role in the organisation for seven days, handed to one of
  their readers or no longer shared (`artifact_grants.settle_departures`, ADR 0295 §7);
- the artifacts people kept, past the time an extension says their organisation keeps them
  (`person_artifacts.purge_kept`, S95-17): never without such an extension.

`PURGERS` is where later stories register what else expires (task artifacts, S63-13; the spaces frozen past
their organisation's window, S105-09, `space_erasure`): each is
`(session, now) -> rows deleted`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware

from ..db.models import (
    AgentSessionRecord,
    AssistantInstallation,
    MemoryFact,
    MemoryProfile,
    MemoryStore,
)
from ..db.session import ALL_ORGS, session_scope
from ..logging import get_logger
from . import person_artifacts
from .conversation_turns import retention_until
from .conversations import delete_conversation
from .person_artifacts import BytesNotErasedError

log = get_logger("choregos.assistants.retention")

BATCH = 500

Purger = Callable[[AsyncSession, datetime], Awaitable[int]]
#: What else expires, by name. Task artifacts register here (`task_erasure`, S63-16).
PURGERS: dict[str, Purger] = {}


async def purge_conversations(session: AsyncSession, now: datetime, *, batch: int = BATCH) -> int:
    """Deletes the conversations whose `retention_until` has passed, with their events."""
    rows = list(
        (
            await session.execute(
                select(AgentSessionRecord)
                .where(
                    AgentSessionRecord.kind == "conversation",
                    AgentSessionRecord.retention_until.is_not(None),
                    AgentSessionRecord.retention_until <= now,
                    # In the query, so held discussions never fill the batch and starve the others.
                    ~person_artifacts.discussion_held_by_a_schedule(),
                )
                .order_by(AgentSessionRecord.retention_until)
                .limit(batch)
            )
        ).scalars()
    )
    # A conversation opened before `retention_until` was set at the opening, and never spoken in, has none:
    # its clock is its creation.
    unclocked = (
        await session.execute(
            select(AgentSessionRecord)
            .where(
                AgentSessionRecord.kind == "conversation",
                AgentSessionRecord.retention_until.is_(None),
                AgentSessionRecord.turns == 0,
                ~person_artifacts.discussion_held_by_a_schedule(),
            )
            .limit(batch)
        )
    ).scalars()
    for row in unclocked:
        if row.created_at is not None and retention_until(row, aware(row.created_at) or now) <= now:
            rows.append(row)
    deleted = 0
    for row in rows:
        try:
            async with session.begin_nested():
                await delete_conversation(session, row)
        except BytesNotErasedError:
            # The object store would not delete an artifact's bytes (ADR 0295 §6): the conversation and
            # everything it holds stay whole for the next pass, and the others still go.
            log.warning("assistants.retention.conversation_kept", conversation=row.id)
            continue
        deleted += 1
    return deleted


async def purge_memory(session: AsyncSession, now: datetime) -> int:
    """Deletes the unpinned facts older than the `retention_days` of their store."""
    stores = (
        await session.execute(
            select(MemoryStore).where(
                MemoryStore.installation_id.is_not(None), MemoryStore.retention_days.is_not(None)
            )
        )
    ).scalars()
    deleted = 0
    for store in list(stores):
        horizon = now - timedelta(days=int(store.retention_days or 0))
        facts = await session.execute(
            select(MemoryFact).where(MemoryFact.memory_store_id == store.id, MemoryFact.created_at < horizon)
        )
        old = [f.id for f in facts.scalars() if not (f.provenance or {}).get("pinned")]
        if old:
            await session.execute(delete(MemoryFact).where(MemoryFact.id.in_(old)))
            deleted += len(old)
    return deleted


#: How many versions of a profile a store keeps besides the live ones: `policy_overrides.retention.
#: profile_versions` of the installation, else this.
PROFILE_VERSIONS_KEPT = 10
LIVE = ("active", "proposed")


async def purge_profile_versions(session: AsyncSession, now: datetime) -> int:
    """Deletes the old versions of the profiles of an installation's stores: the newest
    `PROFILE_VERSIONS_KEPT`
    stay, and so does every `active` or `proposed` one (the live document and what waits for the person)."""
    deleted = 0
    for installation in (await session.execute(select(AssistantInstallation))).scalars().all():
        declared = ((installation.policy_overrides or {}).get("retention") or {}).get("profile_versions")
        keep = (
            declared
            if isinstance(declared, int) and not isinstance(declared, bool) and declared >= 1
            else (PROFILE_VERSIONS_KEPT)
        )
        stores = (
            await session.execute(
                select(MemoryStore.id).where(MemoryStore.installation_id == installation.id)
            )
        ).scalars()
        for store_id in list(stores):
            versions = list(
                (
                    await session.execute(
                        select(MemoryProfile)
                        .where(MemoryProfile.memory_store_id == store_id)
                        .order_by(MemoryProfile.version.desc())
                    )
                ).scalars()
            )
            old = [v.id for v in versions[keep:] if v.status not in LIVE]
            if old:
                await session.execute(delete(MemoryProfile).where(MemoryProfile.id.in_(old)))
                deleted += len(old)
    return deleted


async def purge_once(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """One pass, in the platform scope of `session`; what each step deleted."""
    from ..object_store import object_store
    from . import scoped_skills, space_erasure, task_erasure  # noqa: F401 - register the purges of frozen spaces and task artifacts

    moment = now or utcnow()
    done = {
        "conversations": await purge_conversations(session, moment),
        # After the discussions: a head left by one that just went is not an orphan of this pass.
        "orphan_artifacts": await person_artifacts.purge_orphans(session, object_store, moment),
        "left_copies": await person_artifacts.purge_left_copies(session, object_store, moment),
        "kept_artifacts": await person_artifacts.purge_kept(session, object_store, moment),
        "memory_facts": await purge_memory(session, moment),
        "profile_versions": await purge_profile_versions(session, moment),
        "left_skills": await scoped_skills.purge_left(session, moment),
    }
    for name, purger in PURGERS.items():
        done[name] = await purger(session, moment)
    return done


async def run_purge() -> dict[str, int]:
    from .artifact_grants import settle_departures

    # First, and in its own transactions: the erasures that follow find what changed hands already gone.
    done = {"departed_artifacts": await settle_departures()}
    async with session_scope(orgs=ALL_ORGS) as session:
        return done | await purge_once(session)


async def retention_loop(interval_s: float) -> None:
    """Background task of the API: a failed pass is logged, the next one tries again."""
    while True:
        try:
            done = await run_purge()
            if any(done.values()):
                log.info("assistants.retention.purged", **done)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("assistants.retention.pass_failed", error=str(error)[:200])
        await asyncio.sleep(interval_s)
