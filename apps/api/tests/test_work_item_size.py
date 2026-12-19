"""A person changes a work item's size after its birth (ADR 0337).

`PATCH /work-items/{id}` with `size` sets the size the platform judges the work item by (the diff bound of
`diff_size_max`, the stage budgets), audited `workitem.size` with the size before and after; the same size
writes nothing. The MCP door's `update_work_item` takes `size` through the same route, so a person's client
can do what an agent's "raise the cap for this ticket" asks for.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.mcp_admin_kit import audit_rows, rpc
from .kits.mcp_admin_kit import mint_token as token_of

PROJECT = "northwind:billing-api"
VIEWER = "lea@northwind.dev"


async def _item(client: AsyncClient, project: dict[str, Any], **body: Any) -> dict[str, Any]:
    tracker = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Player", "start": False, **body}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _size_rows(item: dict[str, Any]) -> list[Any]:
    return [row for row in await audit_rows("workitem.size") if row.target_id == item["id"]]


async def test_a_patch_changes_the_size_and_audits_before_and_after(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project, size="M")
    changed = await client.patch(f"/api/v1/work-items/{item['id']}", json={"size": "XL"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["size"] == "XL"
    assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["size"] == "XL"
    rows = await _size_rows(item)
    assert [(row.payload["before"], row.payload["after"]) for row in rows] == [("M", "XL")]

    again = await client.patch(f"/api/v1/work-items/{item['id']}", json={"size": "XL"})
    assert again.status_code == 200, again.text
    assert len(await _size_rows(item)) == 1, "the same size writes nothing"


async def test_a_size_outside_the_four_is_422_and_nothing_changes(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project, size="L")
    refused = await client.patch(f"/api/v1/work-items/{item['id']}", json={"size": "XXL"})
    assert refused.status_code == 422, refused.text
    assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["size"] == "L"
    assert await _size_rows(item) == []


async def test_a_viewer_may_not_change_the_size(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _item(client, project, size="M")
    await add_member(client, VIEWER, "viewer")
    await as_user(client, VIEWER)
    refused = await client.patch(f"/api/v1/work-items/{item['id']}", json={"size": "XL"})
    assert refused.status_code == 403, refused.text
    await as_user(client, ADMIN)
    assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["size"] == "M"


async def test_the_door_changes_the_size_through_the_route(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project, size="L")
    token = await token_of(app, ADMIN, "mcp:write")
    called = await rpc(
        app,
        token,
        "tools/call",
        {"name": "update_work_item", "arguments": {"work_item": item["tracker_key"], "size": "XL"}},
    )
    result = called["result"]
    assert result["isError"] is False, result
    assert result["structuredContent"]["size"] == "XL"
    assert "is now size XL" in result["content"][0]["text"]
    assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["size"] == "XL"
    assert [row.payload.get("canal") for row in await _size_rows(item)] == ["mcp"]

    empty = await rpc(
        app,
        token,
        "tools/call",
        {"name": "update_work_item", "arguments": {"work_item": item["tracker_key"]}},
    )
    assert empty["result"]["isError"] is True
    assert "nothing to change" in empty["result"]["content"][0]["text"]
