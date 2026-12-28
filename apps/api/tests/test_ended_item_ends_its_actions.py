# SPDX-License-Identifier: Apache-2.0
"""An action that waits for an approval does not outlive its work item or its project (S100-17, #3956).

Two publications were stopped while they waited for an approval. Four days later, their work items closed and
their project archived, both were still offered to the approver, and approving one would have started it."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import ADMIN
from .kits.governed_actions import _action
from .kits.human_actor import _member, _session
from .kits.mcp_admin_kit import mint_token, rpc

LEA = "lea@northwind.dev"


async def _item(client: AsyncClient, pid: str) -> str:
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": "A post"})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _end(item_id: str, outcome: str | None) -> None:
    """The work item is closed: in its workflow's first terminal state of `outcome`, or where it stood."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import work_item_workflow, workflow_model
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        if outcome is not None:
            states = workflow_model(await work_item_workflow(session, item)).states
            item.state = next(n for n, s in states.items() if s.terminal and str(s.outcome) == outcome)
        item.closed_at = utcnow()


async def _archive(pid: str) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, pid)
        assert project is not None
        project.status = "archived"


async def _decide(app: Any, pid: str, action: str, decision: str) -> Any:
    person = await _session(app, LEA)
    try:
        return await person.post(
            f"/api/v1/projects/{pid}/actions/{action}/decision",
            json={"decision": decision, "reason": "the publication was stopped"},
        )
    finally:
        await person.aclose()


async def _offered(app: Any, action: str) -> tuple[bool, bool]:
    """Whether `GET /me/pending` and the organisation's inbox offer the action to Lea."""
    person = await _session(app, LEA)
    try:
        mine = (await person.get("/api/v1/me/pending")).json()["items"]
        inbox = (await person.get("/api/v1/orgs/northwind/actions?status=pending_approval")).json()["items"]
    finally:
        await person.aclose()
    return action in {i["id"] for i in mine}, action in {i["id"] for i in inbox}


@pytest.mark.parametrize("origin", ["transition", "tool"])
async def test_a_stopped_work_items_action_is_offered_to_nobody_and_cannot_be_approved(
    app: Any, client: AsyncClient, project: dict[str, Any], origin: str
) -> None:
    await _member(client, LEA, "project_owner", [])
    item = await _item(client, project["id"])
    action = await _action(project["id"], "Publish the post", origin=origin, work_item_id=item)
    assert await _offered(app, action) == (True, True), "the work item is open: its action waits"

    await _end(item, None)
    assert await _offered(app, action) == (False, False)
    refused = await _decide(app, project["id"], action, "approve")
    assert refused.status_code == 409 and "its work item ended" in refused.text, refused.text
    read = await client.get(f"/api/v1/projects/{project['id']}/actions/{action}")
    assert read.json()["status"] == "pending_approval" and read.json()["decisions"] == [], (
        "nothing was decided"
    )

    rejected = await _decide(app, project["id"], action, "reject")
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected", rejected.text


async def test_an_archived_projects_action_cannot_be_approved(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    await _member(client, LEA, "project_owner", [])
    action = await _action(project["id"], "Publish the post")  # of no work item
    assert await _offered(app, action) == (True, True)
    await _archive(project["id"])
    assert await _offered(app, action) == (False, False)
    refused = await _decide(app, project["id"], action, "approve")
    assert refused.status_code == 409 and "its project is archived" in refused.text, refused.text


async def test_a_delivered_work_item_keeps_what_its_agent_proposed_and_nothing_of_its_transitions(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    """A run may end, and its work item be delivered, before a person approves the write it proposed."""
    await _member(client, LEA, "project_owner", [])
    item = await _item(client, project["id"])
    tool = await _action(project["id"], "Send the note", origin="tool", work_item_id=item)
    step = await _action(project["id"], "Publish the post", origin="transition", work_item_id=item)
    await _end(item, "success")
    assert await _offered(app, tool) == (True, True)
    assert await _offered(app, step) == (False, False)
    approved = await _decide(app, project["id"], tool, "approve")
    assert approved.status_code == 200 and approved.json()["status"] == "approved", approved.text


async def test_the_door_no_longer_says_it_waits(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project["id"])
    await _action(project["id"], "Publish the post", origin="transition", work_item_id=item)
    token = await mint_token(app, ADMIN, "mcp:write")

    async def call(tool: str, **arguments: Any) -> dict[str, Any]:
        answer = await rpc(app, token, "tools/call", {"name": tool, "arguments": arguments})
        return dict(answer["result"]["structuredContent"])

    assert (await call("get_work_item", work_item=item))["actions"][0]["waiting_for_approval"]
    await _end(item, None)
    assert not (await call("get_work_item", work_item=item))["actions"][0]["waiting_for_approval"]
    kinds = [e["kind"] for e in (await call("list_pending_decisions"))["pending"]]
    kinds += [e["kind"] for e in (await call("whats_waiting"))["waiting"]]
    assert "governed_action" not in kinds


async def test_a_work_item_stopped_before_it_started_ends_its_action_with_an_audit_line(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Action, AuditLog, Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.work_item_controls import stop_before_start

    item_id = await _item(client, project["id"])
    waiting = await _action(project["id"], "Publish the post", origin="tool", work_item_id=item_id)
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        item = await session.get(WorkItem, item_id)
        assert row is not None and item is not None
        await stop_before_start(session, SYSTEM, row, item, "not this week")
    async with session_scope(orgs="*") as session:
        action = await session.get(Action, waiting)
        assert action is not None and action.status == "rejected"
        (entry,) = action.decisions
        assert entry["by"] == "the platform" and "the work item ended" in entry["reason"]
        lines = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "action.end"))).scalars().all()
        )
        assert [line.target_id for line in lines] == [waiting]
