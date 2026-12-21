"""The project memories on `/memories`, and whether they work (#2776).

On dev, the organisation had no global memory, so `/memories` said "no memory" while 97 memories sat
in three projects; and the embedding provider ran out of credit, so every search hung for 30 s, every
context pack came back empty, and nothing in the product said so.
"""

from __future__ import annotations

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


async def test_memory_off_asks_nothing(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.memory import FakeMemory

    async def must_not_be_called(self: FakeMemory, project: str, query: str, k: int) -> list[Any]:
        raise AssertionError("a search was made")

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


async def test_a_page_load_makes_no_search_the_health_is_read_from_the_last_cycle(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A search embeds its query, a billed call: one per project on every `/memories` load was unbounded."""
    from tranibor_adapters.fakes.memory import FakeMemory

    async def must_not_be_called(self: FakeMemory, project: str, query: str, k: int) -> list[Any]:
        raise AssertionError("a search was made on a page load")

    await _memory(project["id"], enabled=True)
    monkeypatch.setattr(FakeMemory, "search", must_not_be_called)
    [row] = await _overview(client)
    assert row["health"] == "ok"

    await _ingestion(project["id"], error="504 : embedding provider: no credits")
    [row] = await _overview(client)
    assert row["health"] == "failing"
    health = await client.get(f"/api/v1/projects/{project['id']}/memory/health")
    assert health.json()["health"] == "failing"


async def _as(principal: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_overview import failing_ingestions, readable_projects, summaries
    from tranibor_api.services.organisations import organisation_by_slug

    async with session_scope() as session:
        organisation = await organisation_by_slug(session, "northwind")
        projects = await readable_projects(session, principal, organisation)
        rows = await summaries(session, principal, organisation, projects, 4)
        return [rows, await failing_ingestions(session, principal, organisation)]


async def test_the_raw_provider_error_and_the_inbox_entry_go_only_to_who_can_manage_the_memory(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.rbac import Principal, Role

    await _memory(project["id"], enabled=True)
    await _ingestion(project["id"], error="504 : embedding provider acct-42: no credits")
    key = "northwind/billing-api"
    viewer = Principal(user_id="v", email="v@northwind.dev", project_roles={key: Role.VIEWER})
    owner = Principal(user_id="o", email="o@northwind.dev", project_roles={key: Role.PROJECT_OWNER})

    [rows, failing] = await _as(viewer)
    [row] = rows
    assert (row.health, row.ingestion_failing, row.can_manage) == ("failing", True, False)
    assert (row.ingestion_error, row.health_detail) == ("", "")
    assert failing == [], "a reader cannot act on it: not in their inbox"

    [rows, failing] = await _as(owner)
    assert rows[0].can_manage is True
    assert "acct-42" in rows[0].ingestion_error and "acct-42" in rows[0].health_detail
    assert [f.project for f in failing] == ["billing-api"]


async def _read(project_id: str, *, error: str | None = None) -> None:
    from tranibor_api.db.models import MemoryIngestionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        await MemoryIngestionRecord.record_read(session, project_id, error=error)


async def test_a_memory_the_runs_cannot_read_is_failing_until_a_read_answers(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """#3544: on an operator's production instance every read timed out for a month and the health said
    "ok", derived from the ingestion loop alone. A failed read is a failing memory, in the project's health,
    on `/memories` and in the inbox, with why; the loop's own fields stay the loop's."""

    async def failures() -> list[dict[str, Any]]:
        response = await client.get("/api/v1/orgs/northwind/memory/failures")
        assert response.status_code == 200, response.text
        return list(response.json()["projects"])

    await _ingestion(project["id"], facts=3)
    await _read(project["id"])
    [summary] = await _overview(client)
    assert summary["health"] == "ok"

    await _read(project["id"], error="no answer within 0.3 s (ReadTimeout)")
    [summary] = await _overview(client)
    assert (summary["health"], summary["ingestion_failing"]) == ("failing", False)
    assert summary["health_detail"] == "reads: no answer within 0.3 s (ReadTimeout)"
    health = (await client.get("/api/v1/projects/billing-api/memory/health")).json()
    assert (health["health"], health["health_detail"]) == ("failing", summary["health_detail"])
    [row] = await failures()
    assert (row["project"], row["ingestion_failing"], row["ingestion_error"]) == ("billing-api", False, "")
    assert "ReadTimeout" in row["health_detail"]

    await _read(project["id"])
    assert await failures() == []
    [summary] = await _overview(client)
    assert (summary["health"], summary["health_detail"]) == ("ok", "")


async def test_a_failed_read_and_a_failed_cycle_are_both_named(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _ingestion(project["id"], error="504 : embedding provider: no credits")
    await _read(project["id"], error="RuntimeError: refused")
    [summary] = await _overview(client)
    assert (
        summary["health_detail"]
        == "reads: RuntimeError: refused; RuntimeError: 504 : embedding provider: no credits"
    )
