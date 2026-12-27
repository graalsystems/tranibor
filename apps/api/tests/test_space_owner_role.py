# SPDX-License-Identifier: Apache-2.0
"""The owner of a space holds a role of their own (ADR 0348 §4, S105-04).

`space_owner` is a fixed set of permissions in one's own space, given by `services.spaces` (never by a
membership row) and the same whatever the person's organisation role: an organisation viewer controls and
decides the work of their space, an organisation administrator holds nothing more there. Nobody else holds a
role in a space: another member, administrator included, reads nothing of it. `test_rls_postgres.py` proves
the same under PostgreSQL's row-level security.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from tranibor_contracts import Role

from .conftest import login
from .kits.assistant_tasks import WORKFLOW
from .kits.governed_actions import _action

ORG = "northwind"
ADMIN = "admin@northwind.dev"
VIEWER = "viewer@northwind.dev"
OTHERS = ("contributor@northwind.dev", "approver@northwind.dev", "owner@northwind.dev")
#: What the owner holds in their space, and nothing else: read it (its spend included), control its work
#: items, decide what they ask, publish a workflow into it.
FIXED_SET = {"project:read", "item:control", "item:decide", "workflow:write"}


# -- the role ----------------------------------------------------------------------------------------------


def test_the_space_owner_role_is_a_fixed_set_with_no_rank() -> None:
    from tranibor_api.rbac import ROLE_PERMISSIONS, rank_of

    assert {str(p) for p in ROLE_PERMISSIONS[Role.SPACE_OWNER]} == FIXED_SET
    assert rank_of(Role.SPACE_OWNER) == -1, "never compared with a membership's role"


@pytest.mark.parametrize("org_role", [r for r in Role if r is not Role.SPACE_OWNER])
def test_the_role_in_one_s_own_space_does_not_depend_on_the_organisation_role(org_role: Role) -> None:
    from tranibor_api.rbac import ROLE_PERMISSIONS, Principal

    principal = Principal(
        user_id="u-1", email="u@n.dev", org_roles={ORG: org_role}, spaces={ORG: "personal-0123456789ab"}
    )
    assert principal.role_for(ORG, "personal-0123456789ab") is Role.SPACE_OWNER
    assert {str(p) for p in principal.permissions(ORG, "personal-0123456789ab")} == FIXED_SET
    # Another person's space: the organisation role does not reach it.
    assert principal.role_for(ORG, "personal-ba9876543210") is None
    assert principal.permissions(ORG, "personal-ba9876543210") == frozenset()
    # A team's project keeps the organisation role, unchanged; `member` reaches none (ADR 0372).
    reached = frozenset() if org_role is Role.MEMBER else ROLE_PERMISSIONS[org_role]
    assert principal.permissions(ORG, "billing-api") == reached


def test_the_space_is_its_own_organisation_s_only() -> None:
    from tranibor_api.rbac import Principal

    principal = Principal(
        user_id="u-1", email="u@n.dev", org_roles={ORG: Role.VIEWER, "acme": Role.VIEWER},
        spaces={ORG: "personal-0123456789ab"},
    )  # fmt: skip
    assert principal.role_for("acme", "personal-0123456789ab") is None


# -- through the API ---------------------------------------------------------------------------------------


@pytest.fixture
async def people(app: Any, admin: str) -> AsyncIterator[dict[str, AsyncClient]]:
    """A signed-in client per person: the administrator, an organisation viewer, and three members of the
    other roles."""
    clients: dict[str, AsyncClient] = {}
    try:
        for email, role in (
            (VIEWER, "viewer"),
            *zip(OTHERS, ("contributor", "approver", "project_owner"), strict=True),
        ):
            client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
            clients[email] = client
            await login(client, email)
            await _org_role(email, role)
        admin_client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        clients[ADMIN] = admin_client
        await login(admin_client, ADMIN)
        yield clients
    finally:
        for client in clients.values():
            await client.aclose()


async def _org_role(email: str, role: str) -> None:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user_id = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        org_id = (await session.execute(select(Organization.id).where(Organization.slug == ORG))).scalar_one()
        await session.execute(
            update(Membership)
            .where(
                Membership.user_id == user_id, Membership.org_id == org_id, Membership.project_id.is_(None)
            )
            .values(role=role)
        )


async def _space_with_a_workflow(email: str) -> Any:
    """The person's space, the kit's workflow published in it (as a task's is)."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == ORG))
        ).scalar_one()
        space = await space_of(session, organisation, user)
        await publish_workflow(session, SYSTEM, space, WORKFLOW, source="template")
        return space


async def _spend(space_id: str, item_id: str, usd: float) -> None:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        session.add(
            CostLedger(
                project_id=space_id, work_item_id=item_id, ts=utcnow(), cost_usd=usd, cost_eur=usd,
                tokens_in=10, tokens_out=5, kind="model", model="m", stage_role="brief",
            )
        )  # fmt: skip


async def test_an_organisation_viewer_controls_and_decides_the_work_of_their_own_space(
    people: dict[str, AsyncClient],
) -> None:
    viewer = people[VIEWER]
    space = await _space_with_a_workflow(VIEWER)

    created = await viewer.post(
        f"/api/v1/projects/{space.id}/work-items", json={"title": "Weekly notes", "workflow": "morning-brief"}
    )
    assert created.status_code == 201, created.text
    item = created.json()["id"]
    for action in ("pause", "resume", "stop"):
        controlled = await viewer.post(f"/api/v1/work-items/{item}/actions", json={"action": action})
        assert controlled.status_code == 202, (action, controlled.text)
    changed = await viewer.patch(f"/api/v1/work-items/{item}", json={"fields": {}})
    assert changed.status_code == 200, changed.text

    # A governed action of the space asks for a project owner's rank: its owner meets it.
    action = await _action(space.id, "Send the notes")
    decided = await viewer.post(
        f"/api/v1/projects/{space.id}/actions/{action}/decision", json={"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text

    # Its spend: the organisation's report, narrowed to the space's work item.
    await _spend(space.id, item, 1.25)
    report = await viewer.get(f"/api/v1/orgs/{ORG}/costs", params={"work_item": item})
    assert report.status_code == 200, report.text
    assert report.json()["total"]["cost_usd"] == pytest.approx(1.25)


async def test_an_organisation_administrator_holds_the_fixed_set_and_no_more_in_their_own_space(
    people: dict[str, AsyncClient],
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user

    admin = people[ADMIN]
    space = await _space_with_a_workflow(ADMIN)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        principal = await principal_for_user(session, user, narrow=False)
    assert principal.spaces == {ORG: space.slug}
    assert {str(p) for p in principal.permissions(ORG, space.slug)} == FIXED_SET
    assert principal.is_platform_admin(), "the organisation role is untouched elsewhere"

    # The space's policy is the organisation's: its owner, administrator or not, does not write it.
    current = await admin.get(f"/api/v1/projects/{space.id}/policy")
    assert current.status_code == 200, current.text
    refused = await admin.put(
        f"/api/v1/projects/{space.id}/policy", json={"yaml": current.json()["yaml"], "activate": True}
    )
    assert refused.status_code == 403, refused.text
    # A rule that asks for an organisation administrator's rank is not met by the owner's role.
    action = await _action(space.id, "Change the firewall", role="org_admin")
    above = await admin.post(
        f"/api/v1/projects/{space.id}/actions/{action}/decision", json={"decision": "approve"}
    )
    assert above.status_code == 403, above.text
    # What the project frame offers an administrator (members, erasure) is not a space's.
    assert (await admin.get(f"/api/v1/projects/{space.id}/members")).status_code == 404
    assert (await admin.delete(f"/api/v1/projects/{space.id}")).status_code == 404


async def test_another_member_of_any_role_reads_nothing_of_someone_else_s_space(
    people: dict[str, AsyncClient],
) -> None:
    viewer = people[VIEWER]
    space = await _space_with_a_workflow(VIEWER)
    created = await viewer.post(
        f"/api/v1/projects/{space.id}/work-items", json={"title": "Mine", "workflow": "morning-brief"}
    )
    assert created.status_code == 201, created.text
    item = created.json()["id"]
    action = await _action(space.id, "Mine too")

    for email in (ADMIN, *OTHERS):
        other = people[email]
        for path in ("/work-items", "/actions", f"/actions/{action}", "/policy"):
            answer = await other.get(f"/api/v1/projects/{space.id}{path}")
            assert answer.status_code == 404, (email, path, answer.text)
        assert (await other.get(f"/api/v1/work-items/{item}")).status_code == 404, email
        assert (
            await other.post(f"/api/v1/work-items/{item}/actions", json={"action": "stop"})
        ).status_code == 404, email
        decided = await other.post(
            f"/api/v1/projects/{space.id}/actions/{action}/decision", json={"decision": "approve"}
        )
        assert decided.status_code == 404, (email, decided.text)


async def test_a_membership_row_never_gives_the_space_owner_role(people: dict[str, AsyncClient]) -> None:
    """Only the module gives it: a row naming it (an older replica, a raw write) grants nothing there, and
    the person's own space still comes from the module."""
    from tranibor_api.db.models import Membership, Organization, Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user

    viewer_space = await _space_with_a_workflow(VIEWER)
    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id).where(Organization.slug == ORG))).scalar_one()
        user = (await session.execute(select(User).where(User.email == OTHERS[0]))).scalar_one()
        space = await session.get(Project, viewer_space.id)
        assert space is not None
        session.add(Membership(user_id=user.id, org_id=org_id, project_id=space.id, role="space_owner"))
        await session.flush()
        principal = await principal_for_user(session, user, narrow=False)
    assert principal.role_for(ORG, viewer_space.slug) is None
    assert principal.permissions(ORG, viewer_space.slug) == frozenset()
    assert principal.spaces[ORG] != viewer_space.slug
