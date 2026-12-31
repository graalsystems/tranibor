# SPDX-License-Identifier: Apache-2.0
"""What the tests of a member's space share (S105-03): a team's project made into a member's space."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select, update

POLICY = "/api/v1/orgs/northwind/space-policy"
"""Where the organisation of the tests reads and sets its space policy."""


async def make_space(session: Any, project: Any, owner_id: str) -> None:
    """Makes `project` the space of `owner_id` in the caller's session, in place of the one their membership
    gave them (one space per member and organisation, ADR 0348 §3), which is set aside as a team's project:
    for a test that needs a space set up as a team's project is (a tracker, a trigger, a workflow published
    through the project frame). Set aside rather than deleted: what the person did there stays readable."""
    from tranibor_api.db.models import Project

    await session.execute(
        update(Project)
        .where(
            Project.org_id == project.org_id,
            Project.kind == "personal",
            Project.owner_user_id == owner_id,
            Project.id != project.id,
        )
        .values(kind="standard", owner_user_id=None)
    )
    await session.flush()
    project.kind, project.owner_user_id = "personal", owner_id


async def become_space(project_id: str, owner_id: str) -> None:
    """`make_space` in a session of its own."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None, project_id
        await make_space(session, project, owner_id)


async def space_of_member(email: str) -> Any:
    """The space of the member `email` of the only organisation of the test, opened if they have none yet,
    detached from its session."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        space = await space_of(session, organisation, user)
        session.expunge(space)
        return space
