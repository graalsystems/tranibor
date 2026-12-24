"""The MCP door shows the governed actions: a work item's, those waiting, and the caller's own (S100-06).

A ticket stood still on an approval while the door answered `pending_decision: null`, and a failed action
left no reason there. The door reads them; approving one stays a person's own session (ADR 0035)."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, add_member
from .kits.mcp_admin_kit import mint_token, rpc

READER = "reader@northwind.dev"


async def _call(app: Any, token: str, tool: str, /, **arguments: Any) -> Any:
    return await rpc(app, token, "tools/call", {"name": tool, "arguments": arguments})


async def _action_on(pid: str, item_id: str, status: str, **more: Any) -> str:
    from tranibor_api.db.models import Action, ActionEffect, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, pid)
        assert project is not None
        action = Action(
            org_id=project.org_id, project_id=pid, work_item_id=item_id, origin="transition",
            kind="publish.post", title="Post the article", params={}, effects=[],
            proposed_by={"kind": "system", "id": "system"}, approval={}, decisions=[], status=status, **more,
        )  # fmt: skip
        session.add(action)
        await session.flush()
        if status == "failed":
            session.add(
                ActionEffect(
                    org_id=project.org_id, action_id=action.id, position=0, key=f"{action.id}:0",
                    effect="connector.call", params={}, status="not_made", error="the channel answered 401",
                )
            )  # fmt: skip
        return action.id


async def _item(client: AsyncClient, pid: str) -> dict[str, Any]:
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": "A post"})
    assert created.status_code == 201, created.text
    return dict(created.json())


async def test_an_action_waiting_for_approval_is_told_everywhere_a_decision_is(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project["id"])
    action = await _action_on(project["id"], item["id"], "pending_approval")
    token = await mint_token(app, ADMIN, "mcp:write")
    page = f"/actions/{action}"

    read = (await _call(app, token, "get_work_item", work_item=item["id"]))["result"]
    (shown,) = read["structuredContent"]["actions"]
    assert shown["waiting_for_approval"] and shown["console_url"].endswith(page)
    assert "an action waits for an approval" in read["content"][0]["text"]

    listed = (await _call(app, token, "list_pending_decisions"))["result"]["structuredContent"]["pending"]
    (entry,) = [e for e in listed if e["kind"] == "governed_action"]
    assert (
        entry["key"] == item["tracker_key"] and entry["can_decide"] and entry["decision_url"].endswith(page)
    )

    mine = (await _call(app, token, "get_pending_decision"))["result"]["structuredContent"]["pending"]
    assert [e["action"] for e in mine if e["kind"] == "governed_action"] == [action]
    one = (await _call(app, token, "get_pending_decision", work_item=item["id"]))["result"]
    assert one["structuredContent"]["action"] == action and "your own session" in one["content"][0]["text"]


async def test_a_reader_sees_the_action_and_is_not_told_it_is_theirs(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project["id"])
    await _action_on(project["id"], item["id"], "pending_approval")
    await add_member(client, READER, "viewer")
    token = await mint_token(app, READER, "mcp:read")
    listed = (await _call(app, token, "list_pending_decisions"))["result"]["structuredContent"]["pending"]
    assert [e["can_decide"] for e in listed if e["kind"] == "governed_action"] == [False]
    mine = (await _call(app, token, "get_pending_decision"))["result"]["structuredContent"]["pending"]
    assert mine == []


async def test_a_failed_action_says_why(app: Any, client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _item(client, project["id"])
    await _action_on(project["id"], item["id"], "failed", error="effect 0 was not made")
    token = await mint_token(app, ADMIN, "mcp:read")
    read = (await _call(app, token, "get_work_item", work_item=item["id"]))["result"]["structuredContent"]
    (shown,) = read["actions"]
    assert shown["status"] == "failed" and shown["error"] == "effect 0 was not made"
    assert shown["effects"][0]["error"] == "the channel answered 401"
    assert not shown["waiting_for_approval"]
