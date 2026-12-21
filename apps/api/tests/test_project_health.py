"""A project's health, week by week (ADR 0347): computed from the platform's own records, for any workflow.

One seeded history covers what the audit of 2026-12-20 counted by hand: a work item born of a finding and
cancelled, one declined, a planned one delivered after two approvals by a person, one the platform approved by
a `when`, a digest of two findings still open, one ended in the workflow's abandon state, a request the
platform superseded, one a replay made moot, and a restricted work item a contributor may not read. The route
is read under the project's read permission, and the MCP door's `project_overview` carries the same numbers in
short.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any

from httpx import AsyncClient

from .conftest import login
from .test_mcp_door_readers import _contributor, _run_reader

WORKFLOW = """\
apiVersion: tranibor/v1
kind: Workflow
metadata: {name: health-flow, version: 1}
initial: inbox
actors:
  owner: {type: human, group: owners}
  worker: {type: agent, role: implement, model: "profile:standard"}
  platform: {type: system}
states:
  inbox: {display: Inbox, kind: wait}
  working: {display: Working}
  awaiting_approval: {display: To approve, kind: wait}
  done: {display: Done, terminal: true}
  declined: {display: Declined, terminal: true, outcome: declined}
  dropped: {display: Dropped, terminal: true, outcome: cancelled}
  needs_human: {display: Needs a human, kind: wait}
  abandoned: {display: Abandoned, terminal: true}
transitions:
  - {id: t-start, from: inbox, to: working, by: owner}
  - {id: t-decline, from: inbox, to: declined, by: owner}
  - {id: t-drop, from: inbox, to: dropped, by: platform}
  - {id: t-work, from: working, to: awaiting_approval, by: worker, outputs: [risk]}
  - {id: t-auto, from: awaiting_approval, to: done, by: platform, when: {risk: low}}
  - {id: t-approve, from: awaiting_approval, to: done, by: owner}
  - {id: t-abandon, from: needs_human, to: abandoned, by: owner}
defaults:
  needs_human: {on_abandon: abandoned}
"""
ALICE, BOB = "alice@acme.test", "bob@acme.test"
MEMBER = "member@acme.test"


def _last_monday() -> datetime:
    """The Monday of the last complete ISO week, at midnight UTC."""
    today = datetime.now(UTC).date()
    monday = today - timedelta(days=today.weekday(), weeks=1)
    return datetime.combine(monday, time.min, tzinfo=UTC)


def _week_label(day: datetime) -> str:
    year, number, _ = day.date().isocalendar()
    return f"{year}-W{number:02d}"


async def _seed(project_id: str, copy: int = 1) -> datetime:
    """The history the tests read, in the last complete week; returns its Monday. `copy` writes it again
    under other keys, in another version of the workflow."""
    from tranibor_api.db.models import (
        CostLedger,
        Event,
        Finding,
        HumanRequest,
        Run,
        RunEvent,
        WorkflowDef,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope

    monday = _last_monday()

    def at(days: float, hours: float = 0) -> datetime:
        return monday + timedelta(days=days, hours=hours)

    async with session_scope() as session:
        flow = WorkflowDef(
            project_id=project_id,
            name="health-flow",
            version=copy,
            yaml=WORKFLOW,
            json_doc={},
            checksum=f"health-flow-{copy}",
            is_active=copy == 1,
        )
        session.add(flow)
        await session.flush()

        def item(key: str, state: str, by: str, born: datetime, closed: datetime | None, **extra: Any) -> Any:
            row = WorkItem(
                project_id=project_id,
                tracker_key=f"{key}-{copy}",
                title=key,
                state=state,
                workflow_def_id=flow.id,
                initiated_by=by,
                created_at=born,
                closed_at=closed,
                **extra,
            )
            session.add(row)
            return row

        found = item("FIND-1", "dropped", "finding:f-1", at(0, 8), at(1))
        refused = item("FIND-2", "declined", "finding:f-2", at(0, 9), at(1, 2))
        planned = item("PLAN-1", "done", f"person:{ALICE}", at(0, 9), at(2, 9))
        automatic = item("AUTO-1", "done", "schedule:nightly", at(0, 10), at(1, 10))
        digest = item("DIGEST-1", "inbox", "finding:f-3", at(3), None)
        dropped = item("ABANDON-1", "abandoned", f"person:{BOB}", at(0, 11), at(4))
        secret = item("SECRET-1", "done", f"person:{ALICE}", at(0, 12), at(1), restricted_knowledge=["hr"])
        await session.flush()

        for finding, into in (("f-1", found), ("f-2", refused), ("f-3", digest), ("f-4", digest)):
            session.add(
                Finding(
                    project_id=project_id,
                    title=finding,
                    type="bug",
                    severity="low",
                    evidence="seen",
                    status="created",
                    created_work_item_id=into.id,
                )
            )

        def move(row: Any, source: str, target: str, when: datetime, reason: str = "") -> None:
            session.add(
                Event(
                    project_id=project_id,
                    work_item_id=row.id,
                    type="tranibor.workitem.state_changed",
                    payload={"from": source, "to": target, "reason": reason},
                    ts=when,
                )
            )

        def decided(
            row: Any, step: str, by: str, when: datetime, kind: str = "approval", **decision: Any
        ) -> None:
            session.add(
                HumanRequest(
                    work_item_id=row.id,
                    project_id=project_id,
                    transition_id=step,
                    kind=kind,
                    payload={},
                    requested_at=when - timedelta(hours=1),
                    decided_by=by,
                    decided_at=when,
                    decision=decision or {"approved": True},
                )
            )

        move(found, "inbox", "dropped", at(1))
        decided(refused, "t-decline", ALICE, at(1, 2))
        move(refused, "inbox", "declined", at(1, 2))
        # Two approvals by a person; the second leads where the platform's `when` would have led.
        decided(planned, "t-start", ALICE, at(0, 10))
        move(planned, "inbox", "working", at(0, 10))
        move(planned, "working", "awaiting_approval", at(1, 9))
        decided(planned, "t-approve", ALICE, at(2, 9), kind="task")
        move(planned, "awaiting_approval", "done", at(2, 9))
        # Requests closed as moot: a duplicate the platform closed, a parked step a person's replay made moot
        # (`supersede_parking_requests` names that person). Neither is a decision.
        decided(planned, "t-approve", "tranibor", at(2, 9), approved=False, superseded="a duplicate")
        decided(planned, "t-start", BOB, at(1), approved=False, superseded="the stage was replayed")
        # The platform approves by its `when`: no person decided the step.
        decided(automatic, "t-start", BOB, at(0, 11))
        move(automatic, "inbox", "working", at(0, 11))
        move(automatic, "working", "awaiting_approval", at(1))
        move(automatic, "awaiting_approval", "done", at(1, 10))
        decided(dropped, "t-abandon", BOB, at(4))
        move(dropped, "needs_human", "abandoned", at(4))
        move(secret, "awaiting_approval", "done", at(1))

        for number, attempt in enumerate((1, 2, 1)):
            session.add(
                Run(
                    id=f"FIND-1-{copy}-t-work-{number}",
                    work_item_id=found.id,
                    project_id=project_id,
                    stage_role="implement",
                    attempt=attempt,
                    started_at=at(0, 9 + number),
                )
            )
        for number in range(2):
            session.add(
                Run(
                    id=f"PLAN-1-{copy}-t-work-{number}",
                    work_item_id=planned.id,
                    project_id=project_id,
                    stage_role="implement",
                    started_at=at(1, number),
                )
            )
        session.add(
            Run(
                id=f"SECRET-1-{copy}-t-work-0",
                work_item_id=secret.id,
                project_id=project_id,
                stage_role="implement",
                attempt=3,
                started_at=at(0, 13),
            )
        )
        await session.flush()
        for seq, verdict in enumerate(
            ({"passed": False, "pending": False}, {"passed": True}, {"passed": False, "pending": True}),
            start=1,
        ):
            session.add(
                RunEvent(
                    run_id=f"FIND-1-{copy}-t-work-1",
                    seq=seq,
                    type="gate.outcome",
                    payload=verdict,
                    ts=at(0, 11),
                )
            )
        for row, usd in ((found, 5.0), (planned, 3.0), (automatic, 1.0), (secret, 100.0)):
            session.add(CostLedger(project_id=project_id, work_item_id=row.id, cost_usd=usd, ts=at(1)))
    return monday


async def _health(principal: Any, project_id: str) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.project_health import project_health

    async with session_scope() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        return await project_health(session, project, principal, org_slug="northwind", weeks=8)


async def test_the_weeks_read_origins_outcomes_people_and_the_platform_s_decisions(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    monday = await _seed(project["id"])
    health = await _health(await _contributor(), project["id"])

    assert len(health.weeks) == 8 and health.weeks[-1].complete is False
    week = next(w for w in health.weeks if w.week == _week_label(monday))
    assert week.complete is True
    assert health.withheld == 1, "the restricted work item is counted in nothing, and said"
    born = week.born.model_dump()
    assert born == {"finding": 2, "digest": 1, "person": 2, "automation": 1, "derived": 0, "other": 0}
    assert week.born_total == 6
    assert week.ended.model_dump() == {"delivered": 2, "declined": 1, "cancelled": 2}, (
        "the abandon state is cancelled, though it declares no outcome"
    )
    assert week.open_at_end == 1, "the digest is still open"
    assert week.spend_usd == 9.0 and week.spend_by_origin_usd == {
        "automation": 1.0,
        "finding": 5.0,
        "person": 3.0,
    }
    assert week.cost_per_delivered_usd == 4.5
    assert (week.runs, week.retries, week.gate_failures) == (5, 1, 1)
    assert week.runs_per_delivered == 2.5 and week.retries_per_delivered == 0.5
    decisions = week.human_decisions
    assert decisions.total == 5, "the superseded request is nobody's decision"
    assert decisions.by_kind == {"approval": 4, "task": 1}
    assert (decisions.people, decisions.top_person_share, decisions.per_delivered) == (2, 0.6, 2.5)
    assert week.platform_decisions == 1, "the move a person approved is not the platform's"
    assert (week.lead_time.median_hours, week.lead_time.p90_hours, week.lead_time.sample) == (36.0, 48.0, 2)

    current = health.weeks[-1]
    assert current.born_total == 0 and current.open_at_end == 1
    assert health.overall.week == "all" and health.overall.ended.delivered == 2

    from .kits.mcp_two_organisations import ADMIN, _principal

    everything = await _health(await _principal(ADMIN), project["id"])
    seen = next(w for w in everything.weeks if w.week == _week_label(monday))
    assert everything.withheld == 0
    assert (seen.ended.delivered, seen.platform_decisions, seen.spend_usd, seen.retries) == (3, 2, 109.0, 2)


async def test_the_last_complete_week_drifts_against_the_four_before_it() -> None:
    from datetime import date

    from tranibor_api.schemas import HealthEnded, ProjectHealthWeek
    from tranibor_api.services.project_health import drift

    def week(number: int, cancelled: int, spend: float, *, complete: bool = True) -> ProjectHealthWeek:
        return ProjectHealthWeek(
            week=f"2026-W{number}",
            start=date(2026, 1, 1),
            end=date(2026, 1, 8),
            complete=complete,
            ended=HealthEnded(delivered=4 - cancelled, cancelled=cancelled),
            spend_usd=spend,
        )

    weeks = [week(n, 1, 30.0) for n in range(40, 44)] + [week(44, 3, 10.0), week(45, 4, 0.0, complete=False)]
    found = {d.metric: d for d in drift(weeks)}
    share = found["not_delivered_share"]
    assert (share.week, share.current, share.baseline, share.drifting) == ("2026-W44", 0.75, 0.25, True)
    cost = found["cost_per_delivered_usd"]
    assert (cost.current, cost.baseline, cost.drifting) == (10.0, 10.0, False)
    assert "human_decisions_per_delivered" in found and not found["human_decisions_per_delivered"].drifting
    assert drift(weeks[:1]) == [], "one complete week has nothing to be set against"


async def _only_a_role_on(project_id: str, email: str, role: str) -> None:
    """The development sign-in adds a developer role: keep this person's one project role, nothing else."""
    from sqlalchemy import delete, select
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        await session.execute(delete(Membership).where(Membership.user_id == user.id))
        session.add(Membership(user_id=user.id, org_id=org.id, project_id=project_id, role=role))


async def test_the_route_is_read_under_the_project_s_permission_and_hides_what_may_not_be_read(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    monday = await _seed(project["id"])
    other = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "atlas", "name": "Atlas", "config": {"slug": "atlas", "org": "northwind"}},
    )
    assert other.status_code == 201, other.text

    answer = await client.get(f"/api/v1/projects/{project['id']}/metrics/health")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["project"] == "northwind/billing-api" and len(body["weeks"]) == 8 and body["withheld"] == 0
    assert (await client.get(f"/api/v1/projects/{project['id']}/metrics/health?weeks=3")).json()["weeks"][0][
        "week"
    ] == _week_label(monday - timedelta(weeks=1))
    for weeks in (0, 27):
        refused = await client.get(f"/api/v1/projects/{project['id']}/metrics/health?weeks={weeks}")
        assert refused.status_code == 422, weeks

    client.cookies.clear()
    await login(client, MEMBER)
    await _only_a_role_on(project["id"], MEMBER, "contributor")
    mine = await client.get(f"/api/v1/projects/{project['id']}/metrics/health")
    assert mine.status_code == 200, mine.text
    assert mine.json()["withheld"] == 1
    week = next(w for w in mine.json()["weeks"] if w["week"] == _week_label(monday))
    assert week["ended"]["delivered"] == 2 and week["spend_usd"] == 9.0
    hidden = await client.get(f"/api/v1/projects/{other.json()['id']}/metrics/health")
    assert hidden.status_code == 404, "a project the person holds no role on does not exist for them"


async def test_project_overview_carries_the_health_in_short(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    monday = await _seed(project["id"])
    text, served = await _overview()
    weeks = served["health"]["weeks"]
    assert len(weeks) == 4 and weeks[-1]["complete"] is False
    week = next(w for w in weeks if w["week"] == _week_label(monday))
    assert week == {
        "week": _week_label(monday),
        "complete": True,
        "born": 6,
        "born_from_findings": 3,
        "delivered": 2,
        "declined": 1,
        "cancelled": 2,
        "spend_usd": 9.0,
        "cost_per_delivered_usd": 4.5,
        "human_decisions": 5,
        "human_decisions_per_delivered": 2.5,
        "decided_by_people": 2,
        "top_person_share": 0.6,
        "platform_decisions": 1,
        "lead_time_median_hours": 36.0,
    }
    assert served["health"]["withheld"] == 1
    assert served["health"]["console_url"].endswith("/p/billing-api")
    assert "6 work item(s) born, 3 from findings; 2 delivered, 3 declined or cancelled" in text
    assert "5 human decision(s), 1 taken by the platform by a `when`" in text


async def _overview() -> tuple[str, Any]:
    """`project_overview` as the contributor reads it through the door: its text and its structured answer."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.mcp.caller import Caller
    from tranibor_api.mcp.tools import Context, core_tools

    caller = Caller(await _contributor(), None, frozenset({"mcp:read"}))
    async with session_scope() as session:
        ctx = Context(
            session=session, caller=caller, project=None, org="northwind", console="https://console.test"
        )
        execute = next(t.execute for t in core_tools(ctx) if t.name == "project_overview")
        text, structured = await execute(ctx, {"project": "billing-api"})
        return str(text), structured


async def test_project_overview_s_health_reads_in_statements_that_do_not_grow(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    person = await _contributor()
    await _seed(project["id"])
    few, _ = await _run_reader(person, "project_overview", "northwind", project="billing-api")
    await _seed(project["id"], copy=2)
    many, served = await _run_reader(person, "project_overview", "northwind", project="billing-api")
    assert sum(w["born"] for w in served["health"]["weeks"]) == 12
    assert many == few, "project_overview's health: statements grew with the rows"
