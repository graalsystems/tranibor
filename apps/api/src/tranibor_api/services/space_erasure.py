# SPDX-License-Identifier: Apache-2.0
"""A space follows its member, to its end (ADR 0348 §10, S105-09).

When a person's last membership of an organisation ends, their space there freezes (`spaces.freeze`, called
in the transaction of the removal): what runs in their name is paused, their delegations are revoked, no turn
or run starts. This module erases it afterwards:

- **the retention** (`purge_frozen_spaces`, one of `assistant_retention.PURGERS`): a space frozen for longer
  than its organisation's `frozen_retention_days` (`org_space_policies`, 30 days by default) is erased. A
  frozen space with no `frozen_at` (frozen before S105-09, or by a path that ended a membership without
  freezing) is frozen at this pass, so it waits its whole window from here; a stamp left on a space whose
  person came back by a path that did not thaw it is cleared.
- **the user's deletion** (`delete_user`): each of the person's spaces is erased the same way before the
  account goes. `projects.owner_user_id` is `RESTRICT`, so a deletion that skips this path is refused rather
  than cascading through the spaces to their ledger lines.

What an erasure removes, bytes before rows and all or nothing (an object store that refuses fails it, and the
retention keeps the space whole for its next pass): the space's discussions with their files and the
artifacts they wrote, every artifact the person owns in the organisation (a copy of a work item's output
included), the outputs of its work items, the person's memory stores in the organisation, and the space's row
with everything keyed on it (work items, runs, sessions, policies: the foreign keys' cascade, as ADR 0313's
erasure relies on). What it keeps: the ledger lines, which become the organisation's own (`project_id`,
`work_item_id` and `run_id` cleared, `org_id` set), so the organisation's month and its report still count
them, as an erased project's do (ADR 0313). The person's paused automations (their task subscriptions, event
rules) stay as they were: rows of the person, not content of the space. Each erasure is audited
(`space.erase`, counts only).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.domain import aware

from ..audit import record
from ..db.models import (
    AgentSessionRecord,
    CostLedger,
    MemoryFact,
    MemoryProfile,
    MemoryStore,
    Organization,
    Project,
    User,
    WorkItem,
)
from ..db.session import in_platform_scope
from ..errors import ApiError
from ..logging import get_logger
from . import person_artifacts, spaces
from .assistant_retention import PURGERS
from .conversations import delete_conversation
from .project_erasure import stop_what_runs
from .run_audit import summarise_before_erasure
from .space_policy import policy_of
from .task_erasure import erase_work_item_artifacts

log = get_logger("tranibor.spaces.erasure")

#: What the audit rows of the files and artifacts that go say.
WHY = "space erased"


async def _count(session: AsyncSession, model: Any, *where: Any) -> int:
    return int((await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one())


async def erase_space(session: AsyncSession, space: Project) -> dict[str, int]:
    """Erases `space` for good and keeps its ledger lines as the organisation's own; what went, in numbers.
    In the platform scope: a space is read by its owner only (ADR 0134), and the caller is the retention or
    the deletion of its owner."""
    org_id, user_id = space.org_id, str(space.owner_user_id)
    async with in_platform_scope(session):
        await stop_what_runs(session, space)
        await summarise_before_erasure(session, space.id)
        conversations = list(
            (
                await session.execute(
                    select(AgentSessionRecord).where(
                        AgentSessionRecord.project_id == space.id, AgentSessionRecord.kind == "conversation"
                    )
                )
            ).scalars()
        )
        for conversation in conversations:
            await delete_conversation(session, conversation, why=WHY)
        items = list(
            (await session.execute(select(WorkItem.id).where(WorkItem.project_id == space.id))).scalars()
        )
        from ..object_store import object_store

        heads = await person_artifacts.erase_of_space(session, object_store(), org_id, user_id)
        outputs = await erase_work_item_artifacts(session, items, None, why=WHY)
        stores = list(
            (
                await session.execute(
                    select(MemoryStore.id).where(MemoryStore.org_id == org_id, MemoryStore.user_id == user_id)
                )
            ).scalars()
        )
        if stores:
            await session.execute(delete(MemoryFact).where(MemoryFact.memory_store_id.in_(stores)))
            await session.execute(delete(MemoryProfile).where(MemoryProfile.memory_store_id.in_(stores)))
            await session.execute(delete(MemoryStore).where(MemoryStore.id.in_(stores)))
        lines = await _count(session, CostLedger, CostLedger.project_id == space.id)
        await session.execute(
            update(CostLedger)
            .where(CostLedger.project_id == space.id)
            .values(org_id=org_id, project_id=None, work_item_id=None, run_id=None)
            .execution_options(synchronize_session=False)
        )
        await session.execute(delete(Project).where(Project.id == space.id))
        done = {
            "discussions": len(conversations),
            "work_items": len(items),
            "outputs": outputs,
            "artifacts": heads.heads,
            "artifact_files": heads.files,
            "memory_stores": len(stores),
            "cost_lines_kept": lines,
        }
        await record(
            session, None, "space.erase", org_id=org_id, target_type="user", target_id=user_id, **done
        )
        await session.flush()
    return done


async def purge_frozen_spaces(session: AsyncSession, now: datetime) -> int:
    """The retention's pass over frozen spaces (the platform scope): dates the undated, erases those past
    their organisation's window; how many were erased. A space whose erasure fails (an object store that
    refuses) stays whole for the next pass, and the others still go."""
    erased = 0
    async with in_platform_scope(session):
        await session.execute(
            update(Project)
            .where(spaces.spaces_only(), Project.frozen_at.is_not(None), spaces.owner_is_member())
            .values(frozen_at=None)
            .execution_options(synchronize_session=False)
        )
        frozen = list(
            (
                await session.execute(
                    select(Project)
                    .where(spaces.spaces_only(), ~spaces.owner_is_member())
                    .order_by(Project.id)
                )
            ).scalars()
        )
        for space in frozen:
            since = aware(space.frozen_at)
            if since is None:
                organisation = await session.get(Organization, space.org_id)
                person = await session.get(User, space.owner_user_id)
                if organisation is not None and person is not None:
                    await spaces.freeze(session, organisation, person, now=now)
                continue
            days = (await policy_of(session, space.org_id)).frozen_retention_days
            if since + timedelta(days=days) > now:
                continue
            try:
                async with session.begin_nested():
                    await erase_space(session, space)
            except ApiError as kept:  # the bytes the store would not delete: the next pass asks again
                log.warning("spaces.erasure.kept", space=space.id, error=str(kept)[:200])
                continue
            erased += 1
    return erased


async def delete_user(session: AsyncSession, user: User) -> int:
    """Deletes an account through its spaces' erasure (ADR 0348 §10): each space is erased and its ledger
    lines kept, then the account goes with what cascades from it. The one path to delete a person who owns a
    space (`projects.owner_user_id` refuses the others); how many spaces were erased."""
    async with in_platform_scope(session):
        owned = list(
            (
                await session.execute(
                    select(Project).where(spaces.spaces_only(), Project.owner_user_id == user.id)
                )
            ).scalars()
        )
        for space in owned:
            await erase_space(session, space)
        await session.delete(user)
        await session.flush()
    return len(owned)


PURGERS["frozen_spaces"] = purge_frozen_spaces

__all__ = ["delete_user", "erase_space", "purge_frozen_spaces"]
