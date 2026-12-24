# SPDX-License-Identifier: Apache-2.0
"""A work item born in a member's space brings the space's loops back (S105-19, #3843).

The worker gives a space no catch-up loop and no memory loop while it has nothing to do, and stops the ones
it had; a space's catch-up loop also ends by itself once idle. Those loops end COMPLETED, and the worker's
start policy runs a loop again only after a failure: a birth reuses the id (`ALLOW_DUPLICATE`) and joins a
running loop (`USE_EXISTING`), never doubling it. The fake gateway tells the two policies apart.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.assistant_tasks import WORKFLOW

ORG = "northwind"
ADMIN = "admin@northwind.dev"


async def _admin_space() -> Any:
    """The administrator's space, the kit's workflow published in it."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == ORG))
        ).scalar_one()
        space = await space_of(session, organisation, user)
        await publish_workflow(session, SYSTEM, space, WORKFLOW, source="template")
        return space


async def _file(client: AsyncClient, project_id: str, title: str) -> str:
    created = await client.post(
        f"/api/v1/projects/{project_id}/work-items", json={"title": title, "workflow": "morning-brief"}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def test_a_completed_loop_is_started_again_by_a_birth_and_a_running_one_joined(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.temporal import (
        get_temporal,
        memory_loop_id,
        reconciliation_id,
        start_tracker_reconciliation,
    )

    fake: Any = get_temporal()
    space = await _admin_space()
    loop, memory = reconciliation_id(space.slug, space.org_id), memory_loop_id(space.slug, space.org_id)

    # The loop an earlier worker start gave the space, then stopped (or ended after two idle passes).
    await start_tracker_reconciliation(space.slug, space.org_id)
    assert fake.loop_runs == [loop]
    fake.end(loop)
    await start_tracker_reconciliation(space.slug, space.org_id)
    assert fake.loop_runs == [loop], "the worker's policy never runs a COMPLETED loop again: the trap"

    await _file(client, space.id, "Weekly notes")

    assert fake.loop_runs == [loop, loop, memory], "the birth starts both loops again"
    assert fake.started[loop]["project_org_id"] == space.org_id
    assert fake.started[loop]["interval_seconds"] > 0
    assert (loop, "reconcile_now", {}) in fake.signals, "the loop reads the new work item at once"

    await _file(client, space.id, "Monthly notes")
    assert fake.loop_runs == [loop, loop, memory], "a running loop is joined, never doubled"


async def test_a_team_project_s_birth_starts_no_loop(client: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api.temporal import get_temporal

    fake: Any = get_temporal()
    created = await client.post(f"/api/v1/projects/{project['id']}/work-items", json={"title": "Fix totals"})
    assert created.status_code == 201, created.text
    assert fake.loop_runs == [], "a team project's loops run whatever it holds"


async def test_a_space_whose_policy_keeps_no_memory_gets_only_its_catch_up(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.space_policy import derive_into, policy_of
    from tranibor_api.temporal import get_temporal, reconciliation_id

    fake: Any = get_temporal()
    space = await _admin_space()
    async with session_scope(orgs="*") as session:
        # The organisation's space policy keeps no memory, derived into the space (ADR 0348 §6).
        policy = (await policy_of(session, space.org_id)).model_copy(update={"memory_enabled": False})
        row = await session.get(Project, space.id)
        assert row is not None
        assert await derive_into(session, row, policy) is not None

    await _file(client, space.id, "Weekly notes")

    assert fake.loop_runs == [reconciliation_id(space.slug, space.org_id)]


async def test_a_birth_stands_when_temporal_does_not_answer(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Best effort: a catch-up loop Temporal refused neither fails the birth nor keeps the memory loop from
    starting; the next worker start gives the space its catch-up loop (it holds an open work item)."""
    from tranibor_api.temporal import get_temporal, memory_loop_id

    fake: Any = get_temporal()
    space = await _admin_space()

    async def away(workflow_id: str, payload: dict[str, Any]) -> str:
        raise RuntimeError("Temporal is away")

    monkeypatch.setattr(fake, "ensure_reconciliation", away)

    await _file(client, space.id, "Weekly notes")

    assert fake.loop_runs == [memory_loop_id(space.slug, space.org_id)]
