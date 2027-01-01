# SPDX-License-Identifier: Apache-2.0
"""The one way a person gains a role on a project (S112-67, ADR 0396).

Every path that writes a membership of a project calls `give`: the creation of a project, an invitation, the
team of a customer, a role changed, an account merged into another, and an extension that provisions people
from a directory. `give` plays the gesture `project.role.grant` before the row is written, so that an
extension's check is a fence without a gap. `tests/test_app_seams.py` refuses a membership of a project made
anywhere else.

A role that goes down or away is never asked. An organisation's own memberships (`project_id` null) are not
roles on a project and do not pass here."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role

from ..db.models import AppInstallation, Membership, Organization, Project
from ..errors import conflict
from ..extensions import GestureRequest, check_gesture
from ..rbac import ROLE_PERMISSIONS, SYSTEM, Principal, rank_of
from .confidential import ALL_PROJECTS

Reason = Literal["created", "invited", "team", "changed", "directory"]


def _raises(held: str, wanted: str) -> bool:
    """Whether `wanted` gives something `held` did not: a permission, or a higher rank (an approver and a
    contributor hold the same permissions and are not equals). A role nobody reads any more gives nothing."""
    try:
        before, after = Role(held), Role(wanted)
    except ValueError:
        return True
    return rank_of(after) > rank_of(before) or not ROLE_PERMISSIONS[after] <= ROLE_PERMISSIONS[before]


async def give(  # noqa: PLR0913 - one role, fact by fact, keyword-only
    session: AsyncSession,
    by: Principal | None,
    organisation: Organization,
    project: Project,
    *,
    user_id: str,
    address: str,
    role: str,
    reason: Reason,
    held: Membership | None = None,
    moved: Membership | None = None,
    source: str = "manual",
    customer: bool | None = None,
) -> Membership:
    """Writes the role of `user_id` on `project` in the caller's transaction, or raises the refusal of an
    extension's check (403, 409 or 401) with nothing written.

    `held`: the membership this person already has there, whose role changes. `moved`: a membership of
    another account that becomes theirs (a merge). `by` is None when no person acts (a directory).
    `customer` says the project is a customer's before its installation is written."""
    if project.app_person_id is not None and user_id != project.app_person_id:
        raise conflict(
            f"`{project.slug}` is one person's own app, which is used with their account: nobody else "
            "holds a role on it",
            extra={"code": "personal_app"},
        )
    wanted = str(role)
    if held is None or (held.role != wanted and _raises(held.role, wanted)):
        if customer is None:
            found = select(exists().where(AppInstallation.project_id == project.id))
            customer = bool((await session.execute(found.execution_options(**ALL_PROJECTS))).scalar())
        target = {
            "project": project.slug,
            "address": address,
            "role": wanted,
            "customer": customer,
            "reason": reason,
        }
        await check_gesture(
            session, GestureRequest("project.role.grant", organisation.slug, by or SYSTEM, target)
        )
    if held is not None:
        held.role = wanted
        return held
    if moved is not None:
        moved.user_id, moved.role = user_id, wanted
        return moved
    membership = Membership(
        user_id=user_id,
        org_id=organisation.id,
        project_id=project.id,
        role=wanted,
        source=source,
    )
    session.add(membership)
    return membership
