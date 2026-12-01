"""`migrate`: the API reads and checks the target definition, the interpreter receives it (ADR 0031, S16-05).

The API passed `workflow_def_id` alone, and the interpreter, which does no input/output, validated
the control message itself as a workflow definition: the work item died. A migration is now
checked here, before any signal: the definition belongs to the project, the work item's current
state exists in it or is mapped, and no run is in progress. A person asked does not hold it (ADR 0308 §6).
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .kits.work_item_migration import make_work_item, signals_of

ARRIVAL = """apiVersion: tranibor/v1
kind: Workflow
metadata: {name: onboarding, version: 1}
actors:
  hr: {type: human, group: hr}
states:
  request: {display: Request, kind: wait}
  done: {display: Done, terminal: true}
transitions:
  - {id: t-do, from: request, to: done, by: hr}
"""


async def _target(client: AsyncClient, project: dict[str, Any]) -> str:
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflows/onboarding", json={"yaml": ARRIVAL}
    )
    assert published.status_code == 200, published.text
    return str(published.json()["id"])


async def _migrate(client: AsyncClient, item: dict[str, Any], **body: Any) -> Any:
    return await client.post(f"/api/v1/work-items/{item['id']}/actions", json={"action": "migrate", **body})


async def _started(client: AsyncClient, item: dict[str, Any]) -> dict[str, Any]:
    """The work item with its interpreter: a migration is then a message to it."""
    ready = await client.post(f"/api/v1/work-items/{item['id']}/actions", json={"action": "mark_agent_ready"})
    assert ready.status_code == 202, ready.text
    return item


async def test_the_definition_leaves_with_the_signal(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _started(client, await make_work_item(client, project))
    target = await _target(client, project)
    response = await _migrate(client, item, workflow_def_id=target, state_mapping={item["state"]: "request"})
    assert response.status_code == 202, response.text
    (_, name, control), *_ = [s for s in signals_of() if s[1] == "control"]
    assert name == "control"
    assert control["workflow"]["metadata"] == {"name": "onboarding", "version": 1}
    assert control["workflow_def_id"] == target
    assert control["state_mapping"] == {item["state"]: "request"}


async def test_an_impossible_migration_does_not_leave(client: AsyncClient, project: dict[str, Any]) -> None:
    item, target = await make_work_item(client, project), await _target(client, project)
    without_mapping = await _migrate(client, item, workflow_def_id=target)
    assert without_mapping.status_code == 422, without_mapping.text
    assert item["state"] in without_mapping.text, "the refusal names the missing state"
    without_target = await _migrate(client, item, state_mapping={item["state"]: "request"})
    assert without_target.status_code == 422, without_target.text
    unknown = await _migrate(client, item, workflow_def_id="not-a-definition")
    assert unknown.status_code == 404, unknown.text
    assert not [s for s in signals_of() if s[1] == "control"], "nothing is passed on"


async def test_the_definition_of_another_project_is_not_found(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    other = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "hr", "name": "HR", "config": {"slug": "hr", "org": "northwind"}},
    )
    assert other.status_code == 201, other.text
    foreign = await _target(client, other.json())
    item = await make_work_item(client, project)
    response = await _migrate(client, item, workflow_def_id=foreign, state_mapping={item["state"]: "request"})
    assert response.status_code == 404, response.text


async def test_a_busy_work_item_does_not_migrate(client: AsyncClient, project: dict[str, Any]) -> None:
    """A run in progress: the state would move before the migration, and the mapping checked here would no
    longer hold."""
    from sqlalchemy import select
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    item, target = await make_work_item(client, project), await _target(client, project)
    mapping = {item["state"]: "request"}
    async with session_scope() as session:
        session.add(
            Run(project_id=project["id"], work_item_id=item["id"], status="running", stage_role="build")
        )
    running = await _migrate(client, item, workflow_def_id=target, state_mapping=mapping)
    assert running.status_code == 409 and "run" in running.text, running.text

    async with session_scope() as session:
        for run in (await session.execute(select(Run))).scalars():
            run.status = "succeeded"
    free = await _migrate(client, item, workflow_def_id=target, state_mapping=mapping)
    assert free.status_code == 202, free.text


async def test_a_work_item_waiting_for_a_person_migrates(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """ADR 0308 §6: `migrate` was refused while a person was asked, where `reroute` was accepted (2026-12-17).
    It is passed on as `reroute` is: the interpreter closes the request as superseded, and asks the step of
    the arrival state (`apps/orchestrator/tests/test_workflow_change_keeps_moving.py`). The API closes nothing
    itself: the interpreter alone knows when the migration applies."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    item, target = (
        await _started(client, await make_work_item(client, project)),
        await _target(client, project),
    )
    async with session_scope() as session:
        request = HumanRequest(
            project_id=project["id"], work_item_id=item["id"], kind="task", requested_at=utcnow()
        )
        session.add(request)
    moved = await _migrate(client, item, workflow_def_id=target, state_mapping={item["state"]: "request"})
    assert moved.status_code == 202, moved.text
    (control,) = [s[2] for s in signals_of() if s[1] == "control"]
    assert (control["action"], control["workflow_def_id"]) == ("migrate", target)
    async with session_scope() as session:
        read = await session.get(HumanRequest, request.id)
        assert read is not None and read.decided_at is None


async def _pause(client: AsyncClient, item: dict[str, Any]) -> None:
    paused = await client.post(f"/api/v1/work-items/{item['id']}/actions", json={"action": "pause"})
    assert paused.status_code == 202, paused.text


async def test_a_migration_sent_during_a_pause_is_written_on_the_work_item(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """ADR 0308 §6: a paused interpreter applies a migration at the resume; nothing said it waited. The work
    item now says so until the interpreter records it (`record_migration` clears it)."""
    item, target = (
        await _started(client, await make_work_item(client, project)),
        await _target(client, project),
    )
    mapping = {item["state"]: "request"}
    at_once = await _migrate(client, item, workflow_def_id=target, state_mapping=mapping)
    assert at_once.status_code == 202, at_once.text
    read = await client.get(f"/api/v1/work-items/{item['id']}")
    assert "pending_migration" not in read.json(), "not paused: it migrates at once, nothing waits"

    await _pause(client, item)
    held = await _migrate(client, item, workflow_def_id=target, state_mapping=mapping)
    assert held.status_code == 202, held.text
    waiting = (await client.get(f"/api/v1/work-items/{item['id']}")).json()["pending_migration"]
    assert {key: waiting[key] for key in ("workflow", "version", "action")} == {
        "workflow": "onboarding",
        "version": 1,
        "action": "migrate",
    }
    assert waiting["by"] and waiting["at"]


async def test_a_reroute_sent_during_a_pause_is_written_on_the_work_item(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _started(client, await make_work_item(client, project))
    await _target(client, project)
    await _pause(client, item)
    moved = await client.post(
        f"/api/v1/work-items/{item['id']}/actions", json={"action": "reroute", "workflow": "onboarding"}
    )
    assert moved.status_code == 202, moved.text
    waiting = (await client.get(f"/api/v1/work-items/{item['id']}")).json()["pending_migration"]
    assert (waiting["workflow"], waiting["action"]) == ("onboarding", "reroute")


async def test_a_work_item_nobody_started_moves_without_starting(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """It has no interpreter: the migration answered 409 and asked to start it, its agents included, to
    move it (2026-12-15: 34 work items waiting in their first state could not follow a new version)."""
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, Event, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import get_temporal

    item, target = await make_work_item(client, project), await _target(client, project)
    unmapped = await _migrate(client, item, workflow_def_id=target)
    assert unmapped.status_code == 422, "the same checks as for a started one"
    moved = await _migrate(client, item, workflow_def_id=target, state_mapping={item["state"]: "request"})
    assert moved.status_code == 202, moved.text

    async with session_scope() as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        assert (row.workflow_def_id, row.state, row.temporal_wf_id) == (target, "request", None)
        events = (
            await session.execute(select(Event).where(Event.type == "tranibor.workitem.migrated"))
        ).scalars()
        (event,) = [e for e in events if e.work_item_id == item["id"]]
        assert event.payload["workflow"] == "onboarding@1"
        assert (event.payload["from_state"], event.payload["to_state"]) == (item["state"], "request")
        audited = select(AuditLog).where(AuditLog.action == "workitem.migrate")
        assert len((await session.execute(audited)).scalars().all()) == 1
    assert not get_temporal().started, "no interpreter is started"  # type: ignore[attr-defined]
    assert not [s for s in signals_of() if s[1] == "control"], "and none is written to"


async def test_an_ended_work_item_does_not_move(client: AsyncClient, project: dict[str, Any]) -> None:
    """Ended before it started: its record stays the one it ended with."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    item, target = await make_work_item(client, project), await _target(client, project)
    async with session_scope() as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.closed_at, pinned = utcnow(), row.workflow_def_id
    await _migrate(client, item, workflow_def_id=target, state_mapping={item["state"]: "request"})
    async with session_scope() as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None and row.workflow_def_id == pinned
