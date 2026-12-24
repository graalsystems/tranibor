# SPDX-License-Identifier: Apache-2.0
"""What an ended run did is in the audit log, once, with no content (ADR 0358)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_api.db.models import (
    Action,
    Agent,
    AuditLog,
    CostLedger,
    Membership,
    Organization,
    Run,
    User,
    WorkItem,
)
from tranibor_api.db.session import session_scope
from tranibor_api.services import run_audit
from tranibor_api.services.spaces import space_of
from tranibor_core import utcnow

from .kits.closed_runs import a_run

PROMPT = "the words a person typed"


async def entries(run_id: str | None = None) -> list[AuditLog]:
    async with session_scope(orgs="*") as session:
        query = select(AuditLog).where(AuditLog.action == run_audit.FINISH_ACTION)
        if run_id:
            query = query.where(AuditLog.target_id == run_id)
        return list((await session.execute(query)).scalars())


async def ended(project: dict[str, Any], *, ago: timedelta = timedelta(minutes=5), **columns: Any) -> str:
    end = utcnow() - ago
    columns = {
        "status": "succeeded",
        "started_at": end - timedelta(seconds=90),
        "ended_at": end,
        "spend_collected": True,
        **columns,
    }
    return await a_run(project, **columns)


async def an_agent(slug: str) -> str:
    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        agent = Agent(org_id=org_id, slug=slug, display_name=slug)
        session.add(agent)
        await session.flush()
        return agent.id


async def a_write(project: dict[str, Any], run_id: str, kind: str, status: str = "succeeded") -> None:
    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        session.add(
            Action(
                org_id=org_id,
                project_id=project["id"],
                run_id=run_id,
                origin="agent",
                kind=kind,
                title=PROMPT,
                params={"body": PROMPT},
                status=status,
            )
        )


async def test_an_ended_run_is_written_once_by_its_agent_with_no_content(
    project: dict[str, Any],
) -> None:
    agent_id = await an_agent("fixer")
    run_id = await ended(
        project,
        agent_slug="fixer",
        agent_version=3,
        model="small",
        on_behalf_of="initiator:user-1",
        cost_usd=0.25,
        tokens={"tokens_in": 10, "tokens_out": 4},
        result={"status": "done", "summary": PROMPT},
    )
    await a_write(project, run_id, "jira.create_issue")
    await a_write(project, run_id, "jira.create_issue")
    await a_write(project, run_id, "github.comment")
    await a_write(project, run_id, "github.merge", status="pending_approval")
    async with session_scope(orgs="*") as session:
        session.add(
            CostLedger(project_id=project["id"], run_id=run_id, kind="tool", model="x__y", ts=utcnow())
        )

    first, second = await asyncio.gather(run_audit.record_finished(), run_audit.record_finished())
    assert first + second == 1
    assert await run_audit.record_finished() == 0

    (entry,) = await entries(run_id)
    assert (entry.actor_kind, entry.actor_id, entry.target_type) == ("agent", agent_id, "run")
    payload = entry.payload
    assert payload["agent"] == "fixer" and payload["agent_version"] == 3
    assert payload["status"] == "succeeded" and payload["duration_s"] == 90
    assert payload["acted_for"] == "user-1" and payload["model"] == "small"
    assert (payload["cost_usd"], payload["tokens_in"], payload["tokens_out"]) == (0.25, 10, 4)
    assert payload["tool_calls"] == 1
    assert payload["writes"] == [
        {"operation": "jira.create_issue", "count": 2},
        {"operation": "github.comment", "count": 1},
    ]
    assert payload["work_item_key"].startswith("northwind/billing-api#")
    assert "backfilled" not in payload
    assert PROMPT not in str(payload)


async def test_who_is_the_actor_without_a_registered_agent(project: dict[str, Any]) -> None:
    unregistered = await ended(project, agent_slug="gone", status="failed")
    job = await ended(project, status="cancelled", backend="job")
    await run_audit.record_finished()
    (entry,) = await entries(unregistered)
    assert (entry.actor_kind, entry.actor_id) == ("agent", "gone")
    (entry,) = await entries(job)
    assert (entry.actor_kind, entry.actor_id) == ("system", None)


async def test_the_write_operations_are_bounded(project: dict[str, Any]) -> None:
    run_id = await ended(project)
    for number in range(run_audit.MAX_WRITE_NAMES + 3):
        await a_write(project, run_id, f"jira.operation_{number:02d}")
    await run_audit.record_finished()
    (entry,) = await entries(run_id)
    assert len(entry.payload["writes"]) == run_audit.MAX_WRITE_NAMES
    assert entry.payload["writes_left_out"] == 3


async def test_an_open_unsettled_unpriced_or_imported_run_waits(project: dict[str, Any]) -> None:
    await a_run(project, status="running")
    await ended(project, ago=timedelta(seconds=1))  # not settled
    await ended(project, spend_collected=False)  # its cost is not read yet
    await ended(project, imported=True)
    assert await run_audit.record_finished() == 0
    later = utcnow() + run_audit.SPEND_WAIT
    assert await run_audit.record_finished(now=later) == 2  # the two that settled by then


async def test_a_run_longer_than_the_recent_window_is_left_to_the_retention(
    project: dict[str, Any],
) -> None:
    run_id = await ended(project, ago=run_audit.RECENT + timedelta(days=1))
    assert await run_audit.record_finished() == 0
    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.finish_audited_at is None


async def test_runs_that_fail_do_not_keep_the_recent_ones_waiting(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stuck = [await ended(project, ago=timedelta(hours=2)) for _ in range(3)]
    good = [await ended(project), await ended(project)]
    summarise = run_audit.summarise

    async def refusing(session: Any, run_id: str, **kwargs: Any) -> bool:
        if run_id in stuck:
            raise RuntimeError("the audit log does not take it")
        return await summarise(session, run_id, **kwargs)

    monkeypatch.setattr(run_audit, "summarise", refusing)
    assert await run_audit.record_finished(limit=2) == 2
    assert {e.target_id for e in await entries()} == set(good)


async def test_an_erasure_writes_the_runs_the_pass_had_not_written(project: dict[str, Any]) -> None:
    fresh = await ended(project, ago=timedelta(seconds=5), spend_collected=False)
    old = await ended(project, ago=run_audit.RECENT + timedelta(days=1))
    open_run = await a_run(project)
    async with session_scope(orgs="*") as session:
        assert await run_audit.summarise_before_erasure(session, project["id"]) == 1
    assert [e.target_id for e in await entries()] == [fresh]
    assert old != fresh and open_run != fresh


async def test_a_run_of_a_personal_space_names_nobody_and_nothing_of_theirs(
    project: dict[str, Any],
) -> None:
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        person = User(email="ada.private@acme.test", display_name="Ada Private")
        session.add(person)
        await session.flush()
        session.add(Membership(user_id=person.id, org_id=organisation.id, role="contributor"))
        await session.flush()
        space = await space_of(session, organisation, person)
        item = WorkItem(
            project_id=space.id,
            tracker_key="private-ticket-41",
            title="my medical leave",
            state="doing",
        )
        session.add(item)
        session.add(
            Agent(
                org_id=organisation.id,
                slug="ada-helper",
                display_name="Ada helper",
                scope="personal",
                owner_id=person.id,
            )
        )
        await session.flush()
        end = utcnow() - timedelta(minutes=5)
        run = Run(
            id=f"{item.id}-answer-1",
            project_id=space.id,
            work_item_id=item.id,
            agent_slug="ada-helper",
            stage_role="implement",
            status="succeeded",
            on_behalf_of=f"initiator:{person.email}",
            model="small",
            cost_usd=0.5,
            started_at=end - timedelta(seconds=30),
            ended_at=end,
            spend_collected=True,
        )
        session.add(run)
        private = (
            person.id,
            person.id[:12],
            person.email,
            "Ada Private",
            space.id,
            space.slug,
            item.id,
            item.tracker_key,
            item.title,
            "ada-helper",
        )
        run_id = run.id

    assert await run_audit.record_finished() == 1

    (entry,) = await entries()
    row = str({column.name: getattr(entry, column.name) for column in AuditLog.__table__.columns})
    assert [value for value in private if value in row] == []
    assert entry.target_id == entry.payload["run_id"] == run_audit.run_reference(run_id)
    assert entry.actor_kind == "agent" and entry.payload["personal"] is True
    assert (entry.payload["model"], entry.payload["cost_usd"], entry.payload["duration_s"]) == (
        "small",
        0.5,
        30,
    )
