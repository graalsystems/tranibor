"""An organisation's months (S110-03, S110-04, ADR 0383): the figures, the closing, what a month nobody
recorded reads as, who may read them, the CSV and the series."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from tranibor_core import utcnow

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.usage import born, org_id_of, runs, were_active

ROUTE, PLATFORM = "/api/v1/orgs/northwind/usage", "/api/v1/platform/usage"
JUNE, JULY = date(2026, 6, 1), date(2026, 7, 1)


def june(day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(2026, 6, day, hour, minute, tzinfo=UTC)


async def _recording_since_june() -> None:
    """An organisation older than the recording, which began on the first of June."""
    await born("northwind", datetime(2025, 1, 1, tzinfo=UTC))
    await _pass(june(1))


async def _pass(now: datetime, retention: int = 25) -> dict[str, int]:
    from tranibor_api.services.usage_months import usage_pass

    return await usage_pass(now, retention)


async def _figures(org_id: str, month: date, now: datetime | None = None) -> Any:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_months import figures_of

    async with session_scope(orgs="*") as session:
        return await figures_of(session, org_id, month, now or datetime(2026, 9, 1, tzinfo=UTC))


async def _report(now: datetime, months: int = 12, slug: str = "northwind") -> dict[str, Any]:
    """Each month of the report read at `now`, by its label."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_months import organisation_usage

    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
        report = await organisation_usage(session, org, months, now)
    return {month.month: month for month in report.months}


# ───────────────────────── the peak and the hours, as arithmetic ─────────────────────────


def _span(first: float, last: float) -> tuple[datetime, datetime]:
    return june(10) + timedelta(hours=first), june(10) + timedelta(hours=last)


@pytest.mark.parametrize(
    ("spans", "peak", "at", "hours"),
    [
        ([], 0, None, 0.0),
        ([(1, 2)], 1, 1, 1.0),
        ([(1, 4), (2, 5), (3, 6)], 3, 3, 9.0),
        ([(1, 2), (2, 3), (3, 4)], 1, 1, 3.0),  # one slot handed on, never two
        ([(1, 1), (5, 5)], 0, None, 0.0),  # a run that held its slot for no time
        ([(1, 3), (2, 3), (4, 6), (5, 6)], 2, 2, 6.0),  # reached twice: the first is told
        ([(5, 2)], 0, None, 0.0),  # clocks that disagree
    ],
)
def test_the_peak_is_the_most_open_intervals_and_when_first_reached(
    spans: list[tuple[float, float]], peak: int, at: float | None, hours: float
) -> None:
    from tranibor_api.services.usage_months import agents_at_work

    found = agents_at_work([_span(*span) for span in spans], june(1), june(30))
    assert (found.peak, found.hours) == (peak, hours)
    assert found.peak_at == (None if at is None else june(10) + timedelta(hours=at))


def test_a_run_across_two_months_is_in_each_for_its_part() -> None:
    from tranibor_api.services.usage_months import agents_at_work, starts_at

    night = [(june(30, 22), datetime(2026, 7, 1, 3, tzinfo=UTC))]
    before = agents_at_work(night, starts_at(JUNE), starts_at(JULY))
    after = agents_at_work(night, starts_at(JULY), starts_at(date(2026, 8, 1)))
    assert (before.hours, before.peak_at) == (2.0, june(30, 22))
    assert (after.hours, after.peak_at) == (3.0, starts_at(JULY))


async def test_only_agents_that_held_a_slot_are_counted(client: AsyncClient, project: dict[str, Any]) -> None:
    """A `job` step (ADR 0332) and a decision step are no agents; a run never admitted held nothing."""
    ten, noon = june(10, 10), june(10, 12)
    await runs(
        project["id"],
        {"admitted_at": ten, "ended_at": noon},
        {"admitted_at": june(10, 11), "ended_at": june(10, 13), "tokens": {"resumed": 1}},
        {"admitted_at": june(10, 11), "ended_at": noon, "backend": "job"},
        {"admitted_at": june(10, 11), "ended_at": noon, "backend": "decision"},
        {"admitted_at": june(10, 11), "ended_at": noon, "imported": True},
        {"admitted_at": None, "ended_at": noon, "started_at": ten},
        {"admitted_at": ten, "ended_at": None, "status": "failed"},  # over, and nobody wrote when
        {"admitted_at": june(29), "ended_at": None, "status": "running"},  # still at work
        {"admitted_at": datetime(2026, 5, 30, tzinfo=UTC), "ended_at": datetime(2026, 5, 31, tzinfo=UTC)},
    )
    org_id = await org_id_of()
    found = await _figures(org_id, JUNE)
    assert (found.peak_agents, found.peak_agents_at) == (2, june(10, 11))
    assert found.agent_hours == 2 + 2 + 48, "the running one is counted to the month's end"
    assert found.resumed_runs == 1, "whose wait for a person is in its interval: said, not hidden"
    live = await _figures(org_id, JUNE, june(29, 6))
    assert live.agent_hours == 2 + 2 + 6, "and to now while the month is open"


# ───────────────────────── people, departments, spend, work ─────────────────────────


async def test_a_person_counts_once_whatever_the_doors(client: AsyncClient, admin: str) -> None:
    org_id = await org_id_of()
    await were_active(
        org_id,
        JUNE,
        [("a@b.test", "console", None), ("a@b.test", "mcp", None), ("c@b.test", "mcp", None)],
    )
    await were_active(org_id, JULY, [("d@b.test", "cli", None)])
    found = await _figures(org_id, JUNE)
    assert found.active_people == 2
    doors = found.active_by_door.model_dump()
    assert {door: count for door, count in doors.items() if count} == {"console": 1, "mcp": 2}


@pytest.mark.parametrize(
    ("groups", "shown", "other", "withheld"),
    [
        ({"R&D": 6, "Sales": 5}, [("R&D", 6), ("Sales", 5)], 0, False),
        ({"R&D": 6, "Sales": 4, "HR": 1}, [("R&D", 6)], 5, False),
        ({"R&D": 6, "Sales": 4}, [("R&D", 6)], None, True),
        ({None: 7, "HR": 2}, [(None, 7)], None, True),
        ({" ": 3, None: 2}, [(None, 5)], 0, False),  # a blank name is no name
        ({}, [], 0, False),
    ],
)
def test_a_department_under_five_is_never_shown(
    groups: dict[str | None, int], shown: list[Any], other: int | None, withheld: bool
) -> None:
    from tranibor_api.services.usage_months import departments_of

    found = departments_of([name for name, count in groups.items() for _ in range(count)])
    assert [(one.department, one.people) for one in found.shown] == shown
    assert (found.minimum, found.other, found.other_withheld) == (5, other, withheld)


async def test_the_spend_is_what_models_cost_the_organisation(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import CostLedger, Organization
    from tranibor_api.db.session import session_scope

    org_id = await org_id_of()
    async with session_scope(orgs="*") as session:
        other = Organization(slug="other", name="Other")
        session.add(other)
        await session.flush()
        pid = project["id"]
        for line in (
            {"project_id": pid, "cost_usd": 1.5, "ts": june(1)},
            {"org_id": org_id, "cost_usd": 0.25, "kind": "distill", "ts": june(30, 23)},
            {"project_id": pid, "cost_usd": 10, "kind": "tool", "ts": june(2)},
            {"project_id": pid, "cost_usd": 20, "imported": True, "ts": june(2)},
            {"project_id": pid, "cost_usd": 40, "ts": datetime(2026, 7, 1, tzinfo=UTC)},
            {"org_id": other.id, "cost_usd": 80, "ts": june(2)},
        ):
            session.add(CostLedger(**line))
    assert (await _figures(org_id, JUNE)).spend_usd == 1.75


async def test_the_work_is_read_as_project_health_reads_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """One definition of how a work item ended and where it came from (ADR 0347): the month's counts are the
    sum of that project's weeks, over a history with every ending and origin."""
    from collections import Counter

    from tranibor_api.db.models import Event, Finding, Project, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.project_health import ORIGINS, load_facts

    flow = """\
apiVersion: tranibor/v1
kind: Workflow
metadata: {name: usage-flow, version: 1}
initial: inbox
actors:
  owner: {type: human, group: owners}
states:
  inbox: {display: Inbox, kind: wait}
  done: {display: Done, terminal: true}
  declined: {display: Declined, terminal: true, outcome: declined}
  dropped: {display: Dropped, terminal: true, outcome: cancelled}
transitions:
  - {id: t-ship, from: inbox, to: done, by: owner}
  - {id: t-decline, from: inbox, to: declined, by: owner}
  - {id: t-drop, from: inbox, to: dropped, by: owner}
"""
    wanted = [
        ("done", "person:a@b.test", 0, ""),
        ("done", "mcp:a@b.test", 0, ""),
        ("done", "finding:f", 1, ""),
        ("done", "finding:f", 2, ""),
        ("declined", "schedule:nightly", 0, ""),
        ("declined", "subscriber:a@b.test", 0, ""),
        ("dropped", "work_item:X-1", 0, ""),
        ("dropped", "eval", 0, ""),
        ("inbox", "person:a@b.test", 0, "stopped"),
    ]
    async with session_scope(orgs="*") as session:
        definition = WorkflowDef(
            project_id=project["id"], name="usage-flow", version=1, yaml=flow, json_doc={}, checksum="u"
        )
        session.add(definition)
        await session.flush()
        for number, (state, by, findings, reason) in enumerate(wanted):
            item = WorkItem(
                project_id=project["id"],
                tracker_key=f"W-{number}",
                title="T",
                state=state,
                workflow_def_id=definition.id,
                initiated_by=by,
                created_at=june(2),
                closed_at=june(3 + number),
            )
            session.add(item)
            await session.flush()
            session.add(
                Event(
                    project_id=project["id"],
                    work_item_id=item.id,
                    type="workitem.state_changed",
                    ts=june(3 + number),
                    payload={"from": "inbox", "to": state, "reason": reason},
                )
            )
            for finding in range(findings):
                session.add(
                    Finding(
                        project_id=project["id"],
                        title=f"{number}-{finding}",
                        type="bug",
                        severity="low",
                        evidence="seen",
                        status="created",
                        created_work_item_id=item.id,
                    )
                )
        for when, key in ((datetime(2026, 7, 1, tzinfo=UTC), "after"), (None, "open")):
            session.add(
                WorkItem(
                    project_id=project["id"], tracker_key=key, title="T", state="done", closed_at=when,
                    workflow_def_id=definition.id, created_at=june(2),
                )
            )  # fmt: skip

    found = (await _figures(await org_id_of(), JUNE)).work
    assert found.delivered.model_dump() == {
        "finding": 1, "digest": 1, "person": 2, "automation": 0, "derived": 0, "other": 0,
    }  # fmt: skip
    assert found.declined.automation == 2
    assert (found.cancelled.derived, found.cancelled.other, found.cancelled.person) == (1, 1, 1)

    from .kits.runner_turns import _principal

    principal = await _principal(ADMIN)
    async with session_scope(orgs="*") as session:
        held = await session.get(Project, project["id"])
        assert held is not None
        facts = await load_facts(session, held, principal, june(1))
    weekly = Counter(
        (one.ended_as, one.origin)
        for one in facts.items.values()
        if one.closed_at is not None and one.closed_at < datetime(2026, 7, 1, tzinfo=UTC)
    )
    assert weekly == Counter(
        {
            (ending, origin): getattr(getattr(found, ending), origin)
            for ending in ("delivered", "declined", "cancelled")
            for origin in ORIGINS
            if getattr(getattr(found, ending), origin)
        }
    )


# ───────────────────────── the life of a month ─────────────────────────


async def test_a_month_before_the_recording_is_unknown_never_zero(client: AsyncClient, org: str) -> None:
    await born("northwind", datetime(2025, 1, 1, tzinfo=UTC))
    now = june(12, 9)
    assert (await _pass(now))["opened"] == 1
    months = await _report(now, 4)
    assert list(months) == ["2026-03", "2026-04", "2026-05", "2026-06"], "the oldest first"
    assert [m.state for m in months.values()] == ["unknown", "unknown", "unknown", "open"]
    assert months["2026-05"].figures is None and months["2026-05"].recorded_from is None
    current = months["2026-06"]
    assert current.figures is not None and current.figures.active_people == 0, "nobody was active: a real 0"
    assert current.recorded_from == now and current.people_partial, "it says since when, and that it misses"
    assert (current.start, current.end, current.closed_at) == (JUNE, JULY, None)


async def test_an_organisation_born_later_has_no_month_before_it_and_its_first_is_whole(
    client: AsyncClient, org: str
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    await born("northwind", datetime(2025, 1, 1, tzinfo=UTC))
    await _pass(june(12))
    async with session_scope(orgs="*") as session:
        session.add(Organization(slug="newer", name="Newer", created_at=datetime(2026, 7, 9, tzinfo=UTC)))
    months = await _report(datetime(2026, 7, 20, tzinfo=UTC), 2, "newer")
    assert [m.state for m in months.values()] == ["unknown", "open"], "read before any pass gave it a row"
    assert months["2026-07"].recorded_from == datetime(2026, 7, 9, tzinfo=UTC)
    assert not months["2026-07"].people_partial, "nothing of its life is missing"
    assert not (await _report(datetime(2026, 7, 20, tzinfo=UTC), 1))["2026-07"].people_partial


async def test_a_month_is_closed_two_days_after_its_end_once_and_changes_no_more(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The figures outlive what they were computed from: the people, their rows, the runs, the project."""
    from tranibor_api.db.models import Project, User
    from tranibor_api.db.models.usage import UsageActivity, UsageMonthRow
    from tranibor_api.db.session import session_scope

    org_id = await org_id_of()
    await _recording_since_june()
    ids = await were_active(org_id, JUNE, [("a@b.test", "console", "R&D"), ("c@b.test", "mcp", None)])
    await runs(project["id"], {"admitted_at": june(10, 10), "ended_at": june(10, 12)})

    over = datetime(2026, 7, 1, tzinfo=UTC)
    assert (await _pass(over + timedelta(days=1)))["closed"] == 0
    closing = (await _report(over + timedelta(days=1)))["2026-06"]
    assert (closing.state, closing.closed_at) == ("closing", None), "over, not final, and said"
    assert closing.figures is not None and closing.figures.active_people == 2

    when = over + timedelta(days=2)
    assert await _pass(when) == {"opened": 0, "closed": 1, "purged": 0}
    assert await _pass(when + timedelta(hours=1)) == {"opened": 0, "closed": 0, "purged": 0}
    closed = (await _report(when))["2026-06"]
    assert (closed.state, closed.closed_at) == ("closed", when)
    assert closed.figures == closing.figures

    async with session_scope(orgs="*") as session:
        await session.execute(delete(Project).where(Project.id == project["id"]))
        await session.execute(delete(UsageActivity))
        await session.execute(delete(User).where(User.id.in_(ids.values())))
        row = (await session.execute(select(UsageMonthRow).where(UsageMonthRow.month == JUNE))).scalar_one()
        kept = str(row.figures)
    assert (await _report(when + timedelta(days=40)))["2026-06"].figures == closed.figures
    assert not [name for name in ("a@b.test", *ids.values()) if name in kept], "no name in what is kept"


async def test_of_two_replicas_closing_the_same_month_one_writes_it(client: AsyncClient, org: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_months import close_month, months_to_close

    await _recording_since_june()
    org_id, now = await org_id_of(), datetime(2026, 7, 5, tzinfo=UTC)
    async with session_scope(orgs="*") as session:
        assert await months_to_close(session, now) == [(org_id, JUNE)]
    async with session_scope(orgs="*") as session:
        assert await close_month(session, org_id, JUNE, now) is True
    await were_active(org_id, JUNE, [("late@b.test", "console", None)])
    async with session_scope(orgs="*") as session:
        assert await close_month(session, org_id, JUNE, now + timedelta(hours=1)) is False
    closed = (await _report(now))["2026-06"]
    assert closed.closed_at == now and closed.figures is not None and closed.figures.active_people == 0


async def test_an_instance_stopped_for_months_closes_each_on_its_return(
    client: AsyncClient, org: str
) -> None:
    await _recording_since_june()
    done = await _pass(datetime(2026, 9, 10, tzinfo=UTC))
    assert (done["opened"], done["closed"]) == (3, 3), "July to September opened; June to August closed"


async def test_a_month_that_fails_to_close_stays_open_and_the_others_close(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import usage_months

    await _recording_since_june()
    real = usage_months.close_month

    async def breaks(session: Any, org_id: str, month: date, now: datetime) -> bool:
        if month == JUNE:
            raise RuntimeError("a workflow nobody can read")
        return await real(session, org_id, month, now)

    monkeypatch.setattr(usage_months, "close_month", breaks)
    now = datetime(2026, 8, 5, tzinfo=UTC)
    assert (await _pass(now))["closed"] == 1
    months = await _report(now, 3)
    assert [m.state for m in months.values()] == ["closing", "closed", "open"]
    monkeypatch.undo()
    assert (await _pass(now))["closed"] == 1


async def test_the_named_rows_go_after_the_retention_and_only_once_closed(
    client: AsyncClient, org: str
) -> None:
    from tranibor_api.db.models.usage import UsageActivity
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_months import purge_activity

    async def kept() -> list[date]:
        async with session_scope(orgs="*") as session:
            return sorted((await session.execute(select(UsageActivity.month))).scalars())

    org_id = await org_id_of()
    await _recording_since_june()
    for month in (JUNE, JULY, date(2026, 8, 1)):
        await were_active(org_id, month, [("a@b.test", "console", None)])
    now = datetime(2026, 8, 20, tzinfo=UTC)
    async with session_scope(orgs="*") as session:
        assert await purge_activity(session, now, 1) == 0, "June is past the retention but not closed"
    assert (await _pass(now, 2))["purged"] == 0
    assert await kept() == [JUNE, JULY, date(2026, 8, 1)]
    assert (await _pass(now, 1))["purged"] == 1
    assert await kept() == [JULY, date(2026, 8, 1)], "the last finished month and the current one"
    june_ = (await _report(now))["2026-06"]
    assert june_.figures is not None and june_.figures.active_people == 1, "and June still answers"


def test_the_retention_is_a_setting_of_at_least_a_month(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import ValidationError
    from tranibor_api.config import Settings

    assert Settings().usage_activity_retention_months == 25
    monkeypatch.setenv("TRANIBOR_USAGE_ACTIVITY_RETENTION_MONTHS", "3")
    assert Settings().usage_activity_retention_months == 3
    monkeypatch.setenv("TRANIBOR_USAGE_ACTIVITY_RETENTION_MONTHS", "0")
    with pytest.raises(ValidationError):
        Settings()


# ───────────────────────── the routes ─────────────────────────


async def test_the_administrator_reads_counts_and_nobody_s_name(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.services.usage_activity import month_of

    now = utcnow()
    org_id = await org_id_of()
    people = [(f"p{n}@b.test", "console", "R&D") for n in range(5)] + [("solo@b.test", "mcp", "Legal")]
    ids = await were_active(org_id, month_of(now), people)
    answer = await client.get(ROUTE, params={"months": 2})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["org"], body["name"], len(body["months"])) == ("northwind", "Northwind", 2)
    current = body["months"][-1]
    assert (current["month"], current["state"]) == (f"{now:%Y-%m}", "open")
    figures = current["figures"]
    assert figures["active_people"] == 6
    assert figures["departments"] == {
        "minimum": 5,
        "shown": [{"department": "R&D", "people": 5}],
        "other": None,
        "other_withheld": True,
    }
    assert "Legal" not in answer.text and "@" not in answer.text
    assert not [user_id for user_id in ids.values() if user_id in answer.text]
    assert len((await client.get(ROUTE)).json()["months"]) == 12
    for months in (0, 37):
        assert (await client.get(ROUTE, params={"months": months})).status_code == 422


async def test_work_in_a_member_s_personal_space_is_counted(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    from .kits.conversations import seeded_personal_space

    await seeded_personal_space(ADMIN)
    async with session_scope(orgs="*") as session:
        space = (await session.execute(select(Project).where(Project.kind == "personal"))).scalar_one()
    now = utcnow()
    await runs(space.id, {"admitted_at": now - timedelta(seconds=30), "ended_at": None, "status": "running"})
    body = (await client.get(ROUTE, params={"months": 1})).json()
    assert body["months"][0]["figures"]["peak_agents"] == 1


async def test_only_administrators_read_it_each_their_own(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    platform = await client.get(PLATFORM, params={"months": 1})
    assert platform.status_code == 200, "one organisation: its administrator is the instance's"
    assert [one["org"] for one in platform.json()["organisations"]] == ["northwind"]
    async with session_scope(orgs="*") as session:
        session.add(Organization(slug="other", name="Other"))
    for path in (PLATFORM, f"{PLATFORM}.csv", "/api/v1/orgs/other/usage", "/api/v1/orgs/other/usage.csv"):
        assert (await client.get(path)).status_code == 403, path
    assert (await client.get(ROUTE)).status_code == 200
    await add_member(client, "owner@northwind.dev", "project_owner")
    await as_user(client, "owner@northwind.dev")
    for path in (ROUTE, f"{ROUTE}.csv", PLATFORM):
        assert (await client.get(path)).status_code == 403, path
    client.cookies.clear()
    assert (await client.get(ROUTE)).status_code == 401


async def test_the_csv_has_a_line_per_month_and_empty_cells_for_the_unknown(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.services.usage_activity import DOORS, month_of
    from tranibor_api.services.usage_months import last_months

    now = utcnow()
    await born("northwind", now - timedelta(days=400))
    await were_active(await org_id_of(), month_of(now), [("a@b.test", "console", "R&D")])
    answer = await client.get(f"{ROUTE}.csv", params={"months": 3})
    assert answer.status_code == 200 and answer.headers["content-type"] == "text/csv; charset=utf-8"
    assert f'filename="usage-northwind-{now:%Y%m%d}.csv"' in answer.headers["content-disposition"]
    assert answer.content.startswith(b"\xef\xbb\xbf")
    header, *lines = csv.reader(io.StringIO(answer.content.decode("utf-8-sig")), delimiter=";")
    assert header[:4] == ["month", "state", "people_partial", "active_people"]
    assert header[4:11] == [f"active_{door}" for door in DOORS]
    assert header[11:15] == ["peak_agents", "peak_agents_at", "agent_hours", "resumed_runs"]
    assert header[15:18] == ["delivered_finding", "delivered_digest", "delivered_person"]
    assert header[-1] == "spend_usd" and {len(line) for line in lines} == {len(header)} == {34}
    assert [line[0] for line in lines] == [f"{month:%Y-%m}" for month in last_months(now, 3)]
    assert lines[0][1:] == ["unknown", "false", *[""] * 31]
    assert lines[-1][1:5] == ["open", "true", "1", "1"]

    everyone = await client.get(f"{PLATFORM}.csv", params={"months": 1})
    header, line = csv.reader(io.StringIO(everyone.content.decode("utf-8-sig")), delimiter=";")
    assert header[:2] == ["organisation", "month"] and line[0] == "northwind"
    assert f'filename="usage-platform-{now:%Y%m%d}.csv"' in everyone.headers["content-disposition"]


# ───────────────────────── the series ─────────────────────────


async def test_the_open_month_is_on_metrics_by_organisation(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api import metrics, usage_metrics
    from tranibor_api.services.usage_activity import month_of

    now = utcnow()
    org_id = await org_id_of()
    await were_active(org_id, month_of(now), [("a@b.test", "console", None), ("a@b.test", "mcp", None)])
    begun = now - timedelta(minutes=30)
    await runs(project["id"], {"admitted_at": begun, "ended_at": None, "status": "running"})
    usage_metrics.forget()
    try:
        await metrics.refresh()
        text = metrics.expose().decode()
        assert 'tranibor_usage_active_people{org="northwind"} 1.0' in text
        assert 'tranibor_usage_active_people_by_door{door="mcp",org="northwind"} 1.0' in text
        assert 'tranibor_usage_active_people_by_door{door="cli",org="northwind"} 0.0' in text
        assert 'tranibor_usage_peak_agents{org="northwind"} 1.0' in text
        assert 'tranibor_usage_agent_hours{org="northwind"}' in text
        assert "a@b.test" not in text
        # The sums of a month are not made again at each refresh, every few seconds.
        await were_active(org_id, month_of(now), [("late@b.test", "console", None)])
        await metrics.refresh()
        assert 'tranibor_usage_active_people{org="northwind"} 1.0' in metrics.expose().decode()
        usage_metrics.forget()
        await metrics.refresh()
        assert 'tranibor_usage_active_people{org="northwind"} 2.0' in metrics.expose().decode()
    finally:
        usage_metrics.forget()
