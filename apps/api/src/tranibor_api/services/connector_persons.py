# SPDX-License-Identifier: Apache-2.0
"""The person behind a run or a discussion, as the groups they carry in one organisation (ADR 0279).

A connector's `user_groups` offers its tools only to a person who carries one of them. The broker has no
`Principal` (a run is the platform's), so the groups are read here from the person the run acts for
(`knowledge.on_behalf`, ADR 0248) or the user of the discussion. `None` is nobody: no one behind the run, an
address with no account, or a person outside the organisation. It never opens a restricted connector.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Membership, Organization, Project, Run, User, WorkItem
from .human_groups import groups_for_org
from .org_groups import groups_of


class EveryGroup(frozenset[str]):
    """A person who carries every group there is, for a question about what a run CAN reach (ADR 0351 §4):
    the data class of a run is the highest among what some person's groups could open, not among what the
    person behind this run happens to carry, so that the class does not change with who starts it. It is
    never a real person's groups: `may_use` reads it as a member of whatever group a connector names."""

    __slots__ = ()

    def __and__(self, other: object) -> frozenset[str]:
        return frozenset(other) if isinstance(other, frozenset | set) else frozenset()


EVERY_GROUP = EveryGroup()


async def groups_of_user(session: AsyncSession, org_id: str, user_id: str | None) -> frozenset[str] | None:
    """The groups `user_id` carries for the organisation (the identity provider's claim and the table's), or
    `None` when there is no such user or they are not a member of it."""
    if not user_id:
        return None
    user = await session.get(User, user_id)
    organisation = await session.get(Organization, org_id)
    if user is None or organisation is None:
        return None
    member = (
        await session.execute(
            select(Membership.id).where(Membership.user_id == user.id, Membership.org_id == org_id).limit(1)
        )
    ).first()
    if member is None:
        return None
    return frozenset(groups_for_org(await groups_of(session, user), organisation.slug))


async def groups_of_run(session: AsyncSession, run: Run, project: Project) -> frozenset[str] | None:
    """The groups of the person the run acts for (`acts_for_item`: the accepted responsible person, else
    the initiator), `None` when nobody is behind it."""
    from ..knowledge.on_behalf import acts_for_item

    if not run.work_item_id:
        return None
    item = await session.get(WorkItem, run.work_item_id)
    if item is None:
        return None
    acts = await acts_for_item(session, project.org_id, item)
    if not acts.email:
        return None
    from sqlalchemy import func

    user_id = (
        await session.execute(select(User.id).where(func.lower(User.email) == acts.email.lower()))
    ).scalar_one_or_none()
    return await groups_of_user(session, project.org_id, user_id)
