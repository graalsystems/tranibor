"""A member's space polls and ingests only when it has something to (S105-19, #3843).

Since S105-03 every member has a space. The worker started a catch-up loop (every minute) and a memory loop
for every active project: some 200 spaces with nothing in them added some 200 loops that starved the
`tracker` queue. Now a space gets a catch-up loop only with schedules or an open work item, a memory loop
only with a work item; the worker stops the loops of the others; a space's catch-up loop ends by itself after
two idle passes; and a work item born in a space brings its loops back.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from tranibor_orchestrator.activities import tracker as tracker_activities
from tranibor_orchestrator.train_client import clear_fake_signals, fake_signals, fake_starts

from .conftest import Fixture, recording_history

pytestmark = pytest.mark.asyncio

#: Enough spaces for the assertion to be about all of them, few enough for a shared machine.
SPACES = 6
WEEKLY = {"name": "weekly", "cron": "0 6 * * mon", "title": "Weekly review"}


async def _org_id(setup: Fixture) -> str:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        return project.org_id


async def _space(setup: Fixture, name: str, *, schedules: bool = False, items: tuple[bool, ...] = ()) -> str:
    """A member `name` of the fixture's organisation and their space; its slug. `items` files one work item
    per entry in it, open when the entry is `True`, closed otherwise; `schedules` declares a schedule."""
    from tranibor_api.db.models import Membership, Organization, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    org_id = await _org_id(setup)
    async with session_scope(orgs="*") as session:
        org = await session.get(Organization, org_id)
        assert org is not None
        user = User(email=f"{name}@northwind.test", display_name=name)
        session.add(user)
        await session.flush()
        session.add(Membership(org_id=org_id, user_id=user.id, role="contributor"))
        await session.flush()
        space = await space_of(session, org, user)
        if schedules:
            space.config = {**space.config, "schedules": [WEEKLY]}
        for number, open_ in enumerate(items, start=1):
            session.add(
                WorkItem(
                    project_id=space.id,
                    tracker_key=f"ME-{number}",
                    title=f"Item {number}",
                    state="inbox" if open_ else "done",
                    closed_at=None if open_ else datetime(2026, 12, 1, tzinfo=UTC),
                )
            )
        await session.flush()
        return space.slug


@pytest.fixture
async def gateway(setup: Fixture) -> AsyncIterator[Any]:
    """The API's Temporal gateway, a fresh fake, for the starts a birth makes."""
    from tranibor_api.temporal import FakeTemporal, set_temporal

    fake = FakeTemporal()
    set_temporal(fake)
    yield fake
    set_temporal(None)


def _reconcile(slug: str, org_id: str) -> str:
    from tranibor_core.reconciliation_scope import reconciliation_loop_id

    return reconciliation_loop_id(slug, org_id)


def _memory(slug: str, org_id: str) -> str:
    from tranibor_core.memory_scope import memory_loop_id

    return memory_loop_id(slug, org_id)


async def test_spaces_with_nothing_to_do_get_no_loop_and_theirs_are_stopped(setup: Fixture) -> None:
    """The finding: N spaces, no schedule, no work item, no loop started; and the loops an earlier start
    gave them are told to stop. The team project keeps both of its loops, and no stop."""
    from tranibor_orchestrator import worker

    org_id = await _org_id(setup)
    spaces = [await _space(setup, f"member{n}") for n in range(SPACES)]
    clear_fake_signals()

    assert await worker.start_reconciliation_loops() == [setup.project_slug]
    assert await worker.start_memory_loops() == [setup.project_slug]

    assert set(fake_starts()) == {_reconcile(setup.project_slug, org_id), _memory(setup.project_slug, org_id)}
    for slug in spaces:
        assert fake_signals(_reconcile(slug, org_id)) == [("stop", {})], slug
        assert fake_signals(_memory(slug, org_id)) == [("stop", {})], slug
    assert fake_signals(_reconcile(setup.project_slug, org_id)) == []
    assert fake_signals(_memory(setup.project_slug, org_id)) == []


async def test_a_team_project_s_loop_is_never_stopped_here(setup: Fixture) -> None:
    """A team project whose policy keeps no memory gets no memory loop, as before; but the worker does not
    stop it either: what it needs is decided where its policy changes, not by the cleanup of spaces."""
    from sqlalchemy import select
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator import worker

    org_id = await _org_id(setup)
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        row.json_doc = {
            **row.json_doc,
            "memory": {**dict(row.json_doc.get("memory") or {}), "enabled": False},
        }
    clear_fake_signals()

    assert await worker.start_memory_loops() == []
    assert fake_signals(_memory(setup.project_slug, org_id)) == []


async def test_a_space_gets_the_loops_of_what_it_holds(setup: Fixture) -> None:
    """An open work item or a schedule: a catch-up loop. A work item at all: a memory loop. Only closed work
    items: a memory loop, no catch-up loop (and its catch-up loop is stopped)."""
    from tranibor_orchestrator import worker

    org_id = await _org_id(setup)
    open_item = await _space(setup, "open", items=(True, False))
    scheduled = await _space(setup, "scheduled", schedules=True)
    closed = await _space(setup, "closed", items=(False,))
    empty = await _space(setup, "empty")
    clear_fake_signals()

    await worker.start_reconciliation_loops()
    await worker.start_memory_loops()

    started = set(fake_starts())
    assert {_reconcile(open_item, org_id), _reconcile(scheduled, org_id)} <= started
    assert {_memory(open_item, org_id), _memory(closed, org_id)} <= started
    for absent in (_reconcile(closed, org_id), _reconcile(empty, org_id), _memory(scheduled, org_id)):
        assert absent not in started, absent
    assert _memory(empty, org_id) not in started
    stopped = {workflow_id for workflow_id, signals in fake_signals().items() if ("stop", {}) in signals}
    assert stopped == {
        _reconcile(closed, org_id),
        _reconcile(empty, org_id),
        _memory(scheduled, org_id),
        _memory(empty, org_id),
    }


async def test_a_stop_that_fails_does_not_stop_the_worker_s_start(setup: Fixture, monkeypatch: Any) -> None:
    from tranibor_orchestrator import worker

    await _space(setup, "member")
    clear_fake_signals()

    async def refused(workflow_id: str) -> bool:
        raise RuntimeError("Temporal is away")

    monkeypatch.setattr("tranibor_orchestrator.train_client.stop_loop", refused)
    assert await worker.start_reconciliation_loops() == [setup.project_slug]


async def test_reconcile_tracker_says_when_a_space_is_idle(setup: Fixture) -> None:
    from tranibor_adapters.tracker.internal import InternalTracker

    setup.adapters.tracker = InternalTracker()  # a space's tracker: its own work items
    org_id = await _org_id(setup)
    empty = await _space(setup, "empty", items=(False,))
    busy = await _space(setup, "busy", items=(True,))
    scheduled = await _space(setup, "scheduled", schedules=True)

    async def pass_of(slug: str) -> dict[str, Any]:
        return await tracker_activities.reconcile_tracker({"project_slug": slug, "project_org_id": org_id})

    assert (await pass_of(empty)).get("idle") is True
    assert "idle" not in await pass_of(busy), "an open work item is something to catch up"
    assert "idle" not in await pass_of(scheduled), "a schedule is something to fire"
    # A team project with nothing open either: its loop still polls its tracker.
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.closed_at = datetime(2026, 12, 1, tzinfo=UTC)
    assert "idle" not in await pass_of(setup.project_slug), "a team project's loop never ends on idle"


async def test_a_work_item_born_in_a_space_brings_its_loops_back(setup: Fixture, gateway: Any) -> None:
    """The trap: a space's loop that was stopped, or ended idle, is COMPLETED, and the worker's start policy
    ("again only after a failure") never runs it again. A birth reuses the id."""
    from tranibor_api.temporal import start_tracker_reconciliation

    org_id = await _org_id(setup)
    slug = await _space(setup, "member")
    loop, memory = _reconcile(slug, org_id), _memory(slug, org_id)

    await start_tracker_reconciliation(slug, org_id)
    assert gateway.loop_runs == [loop]
    gateway.end(loop)  # stopped by the worker, or ended after two idle passes
    await start_tracker_reconciliation(slug, org_id)
    assert gateway.loop_runs == [loop], "the start policy of the worker does not run a completed loop again"

    await _born(setup, slug)

    assert gateway.loop_runs == [loop, loop, memory], gateway.loop_runs
    assert (loop, "reconcile_now", {}) in gateway.signals, "a running loop is woken, a new one told at once"

    await _born(setup, slug, key="ME-2")
    assert gateway.loop_runs == [loop, loop, memory], "a running loop is joined, never doubled"

    # A team project's births start nothing: its loops run whatever it holds.
    await _born(setup, setup.project_slug, key="TEAM-1")
    assert gateway.loop_runs == [loop, loop, memory]


async def _born(setup: Fixture, slug: str, *, key: str = "ME-1") -> str:
    """A work item born in project `slug` through the one constructor; its id."""
    from sqlalchemy import select
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import WorkItemBirth, new_work_item

    org_id = await _org_id(setup)
    async with session_scope(orgs="*") as session:
        project = (
            await session.execute(select(Project).where(Project.slug == slug, Project.org_id == org_id))
        ).scalar_one()
        item = await new_work_item(
            session, project, WorkItemBirth(tracker_key=key, title="Read the contract")
        )
        return item.id


async def test_an_open_item_whose_start_failed_is_caught_up(setup: Fixture, gateway: Any) -> None:
    """A work item filed in a space whose interpreter's start was lost: the birth started the space's loop,
    the open item keeps it (and gives it one at the worker's start), and its pass starts the item."""
    from tranibor_adapters.tracker.internal import InternalTracker
    from tranibor_orchestrator import worker

    setup.adapters.tracker = InternalTracker()  # a space's tracker: its own work items
    org_id = await _org_id(setup)
    slug = await _space(setup, "member")
    clear_fake_signals()

    await _born(setup, slug)  # nobody starts its interpreter: the start was lost

    assert _reconcile(slug, org_id) in gateway.loop_runs
    caught_up = await tracker_activities.reconcile_tracker({"project_slug": slug, "project_org_id": org_id})
    assert caught_up["started"] == ["ME-1"] and "idle" not in caught_up, caught_up
    assert any(workflow_id.endswith("ME-1") for workflow_id in fake_starts()), fake_starts()
    assert slug in await worker.start_reconciliation_loops(), (
        "an open item gets its loop at the worker's start"
    )


async def _loop_until_end(temporal_env: Any, results: list[dict[str, Any]], *, signal_on: int = 0) -> Any:
    """Run `TrackerReconciliation` with fake activities: pass `n` returns `results[n]` (the last one
    repeated). With `signal_on`, the pass of that number sends `reconcile_now` before it returns."""
    from temporalio import activity
    from temporalio.worker import Worker
    from tranibor_orchestrator.workflows.reconciliation import TrackerReconciliation

    passes: list[int] = []
    workflow_id = f"reconcile-{uuid.uuid4()}"
    client = temporal_env.client

    @activity.defn(name="fire_schedules")
    async def fire(payload: dict[str, Any]) -> dict[str, Any]:
        return {"opened": [], "served": [], "refused": {}}

    @activity.defn(name="reconcile_tracker")
    async def reconcile(payload: dict[str, Any]) -> dict[str, Any]:
        passes.append(len(passes) + 1)
        if passes[-1] == signal_on:
            await client.get_workflow_handle(workflow_id).signal("reconcile_now", {})
        return results[min(len(passes), len(results)) - 1]

    async with (
        Worker(client, task_queue="tracker", activities=[fire, reconcile]),
        Worker(client, task_queue="test", workflows=[TrackerReconciliation]),
    ):
        handle = await client.start_workflow(
            "TrackerReconciliation",
            {"project_slug": "personal-0a1b2c3d4e5f", "project_org_id": "org-7", "interval_seconds": 1},
            id=workflow_id,
            task_queue="test",
        )
        status: dict[str, Any] = {}
        for _ in range(200):
            status = await handle.query("status")
            if status["stopped"] or status["passes"] >= 6:
                break
            await temporal_env.sleep(1)
        if not status["stopped"]:
            await handle.signal("stop")
        return await handle.result(), await handle.fetch_history()


IDLE = {"candidates": 0, "created": [], "started": [], "reopened": [], "skipped": [], "idle": True}
BUSY = {"candidates": 1, "created": [], "started": [], "reopened": [], "skipped": []}


async def test_an_idle_space_s_loop_ends_after_two_idle_passes(temporal_env: Any) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    outcome, history = await _loop_until_end(temporal_env, [IDLE])

    assert outcome == {"passes": 2, "stopped": True, "idle": True}, outcome
    # Archived for `tests/replay` (`TRANIBOR_RECORD_HISTORY=1`): the end is behind its patch.
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        histories = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
        target = histories / "reconcile-space-idle-S105-19.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_a_pass_with_something_to_do_keeps_the_loop(temporal_env: Any) -> None:
    outcome, _ = await _loop_until_end(temporal_env, [IDLE, BUSY, IDLE, BUSY])

    assert "idle" not in outcome and outcome["passes"] >= 6, "idle passes that are not in a row end nothing"


async def test_a_reconcile_now_between_two_idle_passes_keeps_the_loop_one_more_pass(
    temporal_env: Any,
) -> None:
    """A work item born while the loop runs wakes it: the passes that ran before it no longer count, so a
    pass that read before the birth's commit cannot end the loop."""
    outcome, _ = await _loop_until_end(temporal_env, [IDLE], signal_on=2)

    assert outcome == {"passes": 3, "stopped": True, "idle": True}, outcome
