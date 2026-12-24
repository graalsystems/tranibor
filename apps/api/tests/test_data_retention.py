# SPDX-License-Identifier: Apache-2.0
"""The data retention rules (ADR 0358): off by default, what each removes and what it never does."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from tranibor_api.admin_cli import app as admin_app
from tranibor_api.config import Settings, get_settings
from tranibor_api.db.models import (
    AuditLog,
    Event,
    NetworkDecision,
    Organization,
    ReceivedEvent,
    RetentionPass,
    Run,
    RunEvent,
    WebhookDelivery,
)
from tranibor_api.db.session import dispose_engine, session_scope
from tranibor_api.services import data_retention, run_audit
from tranibor_api.services.data_retention import KINDS, DataPruner, rules_from
from tranibor_core import utcnow
from typer.testing import CliRunner

from .conftest import SUITE_ON_POSTGRES, login
from .kits.closed_runs import a_run, token_of

OLD = timedelta(days=200)


async def count(model: Any, *where: Any) -> int:
    async with session_scope(orgs="*") as session:
        return int(
            (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()
        )


async def a_journal(run_id: str, at: datetime, types: list[str]) -> None:
    async with session_scope(orgs="*") as session:
        for seq, kind in enumerate(types, start=1):
            session.add(RunEvent(run_id=run_id, seq=seq, type=kind, payload={}, ts=at))


async def a_past_run(project: dict[str, Any], *, age: timedelta = OLD, **columns: Any) -> str:
    end = utcnow() - age
    columns = {"status": "succeeded", "started_at": end, "ended_at": end, **columns}
    run_id = await a_run(project, **columns)
    await a_journal(run_id, end, ["session/update", "session/update", "gate.outcome", "run.result"])
    return run_id


async def rows_of_every_kind(project: dict[str, Any]) -> None:
    """One old and one young row of each kind that goes by age."""
    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        for number, at in enumerate((utcnow() - OLD, utcnow())):
            session.add(Event(type="t", payload={}, ts=at, project_id=project["id"]))
            session.add(WebhookDelivery(source="github", delivery_id=f"d{number}", ts=at))
            session.add(
                ReceivedEvent(
                    org_id=org_id,
                    project_id=project["id"],
                    source="github",
                    event_type="push",
                    outcome="started",
                    received_at=at,
                )
            )
            session.add(
                NetworkDecision(
                    org_id=org_id,
                    project_id=project["id"],
                    layer="proxy",
                    host=f"h{number}.example",
                    decision="allowed",
                    first_at=at,
                    last_at=at,
                )
            )


def every_rule(days: int = 100) -> dict[str, int]:
    return {kind.key: days for kind in KINDS}


def test_every_rule_is_off_by_default_and_has_a_floor() -> None:
    settings = Settings()
    assert set(rules_from(settings).values()) == {0}
    assert not DataPruner.from_settings(settings).active
    for kind in KINDS:
        with pytest.raises(ValueError, match="at least"):
            rules_from(Settings(**{kind.setting: kind.min_days - 1}))
        assert rules_from(Settings(**{kind.setting: kind.min_days}))[kind.key] == kind.min_days


async def test_by_default_a_pass_removes_nothing(project: dict[str, Any]) -> None:
    await a_past_run(project)
    await rows_of_every_kind(project)
    before = [await count(m) for m in (RunEvent, Event, WebhookDelivery, ReceivedEvent, NetworkDecision)]
    result = await DataPruner(rules_from(Settings())).run_pass()
    assert result.rows == {} and result.backfilled == 0
    after = [await count(m) for m in (RunEvent, Event, WebhookDelivery, ReceivedEvent, NetworkDecision)]
    assert after == before


async def test_a_run_detail_goes_only_behind_its_summary(project: dict[str, Any]) -> None:
    old = await a_past_run(project)
    young = await a_past_run(project, age=timedelta(days=10))
    live = await a_past_run(project, status="running", ended_at=None)
    imported = await a_past_run(project, imported=True)

    dry = await DataPruner(every_rule()).run_pass(dry_run=True)
    assert dry.rows["run_detail"] == 3 and dry.backfilled == 1
    assert await count(RunEvent) == 16
    assert await count(AuditLog, AuditLog.action == run_audit.FINISH_ACTION) == 0

    result = await DataPruner(every_rule(), batch=2, pause_s=0).run_pass()
    assert result.rows["run_detail"] == 3 and result.backfilled == 1 and not result.failed

    async with session_scope(orgs="*") as session:
        left = (await session.execute(select(RunEvent.type).where(RunEvent.run_id == old))).scalars().all()
        entry = (
            await session.execute(select(AuditLog).where(AuditLog.action == run_audit.FINISH_ACTION))
        ).scalar_one()
    assert left == ["gate.outcome"]
    assert entry.target_id == old and entry.payload["backfilled"] is True
    for run_id in (young, live, imported):
        assert await count(RunEvent, RunEvent.run_id == run_id) == 4

    again = await DataPruner(every_rule(), pause_s=0).run_pass()
    assert again.rows["run_detail"] == 0 and again.backfilled == 0


async def test_a_run_id_longer_than_64_characters_is_the_entry_s_target(project: dict[str, Any]) -> None:
    run_id = await a_past_run(project)
    long_id = f"{run_id}-{'x' * 70}"
    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        session.add(
            Run(
                id=long_id,
                work_item_id=run.work_item_id,
                project_id=run.project_id,
                stage_role="implement",
                status="succeeded",
                ended_at=utcnow() - OLD,
            )
        )
    result = await DataPruner(every_rule(), pause_s=0).run_pass()
    assert result.backfilled == 2 and not result.failed
    assert await count(AuditLog, AuditLog.target_id == long_id) == 1


async def test_a_run_whose_summary_fails_keeps_its_detail(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = await a_past_run(project)

    async def refused(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the audit log does not take it")

    monkeypatch.setattr(run_audit, "record", refused)
    result = await DataPruner(every_rule(), pause_s=0).run_pass()
    assert result.rows["run_detail"] == 0
    assert await count(RunEvent, RunEvent.run_id == run_id) == 4
    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.finish_audited_at is None


async def test_runs_that_never_get_a_summary_do_not_keep_the_others_waiting(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stuck = [await a_past_run(project, age=OLD + timedelta(days=2)) for _ in range(3)]
    good = [await a_past_run(project) for _ in range(3)]
    summarise = run_audit.summarise

    async def refusing(session: Any, run_id: str, **kwargs: Any) -> bool:
        if run_id in stuck:
            raise RuntimeError("the audit log does not take it")
        return await summarise(session, run_id, **kwargs)

    monkeypatch.setattr(run_audit, "summarise", refusing)
    monkeypatch.setattr(data_retention, "RUNS_PER_BATCH", 2)
    result = await DataPruner({"run_detail": 100}, pause_s=0).run_pass()

    assert result.backfilled == 3 and result.rows["run_detail"] == 9
    assert result.failed == ["run_detail"]
    async with session_scope(orgs="*") as session:
        done = await session.get(RetentionPass, "run_detail")
        assert done is not None and done.failed is True and done.deleted == 9
    for run_id in stuck:
        assert await count(RunEvent, RunEvent.run_id == run_id) == 4
    for run_id in good:
        assert await count(RunEvent, RunEvent.run_id == run_id) == 1


async def test_the_other_kinds_go_by_age_in_batches(project: dict[str, Any]) -> None:
    await rows_of_every_kind(project)
    models = (Event, WebhookDelivery, ReceivedEvent, NetworkDecision)
    young = [await count(m) for m in models]
    dry = await DataPruner(every_rule()).run_pass(dry_run=True)
    assert [await count(m) for m in models] == young
    result = await DataPruner(every_rule(), batch=1, pause_s=0).run_pass()
    assert not result.failed
    for key in ("events", "webhook_deliveries", "received_events", "network_decisions"):
        assert result.rows[key] == dry.rows[key] >= 1, key
    assert await count(WebhookDelivery) == 1
    assert await count(ReceivedEvent) == 1
    assert await count(NetworkDecision) == 1
    assert await count(Event, Event.ts < utcnow() - timedelta(days=100)) == 0
    async with session_scope(orgs="*") as session:
        remembered = await session.get(RetentionPass, "webhook_deliveries")
        assert remembered is not None and remembered.deleted == 1


async def test_one_replica_takes_the_pass_of_an_interval(app: Any) -> None:
    first, second = DataPruner(every_rule()), DataPruner(every_rule())
    assert await first.take_lease(3600)
    assert not await second.take_lease(3600)
    later = DataPruner(every_rule(), clock=lambda: utcnow() + timedelta(hours=1))
    assert await later.take_lease(3600)


async def test_a_late_batch_does_not_bring_back_a_removed_journal(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    run_id = await a_past_run(project)
    await DataPruner(every_rule(), pause_s=0).run_pass()
    response = await client.post(
        f"/api/v1/internal/runs/{run_id}/events",
        json={"events": [{"seq": 1, "type": "session/update", "payload": {}}]},
        headers=token_of(run_id),
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"accepted": 0}
    assert await count(RunEvent, RunEvent.run_id == run_id) == 1


async def test_the_platform_administrator_reads_each_kind(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await a_past_run(project)
    monkeypatch.setattr(get_settings(), "data_retention_run_detail_days", 90)
    before = (await client.get("/api/v1/platform/data-retention")).json()
    detail = {item["kind"]: item for item in before["items"]}["run_detail"]
    assert [item["kind"] for item in before["items"]] == [kind.key for kind in data_retention.KINDS]
    assert detail["days"] == 90 and detail["last_pass_at"] is None
    assert detail["oldest"] is not None
    assert before["compaction"]["enabled"] is False

    await DataPruner(every_rule(90), pause_s=0).run_pass()
    after = (await client.get("/api/v1/platform/data-retention")).json()
    detail = {item["kind"]: item for item in after["items"]}["run_detail"]
    assert detail["last_deleted"] == 3 and detail["last_pass_at"] is not None
    if not SUITE_ON_POSTGRES:  # there the rows are `pg_class`'s estimate, stale until an analyze
        assert detail["rows"] == 1

    await login(client, "someone@northwind.dev")
    assert (await client.get("/api/v1/platform/data-retention")).status_code == 403


async def test_the_dry_run_of_the_command_says_what_would_go_and_deletes_nothing(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await a_past_run(project)
    monkeypatch.setattr(get_settings(), "data_retention_run_detail_days", 90)
    # The command runs its own event loop: a pooled PostgreSQL connection belongs to one.
    await dispose_engine()
    said = await asyncio.to_thread(CliRunner().invoke, admin_app, ["data", "prune", "--dry-run"])
    await dispose_engine()
    assert said.exit_code == 0, said.output
    assert "run_detail: would delete 3 rows older than 90 days" in said.output
    assert "events: kept for ever" in said.output
    assert "would first write 1 missing run summaries" in said.output
    assert await count(RunEvent) == 4
