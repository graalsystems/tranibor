"""`GET /platform/capacity` (ADR 0340): the runs' occupation for every administrator, the executor's settings
for the platform's only.

Asked on 2026-12-20: "can we go past 20 runs?" took `kubectl`, the chart and the metrics database. The
console now says how many runs hold a slot and wait for one, per project, and what the executor runs with.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

ROUTE = "/api/v1/platform/capacity"


async def _runs(project_id: str, *specs: tuple[str, str | None, int, bool]) -> None:
    """`(status, backend, minutes ago it was queued, ended)` per run, on one work item of `project_id`."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    now = utcnow()
    async with session_scope(orgs="*") as session:
        item = WorkItem(project_id=project_id, tracker_key=f"k/{project_id}#1", title="T", state="ready")
        session.add(item)
        await session.flush()
        for index, (status, backend, minutes, ended) in enumerate(specs):
            session.add(
                Run(
                    id=f"{project_id}-run-{index}",
                    work_item_id=item.id,
                    project_id=project_id,
                    stage_role="implement",
                    status=status,
                    backend=backend,
                    started_at=now - timedelta(minutes=minutes),
                    ended_at=now if ended else None,
                )
            )


async def _another_organisation_with_a_waiting_run() -> None:
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        other = Organization(slug="other", name="Other")
        session.add(other)
        await session.flush()
        theirs = Project(org_id=other.id, slug="secret", name="Secret", config={})
        session.add(theirs)
        await session.flush()
        project_id = theirs.id
    await _runs(project_id, ("queued", "claude-code", 40, False))


async def _report() -> None:
    from tranibor_core.runner_capacity import RunnerCapacity, WarmPool, shape_of_pod_spec
    from tranibor_orchestrator.capacity_report import write_report

    shape = shape_of_pod_spec(
        {
            "runtimeClassName": "gvisor",
            "containers": [{"name": "agent", "resources": {"requests": {"cpu": "1", "memory": "1Gi"}}}],
        }
    )
    await write_report(
        RunnerCapacity(
            executor="agent_sandbox",
            namespace="tranibor",
            max_active=20,
            max_active_jobs=4,
            max_active_per_project=8,
            shape=shape,
            warm_pool=WarmPool(name="tranibor-runner", desired=2, ready=1),
        )
    )


async def test_the_platform_administrator_reads_every_project_and_the_executor_s_settings(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _runs(
        project["id"],
        ("running", "claude-code", 30, False),
        ("running", "claude-code", 20, False),
        ("running", "job", 10, False),
        ("queued", "claude-code", 12, False),
        ("queued", "claude-code", 3, False),
        ("succeeded", "claude-code", 90, True),  # over: holds nothing
        ("running", "claude-code", 90, True),  # ended while its status was not rewritten: holds nothing
    )
    await _report()
    body = (await client.get(ROUTE)).json()
    assert body["scope"] == "platform"
    assert (body["agents_running"], body["jobs_running"], body["queued"]) == (2, 1, 2)
    (line,) = body["projects"]
    assert (line["org"], line["project"]) == ("northwind", "billing-api")
    assert (line["agents_running"], line["jobs_running"], line["queued"]) == (2, 1, 2)
    assert line["oldest_queued_at"] == body["oldest_queued_at"]
    (report,) = body["executors"]
    assert (report["executor"], report["max_active"], report["max_active_jobs"]) == ("agent_sandbox", 20, 4)
    assert report["max_active_per_project"] == 8
    assert report["shape"]["runtime_class"] == "gvisor"
    assert report["shape"]["requests"] == {"cpu": "1", "memory": "1Gi"}
    assert report["warm_pool"] == {"name": "tranibor-runner", "desired": 2, "ready": 1}
    assert report["reported_at"] and report["reported_by"]
    assert body["report_every_s"] == 300


async def test_an_organisation_s_administrator_reads_their_projects_and_nothing_of_the_instance(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """With a second organisation, the administrator of the first is no longer the platform's: they read their
    own projects' occupation and wait, not the other organisation's, and not the executor's settings."""
    await _runs(project["id"], ("running", "claude-code", 5, False), ("queued", "claude-code", 2, False))
    await _report()
    await _another_organisation_with_a_waiting_run()
    body = (await client.get(ROUTE)).json()
    assert body["scope"] == "organisations"
    assert [(p["org"], p["project"]) for p in body["projects"]] == [("northwind", "billing-api")]
    assert (body["agents_running"], body["queued"]) == (1, 1)
    assert body["executors"] == []


async def test_the_runs_held_back_by_their_organisation_s_limit_are_counted_among_the_waiting(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """ADR 0379: a run waiting for a place under its organisation's limit is queued, and counted apart too."""
    from tranibor_api.capacity_metrics import capacity_series
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _runs(
        project["id"],
        ("running", "claude-code", 30, False),
        ("queued", "claude-code", 12, False),
        ("queued", "claude-code", 3, False),
    )
    async with session_scope(orgs="*") as session:
        held_back = await session.get(Run, f"{project['id']}-run-1")
        assert held_back is not None
        held_back.place_asked_at = held_back.started_at
    body = (await client.get(ROUTE)).json()
    assert (body["agents_running"], body["queued"], body["queued_by_organisation_limit"]) == (1, 2, 1)
    (line,) = body["projects"]
    assert (line["queued"], line["queued_by_organisation_limit"]) == (2, 1)
    async with session_scope(orgs="*") as session:
        series = await capacity_series(session, utcnow(), set())
    assert series.waiting == {"billing-api": 2.0}
    assert series.oldest_wait["billing-api"] >= 12 * 60, "and the wait for its place is in the longest wait"


async def test_the_longest_wait_comes_first(client: AsyncClient, project: dict[str, Any]) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        northwind = select(Organization.id).where(Organization.slug == "northwind")
        org_id = (await session.execute(northwind)).scalar_one()
        second = Project(org_id=org_id, slug="iris", name="Iris", config={})
        session.add(second)
        await session.flush()
        second_id = second.id
    await _runs(project["id"], ("queued", "claude-code", 2, False), ("running", "claude-code", 5, False))
    await _runs(second_id, ("queued", "claude-code", 25, False))
    body = (await client.get(ROUTE)).json()
    assert [p["project"] for p in body["projects"]] == ["iris", "billing-api"]
    assert body["oldest_queued_at"] == body["projects"][0]["oldest_queued_at"]


async def test_no_report_yet_is_an_empty_list(client: AsyncClient, admin: str) -> None:
    body = (await client.get(ROUTE)).json()
    assert body["scope"] == "platform"
    assert body["executors"] == [] and body["projects"] == []


def test_the_job_backend_is_the_orchestrator_s() -> None:
    """A `job` step holds a job's slot (ADR 0332): the API counts it apart by the orchestrator's own name."""
    from tranibor_api.services.capacity import JOB_BACKEND
    from tranibor_orchestrator.activities.placement import JOB_BACKEND as ORCHESTRATOR_JOB_BACKEND

    assert JOB_BACKEND == ORCHESTRATOR_JOB_BACKEND


async def test_the_dashboard_link_and_the_namespace_s_room_are_the_platform_administrator_s(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_core.runner_capacity import NamespaceQuota, RunnerCapacity, RunnerUsage
    from tranibor_orchestrator.capacity_report import write_report

    QUOTA = NamespaceQuota(name="tenant", hard={"requests.cpu": "32"}, used={"requests.cpu": "4700m"})  # noqa: N806
    monkeypatch.setenv("TRANIBOR_CAPACITY_DASHBOARD_URL", "https://grafana.example/d/tranibor-capacity")
    await write_report(
        RunnerCapacity(
            executor="agent_sandbox",
            quotas=[QUOTA],
            usage=RunnerUsage(pods=3, cpu="1500m", memory="2Gi"),
        )
    )
    body = (await client.get(ROUTE)).json()
    assert body["dashboard_url"] == "https://grafana.example/d/tranibor-capacity"
    (report,) = body["executors"]
    assert report["quotas"] == [QUOTA.model_dump()]
    assert report["usage"] == {"pods": 3, "cpu": "1500m", "memory": "2Gi"}

    await _another_organisation_with_a_waiting_run()
    body = (await client.get(ROUTE)).json()
    assert body["scope"] == "organisations" and body["dashboard_url"] is None


async def test_metrics_carry_the_capacity_series(client: AsyncClient, project: dict[str, Any]) -> None:
    """Round 3: the card's figures as series, for the chart's `Tranibor — Capacity` dashboard and alerts."""
    from tranibor_api.metrics import expose, refresh
    from tranibor_core.runner_capacity import NamespaceQuota, RunnerCapacity, RunnerUsage
    from tranibor_orchestrator.capacity_report import write_report

    await _runs(
        project["id"],
        ("running", "claude-code", 30, False),
        ("running", "job", 10, False),
        ("queued", "claude-code", 20, False),
    )
    memory = NamespaceQuota(name="tenant", hard={"requests.memory": "40Gi"}, used={"requests.memory": "8"})
    await write_report(
        RunnerCapacity(
            executor="agent_sandbox",
            max_active=20,
            max_active_per_project=8,
            quotas=[memory],
            usage=RunnerUsage(pods=2, cpu="1500m", memory="2Gi"),
        )
    )
    await refresh()
    text = expose().decode()
    assert 'tranibor_runs_holding_slot{project="billing-api",slot="agent"} 1.0' in text
    assert 'tranibor_runs_holding_slot{project="billing-api",slot="job"} 1.0' in text
    assert 'tranibor_runs_waiting_for_slot{project="billing-api"} 1.0' in text
    oldest = next(line for line in text.splitlines() if line.startswith("tranibor_run_oldest_wait_seconds{"))
    assert 1150 < float(oldest.rsplit(" ", 1)[1]) < 1300
    assert 'tranibor_runner_slots{executor="agent_sandbox",slot="agent"} 20.0' in text
    assert 'tranibor_runner_slots{executor="agent_sandbox",slot="per_project"} 8.0' in text
    assert 'slot="job"} ' not in text.split("tranibor_runner_slots", 1)[1].split("# HELP", 1)[0]
    quota = {
        line.split("{", 1)[1].split("}", 1)[0]: float(line.rsplit(" ", 1)[1])
        for line in text.splitlines()
        if line.startswith("tranibor_runner_namespace_quota{")
    }
    hard, used = (
        f'executor="agent_sandbox",kind="{k}",quota="tenant",resource="requests.memory"'
        for k in ("hard", "used")
    )
    assert quota == {hard: 40 * 2**30, used: 8.0}
    assert 'tranibor_runner_usage{executor="agent_sandbox",what="cpu_cores"} 1.5' in text
    assert 'tranibor_runner_usage{executor="agent_sandbox",what="pods"} 2.0' in text
    assert "tranibor_runner_report_timestamp_seconds{" in text
    assert "tranibor_run_admission_wait_seconds_bucket{" in text
