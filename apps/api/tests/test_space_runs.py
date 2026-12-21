# SPDX-License-Identifier: Apache-2.0
"""A space's runs are held by their owner, a manual run joins the open one, and a stale one is stopped
(ADR 0348 §9, S105-08).

- **Held**: a work item of a space is held by its owner whatever started it; a scheduled task run, born unheld
  before, is listed by `/me/work-items` for its owner, and the owner cannot let go of it until it ends.
- **Single**: a click on "Run now" (a task) or "Make again" (an artifact) answers the open run instead of
  starting a second one; `again=true` asks for another.
- **Stale**: the task loop's sweep stops an open work item of a space whose interpreter has not moved for 24
  hours, with the reason `stale`, and tells its owner once; a fresh one, one paused by its owner and one that
  waits for a person are left alone; a pass is bounded, idempotent, and runs at most once per ten minutes.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .kits.assistant_tasks import (  # noqa: F401
    TASKS,
    _pass,
    _produce,
    _ready,
    _runs,
    _subscriber,
    at,
    markets,
    offline,
)
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.make_again import API, _again, _made_once
from .kits.make_jobs import checker, store  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

MINE = "mine@northwind.dev"
WORK = "/api/v1/me/work-items"


async def _holder(item_id: str) -> tuple[str | None, str | None]:
    from tranibor_api.db.models import User, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        user = await session.get(User, row.responsible_user_id) if row.responsible_user_id else None
        return (user.email if user else None), row.responsible_state


async def _end(item_id: str) -> None:
    """The work item ends, as its interpreter would close it."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.closed_at = utcnow()


# ───────────────────────────── held by the owner ─────────────────────────────


async def test_a_scheduled_run_is_held_by_its_owner_and_listed_in_their_work(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    await _ready(client)
    paris = await _subscriber(client, app, "paris@northwind.dev")
    put = await paris.put(f"{TASKS}/morning_brief", json={"kind": "schedule", "timezone": "Europe/Paris"})
    assert put.status_code == 200, put.text
    assert list((await _pass(at(6, 30))).values()) == ["schedule:20300107T0630Z"]
    ((item, owner),) = await _runs()
    assert owner == "paris@northwind.dev"
    # Started by the schedule, not by a person: offered to the owner (`accepted` is only their own gesture).
    assert await _holder(item.id) == ("paris@northwind.dev", "offered")

    listed = await paris.get(WORK)
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()["items"]] == [item.id], (
        "the space's run is in its owner's work"
    )

    # Held until it ends: letting go would only hide it again.
    for gesture in ("release", "refuse"):
        kept = await paris.post(f"/api/v1/work-items/{item.id}/responsible/{gesture}", json={})
        assert kept.status_code == 409 and kept.json()["code"] == "held_until_it_ends", kept.text
    assert await _holder(item.id) == ("paris@northwind.dev", "offered")


async def test_the_owner_s_own_click_is_held_and_listed(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    await _ready(client)
    mine = await _subscriber(client, app, MINE)
    ran = await mine.post(f"{TASKS}/morning_brief/run")
    assert ran.status_code == 201, ran.text
    # The task's own principal carries no credential: offered, as a schedule's would be; listed either way.
    assert (await _holder(ran.json()["work_item_id"]))[0] == MINE
    assert [row["id"] for row in (await mine.get(WORK)).json()["items"]] == [ran.json()["work_item_id"]]


# ───────────────────────────── a single open run ─────────────────────────────


async def test_two_clicks_make_one_run_and_again_makes_another(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    await _ready(client)
    mine = await _subscriber(client, app, MINE)
    first = await mine.post(f"{TASKS}/morning_brief/run")
    second = await mine.post(f"{TASKS}/morning_brief/run")
    assert first.status_code == second.status_code == 201, second.text
    assert second.json() == first.json(), "the open run is answered, nothing starts"
    assert len(await _runs(MINE)) == 1

    another = await mine.post(f"{TASKS}/morning_brief/run", params={"again": "true"})
    assert another.status_code == 201, another.text
    assert another.json()["work_item_id"] != first.json()["work_item_id"]
    assert len(await _runs(MINE)) == 2

    # Once the runs ended, a click starts a new one.
    await _produce(first.json()["work_item_id"], brief="Done")
    await _end(another.json()["work_item_id"])
    third = await mine.post(f"{TASKS}/morning_brief/run")
    assert third.json()["work_item_id"] not in {first.json()["work_item_id"], another.json()["work_item_id"]}
    assert len(await _runs(MINE)) == 3


async def test_a_click_joins_the_open_scheduled_run_but_not_another_person_s(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    await _ready(client)
    paris = await _subscriber(client, app, "paris@northwind.dev")
    other = await _subscriber(client, app, "other@northwind.dev")
    await paris.put(f"{TASKS}/morning_brief", json={"kind": "schedule", "timezone": "Europe/Paris"})
    await _pass(at(6, 30))
    ((scheduled, _),) = await _runs()
    joined = await paris.post(f"{TASKS}/morning_brief/run")
    assert joined.json()["work_item_id"] == scheduled.id
    theirs = await other.post(f"{TASKS}/morning_brief/run")
    assert theirs.json()["work_item_id"] != scheduled.id, "another person's space is not mine"


async def test_making_an_artifact_again_twice_makes_one_run_and_again_another(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    _, _, artifact = await _made_once(client)
    first = await _again(client, artifact)
    second = await client.post(f"{API}/artifacts/{artifact}/again")
    assert second.status_code == 201, second.text
    assert second.json()["work_item_id"] == first.id, "the open run is answered, nothing starts"
    another = await client.post(f"{API}/artifacts/{artifact}/again", params={"again": "true"})
    assert another.status_code == 201, another.text
    assert another.json()["work_item_id"] != first.id


# ───────────────────────────── the stale sweep ─────────────────────────────


async def _clicked(mine: AsyncClient, count: int = 1) -> list[str]:
    ids: list[str] = []
    for _ in range(count):
        ran = await mine.post(f"{TASKS}/morning_brief/run", params={"again": "true"})
        assert ran.status_code == 201, ran.text
        ids.append(ran.json()["work_item_id"])
    return ids


async def _sweep(hours: float, limit: int | None = None) -> list[str]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.stale_runs import BATCH, sweep
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        return await sweep(session, now=utcnow() + timedelta(hours=hours), limit=limit or BATCH)


async def _told(kind: str = "run_stale") -> list[tuple[str, str]]:
    from tranibor_api.db.models import PersonalNotice, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(User.email, PersonalNotice.reference)
            .join(User, User.id == PersonalNotice.user_id)
            .where(PersonalNotice.kind == kind)
        )
        return sorted((email, reference) for email, reference in rows.tuples())


def _stops() -> list[tuple[str, Any]]:
    from tranibor_api.temporal import FakeTemporal, get_temporal

    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    return [(wid, payload) for wid, name, payload in fake.signals if name == "control"]


async def test_an_item_whose_interpreter_has_not_moved_for_a_day_is_stopped_and_its_owner_told(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _ready(client)
    mine = await _subscriber(client, app, MINE)
    (item_id,) = await _clicked(mine)

    assert await _sweep(23) == [], "a fresh run is left alone"
    assert _stops() == [] and await _told() == []

    assert await _sweep(25) == [item_id]
    ((workflow_id, control),) = _stops()
    assert (control["action"], control["reason"]) == ("stop", "stale"), "the interpreter is told to stop"
    assert await _told() == [(MINE, item_id)], "its owner is told once"
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None and row.temporal_wf_id == workflow_id

    # Idempotent: the interpreter has been asked; the next pass stops nothing and tells nobody again.
    assert await _sweep(26) == []
    assert len(_stops()) == 1 and await _told() == [(MINE, item_id)]


async def test_an_item_whose_interpreter_is_gone_is_closed_by_the_sweep(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import FakeTemporal, get_temporal

    await _ready(client)
    mine = await _subscriber(client, app, MINE)
    (item_id,) = await _clicked(mine)
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None and row.temporal_wf_id is not None
        workflow_id = row.temporal_wf_id
    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    fake.gone.add(workflow_id)  # the interpreter died: nobody receives a signal (the production case)

    assert await _sweep(25) == [item_id]
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None and row.closed_at is not None, "closed here, as a person's stop would"
    assert await _told() == [(MINE, item_id)]
    assert [row["id"] for row in (await mine.get(WORK)).json()["items"]] == [], "no longer open work"


async def test_an_item_that_waits_for_a_person_or_was_paused_is_not_stale(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    from tranibor_api.db.models import Event, HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _ready(client)
    mine = await _subscriber(client, app, MINE)
    waiting, paused, moved = await _clicked(mine, 3)
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, waiting)
        assert row is not None
        session.add(
            HumanRequest(
                work_item_id=row.id,
                project_id=row.project_id,
                transition_id="t-done",
                kind="approval",
                payload={},
                requested_at=utcnow(),
            )
        )
        held = await session.get(WorkItem, paused)
        assert held is not None
        held.paused = True
    # An event ten hours on is a move: the sweep at 25 hours reads the item as moving.
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, moved)
        assert row is not None
        session.add(
            Event(
                project_id=row.project_id,
                work_item_id=row.id,
                type="tranibor.workitem.state_changed",
                payload={},
                ts=utcnow() + timedelta(hours=10),
            )
        )
    assert await _sweep(25) == []
    assert await _told() == []


async def test_the_sweep_is_bounded_and_runs_at_most_every_ten_minutes(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    from tranibor_api.services import stale_runs
    from tranibor_core import utcnow

    await _ready(client)
    mine = await _subscriber(client, app, MINE)
    ids = await _clicked(mine, 3)

    first = await _sweep(25, limit=2)
    assert len(first) == 2, "a pass stops at most its batch"
    assert await _sweep(25, limit=2) == [i for i in ids if i not in first], "the rest at the next pass"
    assert await _sweep(25, limit=2) == []
    assert sorted(reference for _, reference in await _told()) == sorted(ids)

    # The task loop's call: once per ten minutes per replica, whatever the loop's pace.
    more = await _clicked(mine, 1)
    start = utcnow() + timedelta(hours=23, minutes=55)
    stale_runs.forget_the_last_sweep()
    try:
        assert await stale_runs.sweep_when_due(now=start) == [], "not stale yet"
        assert await stale_runs.sweep_when_due(now=start + timedelta(minutes=6)) == [], "swept 6 minutes ago"
        assert await stale_runs.sweep_when_due(now=start + timedelta(minutes=10)) == more
    finally:
        stale_runs.forget_the_last_sweep()
