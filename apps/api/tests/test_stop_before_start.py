"""`stop` on a work item that never started closes it (S96-06, ADR 0308 §6).

Seen on 2026-12-17: a work item filed with `start: false` has no interpreter, and `stop` answered 409
`interpreter_not_running`, telling to start it — its agents included — then stop it. Stopped that way, it
was closed but kept its first state, and read "To do". Now it is closed here, in the state its workflow
ends a stop in, and a closed work item outside a terminal state reads as stopped."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .kits.work_item_migration import make_work_item, signals_of
from .test_mcp_door import _token, _tool

ERRAND = """apiVersion: tranibor/v1
kind: Workflow
metadata: {name: errand, version: 1, inputs: {type: object, properties: {proof: {type: string}}}}
initial: inbox
actors:
  holder: {type: human, group: team}
states:
  inbox: {display: To do, kind: wait}
  done: {display: Done, terminal: true}
  abandoned: {display: Abandoned, terminal: true, outcome: cancelled}
transitions:
  - id: t-do
    from: inbox
    to: done
    by: holder
    task: {title: Do it, form: {type: object, properties: {proof: {type: string}}}}
defaults:
  needs_human: {on_abandon: abandoned}
"""


async def _pinned_to(client: AsyncClient, project: dict[str, Any], yaml: str) -> dict[str, Any]:
    """A work item nobody started, pinned to the workflow `yaml` at its `inbox`."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    item = await make_work_item(client, project)
    published = await client.put(f"/api/v1/projects/{project['id']}/workflows/errand", json={"yaml": yaml})
    assert published.status_code == 200, published.text
    async with session_scope() as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None and row.temporal_wf_id is None
        row.workflow_def_id, row.state = published.json()["id"], "inbox"
    return item


async def _stop(client: AsyncClient, item: dict[str, Any]) -> Any:
    return await client.post(
        f"/api/v1/work-items/{item['id']}/actions", json={"action": "stop", "reason": "planned twice"}
    )


async def test_a_work_item_that_never_started_is_stopped_in_its_abandon_state(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import get_temporal

    item = await _pinned_to(client, project, ERRAND)
    stopped = await _stop(client, item)
    assert stopped.status_code == 202, stopped.text

    read = (await client.get(f"/api/v1/work-items/{item['id']}")).json()
    assert (read["state"], read["state_display"], read["state_outcome"]) == (
        "abandoned",
        "Abandoned",
        "cancelled",
    )
    assert read["closed_at"] is not None
    assert not get_temporal().started, "no interpreter is started to be stopped"  # type: ignore[attr-defined]
    assert not [s for s in signals_of() if s[1] == "control"], "and none is written to"
    timeline = (await client.get(f"/api/v1/work-items/{item['id']}/timeline")).json()["items"]
    (moved,) = [entry for entry in timeline if entry["kind"] == "state_change"]
    assert moved["title"] == "inbox → abandoned"
    assert moved["detail"] == "stopped before it started: planned twice"
    async with session_scope() as session:
        (audited,) = (
            await session.execute(select(AuditLog).where(AuditLog.action == "workitem.stop"))
        ).scalars()
        assert audited.payload["before_start"] is True and audited.payload["reason"] == "planned twice"

    again = await _stop(client, item)
    assert again.status_code == 409, "an ended work item is not stopped twice"


async def test_without_a_state_for_a_stop_the_work_item_reads_as_stopped(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    plain = ERRAND.replace(
        "  abandoned: {display: Abandoned, terminal: true, outcome: cancelled}\n", ""
    ).replace("defaults:\n  needs_human: {on_abandon: abandoned}\n", "")
    item = await _pinned_to(client, project, plain)
    assert (await _stop(client, item)).status_code == 202

    read = (await client.get(f"/api/v1/work-items/{item['id']}")).json()
    assert (read["state"], read["state_display"], read["state_outcome"]) == ("inbox", "Stopped", "cancelled")
    assert read["closed_at"] is not None


async def test_the_mcp_door_marks_an_ended_work_item_and_leaves_it_out_of_what_is_open(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """A state alone does not say a work item ended: a session picked up stopped ones as open work, and
    every `stop` it then sent was refused."""
    plain = ERRAND.replace(
        "  abandoned: {display: Abandoned, terminal: true, outcome: cancelled}\n", ""
    ).replace("defaults:\n  needs_human: {on_abandon: abandoned}\n", "")
    ended = await _pinned_to(client, project, plain)
    assert (await _stop(client, ended)).status_code == 202
    still_open = await _pinned_to(client, project, plain)
    token = await _token(client, "mcp:read")
    client.cookies.clear()

    async def call(tool: str, **arguments: Any) -> Any:
        answer = await _tool(client, token, tool, **arguments)
        assert answer["result"].get("isError") is not True, answer
        return answer["result"]

    async def search(**arguments: Any) -> dict[str, dict[str, Any]]:
        got = await call("search_work_items", project=project["slug"], state="inbox", **arguments)
        return {w["work_item"]: w for w in got["structuredContent"]["work_items"]}

    both = await search()
    assert (both[ended["id"]]["closed"], both[still_open["id"]]["closed"]) == (True, False)
    assert both[ended["id"]]["closed_at"] and both[still_open["id"]]["closed_at"] is None
    assert both[ended["id"]]["state_display"] == "Stopped"
    assert list(await search(open=True)) == [still_open["id"]]
    assert list(await search(open=False)) == [ended["id"]]
    text = (await call("search_work_items", project=project["slug"]))["content"][0]["text"]
    assert f"{ended['tracker_key']} [inbox, closed]" in text
    assert f"{still_open['tracker_key']} [inbox]" in text

    overview = (await call("project_overview", project=project["slug"]))["structuredContent"]
    assert overview["work_items_by_state"] == {"inbox": 1}
    assert (overview["ended"], overview["work_items_counted"]) == (1, 2)

    read = (await call("get_work_item", work_item=ended["id"]))["structuredContent"]
    assert read["closed"] is True and read["closed_at"]
