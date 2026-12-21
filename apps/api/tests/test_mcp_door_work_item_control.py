"""The MCP door drives a work item (ADR 0311): `control_work_item` and `update_work_item`.

Each calls the REST route's own function (`postWorkItemAction`, `updateWorkItem`) as the person: the right
(`item:control`), the refusals and the audit rows are the route's, the rows carry `canal: mcp`. A refusal
reaches the model word for word. Nothing decides: a work item waiting for a person is answered with the
console link and the buttons to press there.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, add_member
from .kits.mcp_admin_kit import audit_rows, rpc
from .kits.mcp_admin_kit import mint_token as token_of

MEMBER = "lea@northwind.dev"
PROJECT = "northwind:billing-api"


async def _call(app: Any, token: str, tool: str, /, **arguments: Any) -> Any:
    return await rpc(app, token, "tools/call", {"name": tool, "arguments": arguments})


async def _result(app: Any, token: str, tool: str, /, **arguments: Any) -> Any:
    return (await _call(app, token, tool, **arguments))["result"]


async def _work_item(
    app: Any, client: AsyncClient, project: dict[str, Any], token: str, **extra: Any
) -> dict[str, Any]:
    tracker = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    opened = await _result(
        app, token, "create_work_item", project=PROJECT, title="Wire the CI", start=False, **extra
    )
    assert opened["isError"] is False, opened
    return dict(opened["structuredContent"])


async def test_a_viewer_is_not_offered_to_drive_a_work_item(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _work_item(app, client, project, await token_of(app, ADMIN, "mcp:write"))
    await add_member(client, MEMBER, "viewer")
    token = await token_of(app, MEMBER, "mcp:write")
    listed = await rpc(app, token, "tools/list")
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert not names & {"control_work_item", "update_work_item"}, "item:control is a contributor's"
    called = await _call(app, token, "control_work_item", work_item=item["key"], action="pause")
    assert called["error"]["code"] == -32602, "a tool outside the rights answers like an unknown tool"


async def test_start_then_pause_go_through_the_route_and_are_audited_from_the_door(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.temporal import get_temporal

    token = await token_of(app, ADMIN, "mcp:write")
    item = await _work_item(app, client, project, token)
    started = await _result(app, token, "control_work_item", work_item=item["key"], action="mark_agent_ready")
    assert started["isError"] is False, started
    assert started["structuredContent"]["status"] == "accepted"
    temporal: Any = get_temporal()
    started_ids = [
        wid for wid, payload in temporal.started.items() if payload["work_item_id"] == item["work_item"]
    ]
    assert started_ids, "the interpreter was started"

    paused = await _result(
        app,
        token,
        "control_work_item",
        work_item=item["key"],
        action="pause",
        reason="waiting for the CI token",
    )
    assert paused["isError"] is False, paused
    assert paused["structuredContent"]["paused"] is True
    sent = [
        payload["action"]
        for wid, name, payload in temporal.signals
        if wid in started_ids and name == "control"
    ]
    assert sent == ["pause"], temporal.signals
    for action in ("workitem.mark_agent_ready", "workitem.pause"):
        rows = [row for row in await audit_rows(action) if row.target_id == item["work_item"]]
        assert [row.payload.get("canal") for row in rows] == ["mcp"], action
    assert (await audit_rows("workitem.pause"))[-1].payload["reason"] == "waiting for the CI token"


async def test_a_refusal_of_the_route_reaches_the_model_word_for_word(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    item = await _work_item(app, client, project, token)
    described = await _result(app, token, "describe_project", project=PROJECT)
    own = described["structuredContent"]["default_workflow"]
    refused = await _result(
        app, token, "control_work_item", work_item=item["key"], action="reroute", workflow=own
    )
    assert refused["isError"] is True
    assert refused["content"][0]["text"] == f"409 State conflict: the work item already follows `{own}`"
    assert not await audit_rows("workitem.reroute"), "a refusal leaves nothing"


async def test_when_the_work_item_waits_for_a_person_the_answer_says_where_and_what_to_press(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    token = await token_of(app, ADMIN, "mcp:write")
    item = await _work_item(app, client, project, token)
    async with session_scope(orgs="*") as session:
        session.add(
            HumanRequest(
                work_item_id=item["work_item"],
                project_id=project["id"],
                kind="approval",
                requested_at=utcnow(),
                payload={"question": "Approve the spec?"},
            )
        )
    answered = await _result(app, token, "control_work_item", work_item=item["key"], action="resume")
    assert answered["isError"] is False, answered
    waiting = answered["structuredContent"]["waiting_for_decision"]
    assert waiting["decision_url"].endswith(f"/items/{item['work_item']}#decision")
    assert "**Approve**, or **Send back** with a reason" in waiting["what_to_click"]
    assert "Nothing here decides it" in answered["content"][0]["text"]


def _with_a_due_date() -> str:
    """A workflow of the core's, named `dated`, with one field: `due` (`default-simple` names the
    `software-delivery` plugin's gates and step effects, which a deployment without its extension refuses)."""
    from tranibor_testkit.workflows import CORE_SIMPLE

    return CORE_SIMPLE.replace(
        "  name: core-simple\n",
        "  name: dated\n  inputs:\n    type: object\n    properties:\n      due: { type: string }\n",
        1,
    )


async def test_update_work_item_changes_its_fields_through_the_route(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    undeclared = await _work_item(app, client, project, token)
    refused = await _result(
        app, token, "update_work_item", work_item=undeclared["key"], fields={"due": "soon"}
    )
    assert refused["isError"] is True
    # The project's default: `default-simple` with the `software-delivery` plugin, `default-request` without.
    assert refused["content"][0]["text"].startswith("422 Unprocessable entity: workflow `default-")
    assert "declares no field" in refused["content"][0]["text"]

    saved = await _result(app, token, "save_workflow", project=PROJECT, yaml=_with_a_due_date())
    assert saved["isError"] is False, saved
    item = await _work_item(app, client, project, token, workflow="dated")
    updated = await _result(
        app, token, "update_work_item", work_item=item["key"], fields={"due": "2026-12-24"}
    )
    assert updated["isError"] is False, updated
    assert updated["structuredContent"]["fields"]["due"] == "2026-12-24"
    got = await client.get(f"/api/v1/work-items/{item['work_item']}")
    assert got.json()["fields"]["due"] == "2026-12-24"
    rows = [row for row in await audit_rows("workitem.fields") if row.target_id == item["work_item"]]
    assert [row.payload.get("canal") for row in rows] == ["mcp"]

    reserved = await _result(app, token, "update_work_item", work_item=item["key"], fields={"tracker": {}})
    assert reserved["isError"] is True
    assert reserved["content"][0]["text"].startswith(
        "422 Unprocessable entity: `fields.tracker` is reserved: the platform writes what the tracker says"
    )
