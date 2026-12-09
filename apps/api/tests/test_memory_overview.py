"""The project memories on `/memories`, and whether they work (#2776).

On dev, the organisation had no global memory, so `/memories` said "no memory" while 97 memories sat
in three projects; and the embedding provider ran out of credit, so every search hung for 30 s, every
context pack came back empty, and nothing in the product said so.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient

FED = {"subject": "s", "content": "c"}


async def _runs(project_id: str, *, fed: int, unfed: int) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = WorkItem(project_id=project_id, tracker_key="northwind/x#1", title="work item", state="open")
        session.add(item)
        await session.flush()
        for index in range(fed + unfed):
            session.add(
                Run(
                    work_item_id=item.id,
                    project_id=project_id,
                    stage_role="implement",
                    attempt=1,
                    status="succeeded",
                    context_pack={"memories": [FED] if index < fed else []},
                )
            )


async def _memory(project_id: str, *, enabled: bool) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy, policy_model

    async with session_scope() as session:
        row = await active_policy(session, project_id)
        assert row is not None
        model = policy_model(row)
        model.memory.enabled = enabled
        row.json_doc = model.model_dump(mode="json", exclude_none=True)


async def _overview(client: AsyncClient) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/orgs/northwind/memory/projects")
    assert response.status_code == 200, response.text
    return list(response.json()["projects"])


async def test_each_readable_project_is_listed_with_its_queue_and_its_fed_runs(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _memory(project["id"], enabled=True)
    await _runs(project["id"], fed=2, unfed=3)

    [row] = await _overview(client)

    assert row["project"] == "billing-api"
    assert row["enabled"] is True
    assert row["health"] == "ok"
    assert row["pending"] == 0
    assert (row["runs"], row["runs_fed"]) == (5, 2)
    assert row["last_fed_at"] is not None


async def test_a_backend_that_fails_is_said_to_fail(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.memory import FakeMemory

    async def refused(self: FakeMemory, project: str, query: str, k: int) -> list[Any]:
        raise RuntimeError("POST /api/v1/memories/search → 504 : embedding provider: no credits")

    await _memory(project["id"], enabled=True)
    monkeypatch.setattr(FakeMemory, "search", refused)

    [row] = await _overview(client)

    assert row["health"] == "failing"
    assert "no credits" in row["health_detail"]


async def test_a_backend_that_hangs_is_said_to_fail_within_the_probe_s_bound(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.memory import FakeMemory
    from tranibor_api.services import memory_overview

    async def hangs(self: FakeMemory, project: str, query: str, k: int) -> list[Any]:
        await asyncio.sleep(5)
        return []

    await _memory(project["id"], enabled=True)
    monkeypatch.setattr(FakeMemory, "search", hangs)
    monkeypatch.setattr(memory_overview, "PROBE_TIMEOUT_S", 0.05)

    [row] = await _overview(client)

    assert row["health"] == "failing"
    assert "did not answer a search" in row["health_detail"]


async def test_memory_off_asks_nothing(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.memory import FakeMemory

    async def must_not_be_called(self: FakeMemory, project: str, query: str, k: int) -> list[Any]:
        raise AssertionError("a project with memory off was probed")

    await _memory(project["id"], enabled=False)
    monkeypatch.setattr(FakeMemory, "search", must_not_be_called)

    [row] = await _overview(client)

    assert (row["enabled"], row["health"], row["pending"]) == (False, "off", None)


async def test_only_the_projects_the_caller_may_read_are_listed(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal, Role
    from tranibor_api.services.memory_overview import readable_projects
    from tranibor_api.services.organisations import organisation_by_slug

    other = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "payroll", "name": "payroll", "config": {"slug": "payroll", "org": "northwind"}},
    )
    assert other.status_code == 201, other.text
    member = Principal(user_id="u", email="m@northwind.dev", project_roles={"northwind/payroll": Role.VIEWER})
    stranger = Principal(user_id="s", email="s@elsewhere.dev")
    async with session_scope() as session:
        organisation: Organization = await organisation_by_slug(session, "northwind")
        assert [p.slug for p in await readable_projects(session, member, organisation)] == ["payroll"]
        assert await readable_projects(session, stranger, organisation) == []


async def test_a_project_s_memory_page_reads_the_same_summary(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _memory(project["id"], enabled=True)
    await _runs(project["id"], fed=0, unfed=2)

    response = await client.get(f"/api/v1/projects/{project['id']}/memory/health")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["project"], body["health"], body["runs"], body["runs_fed"]) == ("billing-api", "ok", 2, 0)
    assert body["last_fed_at"] is None


async def _ingestion(project_id: str, *, error: str | None = None, facts: int | None = None) -> None:
    from tranibor_api.db.models import MemoryIngestionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        failure = RuntimeError(error) if error else None
        await MemoryIngestionRecord.record(session, project_id, facts=facts, error=failure)


async def test_a_failing_memory_loop_is_listed_for_the_inbox_until_a_cycle_succeeds(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    async def failures() -> list[dict[str, Any]]:
        response = await client.get("/api/v1/orgs/northwind/memory/failures")
        assert response.status_code == 200, response.text
        return list(response.json()["projects"])

    assert await failures() == []
    await _ingestion(project["id"], error="504 : embedding provider: no credits")

    [row] = await failures()
    assert (row["project"], row["ingestion_failing"]) == ("billing-api", True)
    assert "no credits" in row["ingestion_error"]
    [summary] = await _overview(client)
    assert summary["ingestion_failing"] is True

    await _ingestion(project["id"], facts=3)
    assert await failures() == []
    [summary] = await _overview(client)
    assert (summary["ingestion_failing"], summary["last_ingested_at"] is not None) == (False, True)


async def test_a_failing_memory_loop_is_not_shown_to_who_may_not_read_its_project(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.memory_overview import failing_ingestions
    from tranibor_api.services.organisations import organisation_by_slug

    await _ingestion(project["id"], error="refused")
    stranger = Principal(user_id="s", email="s@elsewhere.dev")
    async with session_scope() as session:
        organisation: Organization = await organisation_by_slug(session, "northwind")
        assert await failing_ingestions(session, stranger, organisation) == []


async def test_a_failure_is_not_listed_once_the_memory_is_switched_off(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _ingestion(project["id"], error="504 : embedding provider: no credits")
    await _memory(project["id"], enabled=False)
    response = await client.get("/api/v1/orgs/northwind/memory/failures")
    assert response.status_code == 200, response.text
    assert response.json()["projects"] == []
