"""A work item holds the work items it waits for (S96-02, ADR 0308 §1).

At creation (`blocked_by`, keys or ids), by `PATCH` (`blocked_by` replaces the list, `[]` clears it),
through the MCP door's `create_work_item`, and through the internal tracker's `link(a, b, "blocks")`. Another
project's work item, an unknown one, the work item itself and a cycle are 422 with nothing written. The DTO
names each blocker's key, title and whether it is closed, and says `blocked` while one is open.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from .test_mcp_door import _internal_tracker, _token, _tool


async def _create(client: AsyncClient, project: dict[str, Any], title: str, **body: Any) -> Any:
    response = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": title, "start": False, **body}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _patch(client: AsyncClient, item: dict[str, Any], **body: Any) -> Any:
    return await client.patch(f"/api/v1/work-items/{item['id']}", json=body)


async def _count() -> int:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int((await session.execute(select(func.count()).select_from(WorkItem))).scalar_one())


async def _close(item: dict[str, Any]) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.closed_at = utcnow()


async def _other_project(client: AsyncClient) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "ledger", "name": "Ledger", "config": {"slug": "ledger", "org": "northwind"}},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_a_work_item_is_born_waiting_for_others_by_key_or_by_id(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    first = await _create(client, project, "Write the schema")
    second = await _create(client, project, "Write the API")
    third = await _create(
        client,
        project,
        "Write the console",
        blocked_by=[second["tracker_key"], first["id"], first["tracker_key"]],
    )
    assert third["blocked"] is True
    # In the project's order, each once, whatever the order and the form they were named in.
    assert third["blocked_by"] == [
        {
            "id": first["id"],
            "tracker_key": first["tracker_key"],
            "title": "Write the schema",
            "closed": False,
        },
        {"id": second["id"], "tracker_key": second["tracker_key"], "title": "Write the API", "closed": False},
    ]
    assert first["blocked_by"] == [] and first["blocked"] is False
    # A list reads it the same.
    listed = await client.get(f"/api/v1/projects/{project['id']}/work-items")
    (entry,) = [item for item in listed.json()["items"] if item["id"] == third["id"]]
    assert entry["blocked_by"] == third["blocked_by"] and entry["blocked"] is True


async def test_a_closed_blocker_no_longer_blocks(client: AsyncClient, project: dict[str, Any]) -> None:
    first = await _create(client, project, "First")
    second = await _create(client, project, "Second")
    third = await _create(client, project, "Third", blocked_by=[first["tracker_key"], second["tracker_key"]])
    await _close(first)
    read = (await client.get(f"/api/v1/work-items/{third['id']}")).json()
    assert [b["closed"] for b in read["blocked_by"]] == [True, False] and read["blocked"] is True
    await _close(second)
    read = (await client.get(f"/api/v1/work-items/{third['id']}")).json()
    assert [b["closed"] for b in read["blocked_by"]] == [True, True] and read["blocked"] is False


async def test_an_unknown_or_foreign_blocker_is_422_and_nothing_is_created(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    other = await _other_project(client)
    foreign = await _create(client, other, "Elsewhere")
    before = await _count()
    for ref in ("BILLING-API-999", foreign["id"], foreign["tracker_key"]):
        refused = await client.post(
            f"/api/v1/projects/{project['id']}/work-items",
            json={"title": "T", "start": False, "blocked_by": [ref]},
        )
        assert refused.status_code == 422, refused.text
        assert f"`{ref}` names no work item of the project `billing-api`" in refused.json()["detail"]
    assert await _count() == before


async def test_a_patch_replaces_the_list_and_an_empty_one_clears_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    first = await _create(client, project, "First")
    second = await _create(client, project, "Second")
    third = await _create(client, project, "Third", blocked_by=[first["tracker_key"]])
    moved = await _patch(client, third, blocked_by=[second["id"]])
    assert moved.status_code == 200, moved.text
    assert [b["tracker_key"] for b in moved.json()["blocked_by"]] == [second["tracker_key"]]
    cleared = await _patch(client, third, blocked_by=[])
    assert (
        cleared.status_code == 200
        and cleared.json()["blocked_by"] == []
        and cleared.json()["blocked"] is False
    )
    async with session_scope(orgs="*") as session:
        audited = (
            (
                await session.execute(
                    select(AuditLog.payload)
                    .where(AuditLog.action == "workitem.blocked_by", AuditLog.target_id == third["id"])
                    .order_by(AuditLog.ts)
                )
            )
            .scalars()
            .all()
        )
    assert [entry["blocked_by"] for entry in audited] == [[second["tracker_key"]], []]
    async with session_scope(orgs="*") as session:
        # Only what it waits for changed: its fields were not touched, so not audited.
        fields = await session.execute(
            select(AuditLog.id).where(AuditLog.action == "workitem.fields", AuditLog.target_id == third["id"])
        )
        assert fields.first() is None


async def test_a_patch_with_nothing_to_change_is_422(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _create(client, project, "First")
    refused = await _patch(client, item)
    assert refused.status_code == 422, refused.text
    assert "nothing to change" in refused.text


async def test_waiting_for_itself_or_in_a_cycle_is_422_and_nothing_changes(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    a = await _create(client, project, "A")
    b = await _create(client, project, "B", blocked_by=[a["tracker_key"]])
    c = await _create(client, project, "C", blocked_by=[b["tracker_key"]])
    itself = await _patch(client, a, blocked_by=[a["tracker_key"]])
    assert (
        itself.status_code == 422 and f"{a['tracker_key']} cannot wait for itself" in itself.json()["detail"]
    )
    cycle = await _patch(client, a, blocked_by=[c["tracker_key"]])
    assert cycle.status_code == 422, cycle.text
    detail = cycle.json()["detail"]
    assert f"{a['tracker_key']} cannot wait for {c['tracker_key']}" in detail
    assert f"{c['tracker_key']} → {b['tracker_key']} → {a['tracker_key']}" in detail
    assert (await client.get(f"/api/v1/work-items/{a['id']}")).json()["blocked_by"] == []
    # Replacing a work item's own list is not a cycle with its former self.
    again = await _patch(client, b, blocked_by=[a["tracker_key"]])
    assert again.status_code == 200, again.text


async def test_the_mcp_door_files_a_work_item_that_waits(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _internal_tracker(client, project)
    first = await _create(client, project, "First")
    token = await _token(client, "mcp:write")
    client.cookies.clear()
    made = (
        await _tool(
            client,
            token,
            "create_work_item",
            project="northwind:billing-api",
            title="Second",
            start=False,
            blocked_by=[first["tracker_key"]],
        )
    )["result"]
    assert made["isError"] is False, made
    refused = (
        await _tool(
            client,
            token,
            "create_work_item",
            project="northwind:billing-api",
            title="X",
            blocked_by=["NOPE-1"],
        )
    )["result"]
    assert refused["isError"] is True and "names no work item of the project" in str(refused)
    from tranibor_api.db.models import WorkItemDependency
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(WorkItemDependency))).scalars().all()
    assert [(row.work_item_id, row.blocked_by_id) for row in rows] == [
        (made["structuredContent"]["work_item"], first["id"])
    ]


async def test_the_internal_tracker_s_link_records_the_dependency(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_adapters import AdapterSet
    from tranibor_adapters.errors import AdapterError
    from tranibor_adapters.fakes import FakeTracker
    from tranibor_adapters.tracker.internal import InternalTracker
    from tranibor_api.adapter_wiring import attach_dependencies
    from tranibor_api.db.models import WorkItemDependency
    from tranibor_api.db.session import session_scope

    a = await _create(client, project, "A")
    b = await _create(client, project, "B")
    adapters = AdapterSet.fakes()
    adapters.tracker = InternalTracker()
    attach_dependencies(adapters, project["id"])
    # `a` blocks `b`: `b` waits for `a`. Replayed, it writes nothing twice (ADR 0008).
    await adapters.tracker.link(a["tracker_key"], b["tracker_key"], "blocks")
    await adapters.tracker.link(a["tracker_key"], b["tracker_key"], "blocks")
    read = (await client.get(f"/api/v1/work-items/{b['id']}")).json()
    assert [blocker["id"] for blocker in read["blocked_by"]] == [a["id"]] and read["blocked"] is True
    async with session_scope(orgs="*") as session:
        (row,) = (await session.execute(select(WorkItemDependency))).scalars().all()
    assert row.created_by == "tracker:internal"
    # The other way round would be a cycle: refused, nothing written.
    with pytest.raises(AdapterError, match="cannot wait for"):
        await adapters.tracker.link(b["tracker_key"], a["tracker_key"], "blocks")
    # An origin is already on the row: nothing to record, nothing refused.
    await adapters.tracker.link(a["tracker_key"], b["tracker_key"], "origin")
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(WorkItemDependency))).scalars().all()) == 1
    # A tracker that is not the internal one keeps its own links.
    fake = AdapterSet.fakes()
    attach_dependencies(fake, project["id"])
    assert isinstance(fake.tracker, FakeTracker)
