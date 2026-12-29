# SPDX-License-Identifier: Apache-2.0
"""What happens when a membership starts, changes role or ends, in one place.

Every path that ends a person's membership of an organisation or of one of its projects calls
`after_membership_ended` in the same transaction, after the row is deleted: an administrator's removal
(`routers/admin.py`), an identity provider's sign-in that maps the organisation no more (`routers/auth.py`),
and an extension that provisions people (a SCIM endpoint, for one), which calls this function rather than
repeat its steps. Before this module each path kept its own list of the steps, and the lists drifted: the
sign-in did not hand the person's agents over. `tests/architecture/test_membership_endings.py` keeps every
deletion of a `Membership` row on this path.

Two smaller ones keep the other moves in step the same way: `after_membership_started` (the person's space,
ADR 0348 §3) and `after_role_changed` (what a lower role no longer lets the person hold).

A merge of two accounts (`user_admin.merge`) moves memberships instead of ending them, and is not a caller.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role

from ..db.models import Membership, Organization, User
from ..rbac import Principal
from .responsibility import MEMBERSHIP_REMOVED, ROLE_LOWERED

#: The reasons `agent_responsible.hand_over` records on each `agent.transfer` it writes.
MEMBER_REMOVED = "member_removed"
ROLE_CHANGED = "role_changed"


async def after_membership_started(session: AsyncSession, organisation: Organization, user: User) -> None:
    """What a membership that was just written brings, in the caller's transaction, after the row is flushed:
    the person's space (ADR 0348 §3), created or thawed; nothing for a machine account."""
    from .spaces import ensure_for_membership

    await ensure_for_membership(session, organisation, user)


async def after_role_changed(
    session: AsyncSession,
    by: Principal | None,
    organisation: Organization,
    user_id: str,
    *,
    project_id: str | None = None,
) -> None:
    """What a role that changed takes away, in the caller's transaction: the agents the person can no longer
    manage are handed over (ADR 0252 §3) and what they held or were offered where they no longer may hold it
    is released (ADR 0247 §6). A role that still allows it all changes nothing."""
    from .agent_responsible import hand_over
    from .responsibility import release_after_membership

    await session.flush()  # both read the role as it is now
    await hand_over(session, by, organisation, user_id, ROLE_CHANGED)
    await release_after_membership(
        session, by, organisation.id, user_id, reason=ROLE_LOWERED, project_id=project_id
    )


async def people_who_administer(session: AsyncSession, org_id: str) -> set[str]:
    """The ids of the people who hold `org_admin` on the organisation. A machine account is not one: it reads
    no notice and names nobody."""
    rows = await session.execute(
        select(Membership.user_id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.org_id == org_id,
            Membership.project_id.is_(None),
            Membership.role == str(Role.ORG_ADMIN),
            User.is_service.is_(False),
        )
    )
    return set(rows.scalars())


async def after_membership_ended(
    session: AsyncSession,
    by: Principal | None,
    organisation: Organization,
    user_id: str,
    *,
    project_id: str | None = None,
    reason: str = MEMBERSHIP_REMOVED,
) -> None:
    """What a membership that just ended takes with it, in the caller's transaction, after the row is gone.

    In this order: the agents the person answered for and can no longer manage are handed over (ADR 0252 §3);
    what they shared stops being shared and no grant names someone who left (ADR 0295 §7); for an
    organisation's membership, the subscription they lent is withdrawn (ADR 0297); once they hold no
    membership of the organisation, their own skills start the delay they are deleted after (ADR 0362), their
    space freezes (ADR 0348 §10) and their API tokens are deleted (all of them, or those tied to it when they
    are still in another one); and what they held or were offered where they no longer may hold it is released
    (ADR 0247 §6). Each step is a no-op where it has nothing to do (a project's membership ended while the
    organisation's stays, a person with no space).

    `by` is who ended it, `None` for the system (a sign-in, a provisioning protocol); `project_id` the project
    whose membership it was, `None` for the organisation's; `reason` what the release of their work items
    records. The caller writes its own audit row (`member.remove`, `member.revoke`)."""
    from .agent_responsible import hand_over
    from .api_tokens import revoke_on_leaving
    from .artifact_grants import forget_member
    from .lent_subscriptions import withdraw_on_leaving
    from .responsibility import release_after_membership
    from .scoped_skills import forget_person
    from .spaces import freeze

    await session.flush()  # every step reads the memberships that are left
    await hand_over(session, by, organisation, user_id, MEMBER_REMOVED)
    await forget_member(session, by, organisation.id, user_id, project_id=project_id)
    if project_id is None:
        await withdraw_on_leaving(session, by, organisation.id, user_id)
    await forget_person(session, organisation.id, user_id)  # their own skills, once nothing is left
    person = await session.get(User, user_id)
    if person is not None:
        await freeze(session, organisation, person)
    await revoke_on_leaving(session, by, organisation, user_id)
    await release_after_membership(
        session, by, organisation.id, user_id, reason=reason, project_id=project_id
    )
