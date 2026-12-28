"""A schedule in a project whose tracker is external files one issue per window, never two (ADR 0113)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.fakes.tracker import FakeTracker
from tranibor_core.domain import NewItem
from tranibor_orchestrator.activities import schedules
from tranibor_orchestrator.train_client import clear_fake_signals, fake_starts

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

#: A Monday, at the minute the weekly schedule fires.
MONDAY = datetime(2026, 10, 19, 6, 0, 30, tzinfo=UTC)
WINDOW = "BILLING-API-weekly-20261019T0600Z"
WEEKLY = {
    "name": "weekly",
    "cron": "0 6 * * mon",
    "title": "Weekly round",
    "body": "Round of {window}.",
    "labels": ["team:platform"],
}


class ScriptedTracker(FakeTracker):
    """Raises `errors` in turn; `files_first`: the issue is created all the same (a lost answer)."""

    def __init__(self, *errors: Exception, files_first: bool = False) -> None:
        super().__init__("ops")
        self.errors = list(errors)
        self.files_first = files_first

    async def create_item(self, data: NewItem) -> str:
        if self.errors:
            if self.files_first:
                await super().create_item(data)
            raise self.errors.pop(0)
        return await super().create_item(data)


async def _external(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, tracker: FakeTracker, **declared: Any
) -> FakeTracker:
    from tranibor_api.db.models import Connector, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import tickets

    clear_fake_signals()
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.config = {**project.config, "schedules": [{**WEEKLY, **declared}]}
        session.add(Connector(project_id=setup.project_id, kind="tracker", type="jira", config={}))

    async def with_the_fake(session: Any, project: Any) -> Any:
        from sqlalchemy import select

        found = select(Connector).where(Connector.project_id == project.id, Connector.kind == "tracker")
        row = (await session.execute(found)).scalar_one_or_none()
        return row, tracker if row is not None else None

    monkeypatch.setattr(tickets, "project_tracker", with_the_fake)
    return tracker


async def _fire(setup: Fixture, now: datetime = MONDAY) -> dict[str, Any]:
    return await schedules.fire_schedules({"project_slug": setup.project_slug, "now": now.isoformat()})


async def _rows(model: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db import models
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(getattr(models, model)))).scalars().all()
    return [r for r in rows if model != "WorkItem" or str(r.initiated_by or "").startswith("schedule:")]


async def test_a_window_files_one_issue_and_starts_its_work_item(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracker = await _external(setup, monkeypatch, ScriptedTracker())

    first = await _fire(setup)
    again = await _fire(setup, MONDAY.replace(minute=40))

    assert first["opened"] == ["ops#1"] and first["refused"] == {}, first
    assert again["opened"] == [] and again["served"] == [WINDOW], again
    (issue,) = tracker.items.values()
    assert issue.title == "Weekly round — 2026-10-19 06:00 UTC"
    assert issue.body.startswith("Round of 2026-10-19.") and "by the schedule `weekly`" in issue.body
    assert {"schedule:weekly", "team:platform", "source:tranibor"} <= set(issue.labels)
    assert "agent-ready" not in issue.labels
    (item,) = await _rows("WorkItem")
    assert item.tracker_key == "ops#1" and item.start_held is False
    assert list(fake_starts()) == [item.temporal_wf_id], fake_starts()
    (row,) = await _rows("ReceivedEvent")
    assert (row.source, row.event_type, row.outcome) == (
        "schedule:weekly",
        "schedule.fired",
        "created_work_item",
    )
    assert row.delivery_id == WINDOW and row.work_item_key == "ops#1" and row.work_item_id == item.id


async def test_two_attempts_at_once_file_one_issue(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    tracker = await _external(setup, monkeypatch, ScriptedTracker())

    both = await asyncio.gather(_fire(setup), _fire(setup), return_exceptions=True)

    opened = [key for fired in both if isinstance(fired, dict) for key in fired["opened"]]
    assert opened == ["ops#1"] and len(tracker.items) == 1, both


@pytest.mark.parametrize(
    "lost", [UpstreamError("jira", "timed out"), UpstreamError("jira", "502", status_code=502)]
)
async def test_a_creation_nobody_can_confirm_is_never_made_again(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, lost: Exception
) -> None:
    """The issue may exist: the row says to look in the tracker, and the next week opens as usual."""
    tracker = await _external(setup, monkeypatch, ScriptedTracker(lost, files_first=True))

    first = await _fire(setup)
    again = await _fire(setup, MONDAY.replace(minute=5))

    assert "weekly" in first["refused"] and again["served"] == [WINDOW], (first, again)
    assert len(tracker.items) == 1 and await _rows("WorkItem") == []
    (row,) = await _rows("ReceivedEvent")
    assert (row.event_type, row.outcome) == ("schedule.filing", "refused")
    assert "look in the tracker" in row.summary

    following = await _fire(setup, MONDAY.replace(day=26))
    assert following["opened"] == ["ops#2"], following


async def test_a_worker_that_dies_while_filing_does_not_file_again(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracker = await _external(
        setup,
        monkeypatch,
        ScriptedTracker(asyncio.CancelledError(), files_first=True),  # type: ignore[arg-type]
    )

    with pytest.raises(asyncio.CancelledError):
        await _fire(setup)
    again = await _fire(setup, MONDAY.replace(minute=5))

    assert again["served"] == [WINDOW] and len(tracker.items) == 1, again


async def test_a_clear_refusal_is_tried_again_and_said_once(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 401 files nothing: once the token is repaired, the same window opens. One row tells the story."""
    refusal = UpstreamError("jira", "401 unauthorized", status_code=401)
    tracker = await _external(setup, monkeypatch, ScriptedTracker(refusal, refusal))

    refused = [await _fire(setup, MONDAY.replace(minute=m)) for m in (0, 1)]
    (row,) = await _rows("ReceivedEvent")
    assert all("401" in fired["refused"]["weekly"] for fired in refused), refused
    assert (row.event_type, row.outcome) == ("schedule.fired", "refused") and "401" in row.summary

    repaired = await _fire(setup, MONDAY.replace(minute=2))
    assert repaired["opened"] == ["ops#1"] and len(tracker.items) == 1, repaired
    (row,) = await _rows("ReceivedEvent")
    assert row.outcome == "created_work_item"


async def test_fields_the_workflow_refuses_file_nothing(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracker = await _external(setup, monkeypatch, ScriptedTracker(), fields={"nope": 1})

    fired = await _fire(setup)

    assert "weekly" in fired["refused"] and not tracker.items, fired


async def test_a_suspended_project_files_nothing(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    tracker = await _external(setup, monkeypatch, ScriptedTracker())
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.status = "suspended"

    fired = await _fire(setup)

    assert fired["skipped"] == "suspended" and not tracker.items, fired


@pytest.mark.parametrize("external", [True, False])
async def test_a_round_still_open_holds_the_next_one(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, external: bool
) -> None:
    """`skip_while_open`: the window is recorded once as `already_open` and not opened late when the round
    ends in the same hour; the following one opens."""
    from tranibor_api.db.models import Connector, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _external(setup, monkeypatch, ScriptedTracker(), skip_while_open=True)
    if not external:
        async with session_scope() as session:
            for connector in (await session.execute(_trackers(Connector, setup))).scalars():
                await session.delete(connector)

    (opened,) = (await _fire(setup))["opened"]
    held = [await _fire(setup, MONDAY.replace(day=26, minute=m)) for m in (0, 1)]
    (item,) = await _rows("WorkItem")
    async with session_scope() as session:
        row = await session.get(WorkItem, item.id)
        assert row is not None
        row.closed_at = utcnow()
    late = await _fire(setup, MONDAY.replace(day=26, minute=30))
    following = await _fire(setup, datetime(2026, 11, 2, 6, 0, tzinfo=UTC))

    assert all(fired["opened"] == [] for fired in [*held, late]), (held, late)
    assert len(following["opened"]) == 1, following
    events = sorted(await _rows("ReceivedEvent"), key=lambda r: str(r.delivery_id))
    assert [r.outcome for r in events] == ["created_work_item", "already_open", "created_work_item"]
    assert opened in events[1].summary


def _trackers(connector: Any, setup: Fixture) -> Any:
    from sqlalchemy import select

    return select(connector).where(connector.project_id == setup.project_id, connector.kind == "tracker")


async def test_a_schedule_does_not_carry_the_start_label() -> None:
    from pydantic import ValidationError
    from tranibor_contracts import ScheduleConfig

    with pytest.raises(ValidationError, match="agent-ready"):
        ScheduleConfig(name="weekly", cron="0 6 * * mon", title="Weekly", labels=["agent-ready"])
