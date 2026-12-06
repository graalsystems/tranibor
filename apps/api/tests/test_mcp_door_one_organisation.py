"""The door's readers stay in one organisation and search work items in SQL (S63-42).

Three properties: a context organisation is a fence (`_visible_projects`, key lookups); a key that several
readable projects hold is refused rather than guessed; and `search_work_items` and
`list_pending_decisions` read in a number of statements that does not grow with the rows they return.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import event

from .kits.mcp_two_organisations import ADMIN, _item, _principal
from .test_mcp_door import _token, _tool


async def _statements(client: AsyncClient, token: str, tool: str, **arguments: Any) -> tuple[int, Any]:
    from tranibor_api.db.session import get_engine

    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        answer = await _tool(client, token, tool, **arguments)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert answer["result"].get("isError") is not True, answer
    return len(seen), answer["result"]["structuredContent"]


async def _call(tool: str, org: str | None, **arguments: Any) -> Any:
    """Run a reader with a context that is not a project's: `Context(..., project=None, org=<org>)`."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.mcp.caller import Caller
    from tranibor_api.mcp.tools import Context, ToolRefused, core_tools

    caller = Caller(await _principal(ADMIN), None, frozenset({"mcp:read"}))
    async with session_scope() as session:
        ctx = Context(session=session, caller=caller, project=None, org=org, console="https://console.test")
        execute = next(t.execute for t in core_tools(ctx) if t.name == tool)
        try:
            return (await execute(ctx, arguments))[1]
        except ToolRefused as refused:
            return {"refused": str(refused)}


async def test_a_context_organisation_is_a_fence_for_the_projects(
    client: AsyncClient, two_organisations: dict[str, Any], project: dict[str, Any]
) -> None:
    token = await _token(client, "mcp:read")
    client.cookies.clear()
    everywhere = (await _tool(client, token, "list_projects"))["result"]["structuredContent"]["projects"]
    assert {p["project"] for p in everywhere} == {"northwind:billing-api", "subsidiary:ledger"}, (
        "no fence: both"
    )

    fenced = await _call("list_projects", "subsidiary")
    assert [p["project"] for p in fenced["projects"]] == ["subsidiary:ledger"]
    await _item(project["id"], "BIL-1", "In the other organisation", waiting=True)
    await _item(two_organisations["id"], "LED-1", "In the fence", waiting=True)
    waiting = await _call("list_pending_decisions", "subsidiary")
    assert [(w["project"], w["key"]) for w in waiting["pending"]] == [("subsidiary:ledger", "LED-1")]
    found = await _call("search_work_items", "subsidiary")
    assert [w["key"] for w in found["work_items"]] == ["LED-1"]
    named = await _call("search_work_items", "subsidiary", project="northwind:billing-api")
    assert "not found" in named["refused"], "a project of another organisation is not searched from the fence"


async def test_a_key_held_by_two_organisations_is_refused_unless_an_organisation_says_which(
    client: AsyncClient, two_organisations: dict[str, Any], project: dict[str, Any]
) -> None:
    mine = await _item(project["id"], "DUP-1", "Billing copy", waiting=False)
    theirs = await _item(two_organisations["id"], "DUP-1", "Ledger copy", waiting=False)
    token = await _token(client, "mcp:read")
    client.cookies.clear()

    refused = (await _tool(client, token, "get_work_item", work_item="DUP-1"))["result"]
    assert refused["isError"] is True
    assert "ambiguous" in refused["content"][0]["text"], refused

    assert (await _call("get_work_item", "northwind", work_item="DUP-1"))["work_item"] == mine
    assert (await _call("get_work_item", "subsidiary", work_item="DUP-1"))["work_item"] == theirs
    by_id = await _call("get_work_item", "northwind", work_item=theirs)
    assert "not found" in by_id["refused"], "an id of another organisation is not found from the fence"


async def _grow(client: AsyncClient, billing: dict[str, Any], tool: str, **arguments: Any) -> tuple[Any, Any]:
    """The statements `tool` takes over 3 waiting, marked work items, then over 18, and the 18's answer."""
    for number in range(3):
        await _item(billing["id"], f"FEW-{number}", f"Few {number}", waiting=True, marked=True)
    token = await _token(client, "mcp:read")
    client.cookies.clear()
    few, _ = await _statements(client, token, tool, **arguments)
    for number in range(15):
        await _item(billing["id"], f"MANY-{number}", f"Many {number}", waiting=True, marked=True)
    many, answer = await _statements(client, token, tool, **arguments)
    return (few, many), answer


async def test_search_reads_in_statements_that_do_not_grow_with_the_rows(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    (few, many), answer = await _grow(client, project, "search_work_items", project="billing-api", limit=50)
    assert len(answer["work_items"]) == 18
    assert many == few, "search_work_items: statements grew with the rows"


async def _pinned(billing: dict[str, Any], start: int, stop: int) -> None:
    """Work items `PIN-<n>`, each pinned to its own retired version `n` of a workflow whose state `request`
    is displayed `Request v<n>`."""
    from tranibor_api.db.models import WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        for n in range(start, stop):
            yaml = (
                "apiVersion: tranibor/v1\nkind: Workflow\n"
                f"metadata: {{name: pinned, version: {n + 1}}}\n"
                "actors:\n  hr: {type: human, group: hr}\n"
                f"states:\n  request: {{display: Request v{n + 1}, kind: wait}}\n"
                "  filled: {display: Filled, terminal: true}\n"
                "transitions:\n  - {id: t-fill, from: request, to: filled, by: hr}\n"
            )
            version = WorkflowDef(
                project_id=billing["id"],
                name="pinned",
                version=n + 1,
                yaml=yaml,
                json_doc={},
                checksum=f"pinned-{n + 1}",
                is_active=False,
            )
            session.add(version)
            await session.flush()
            session.add(
                WorkItem(
                    project_id=billing["id"],
                    tracker_key=f"PIN-{n}",
                    title=f"Pinned {n}",
                    state="request",
                    workflow_def_id=version.id,
                )
            )


async def test_search_reads_the_workflows_of_a_page_at_once(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """S63-94, after review: the state in words (`state_display`) is read from the workflow each work item
    was born in, for the whole page at once (`work_item_workflows`, #2285): work items pinned to many
    versions do not cost a statement each."""
    token = await _token(client, "mcp:read")
    client.cookies.clear()
    await _pinned(project, 0, 3)
    few, _ = await _statements(client, token, "search_work_items", project="billing-api", limit=50)
    await _pinned(project, 3, 18)
    many, answer = await _statements(client, token, "search_work_items", project="billing-api", limit=50)
    shown = {w["key"]: w["state_display"] for w in answer["work_items"]}
    assert shown == {f"PIN-{n}": f"Request v{n + 1}" for n in range(18)}, "each in its own version's words"
    assert many == few, f"18 versions read {many} statements and 3 read {few}: one read per version"


async def test_a_stored_workflow_that_no_longer_parses_leaves_the_state_as_it_is(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """S63-94, after the second adversarial review: the state in words is read from the workflow a work item
    was pinned to. A stored definition that no longer parses (broken YAML, or a stored document a newer
    model refuses) must not fail the read: the state is said as it is."""
    from tranibor_api.db.models import WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope

    broken = {
        "BRK-1": ("states: [unclosed\n", {}),
        "BRK-2": ("", {"initial": "request", "states": "not a mapping"}),
    }
    async with session_scope() as session:
        for n, (key, (yaml, doc)) in enumerate(broken.items()):
            version = WorkflowDef(
                project_id=project["id"],
                name="broken",
                version=n + 1,
                yaml=yaml,
                json_doc=doc,
                checksum=f"broken-{n + 1}",
                is_active=False,
            )
            session.add(version)
            await session.flush()
            session.add(
                WorkItem(
                    project_id=project["id"],
                    tracker_key=key,
                    title=f"Broken {n}",
                    state="request",
                    workflow_def_id=version.id,
                )
            )
    token = await _token(client, "mcp:read")
    client.cookies.clear()
    answer = await _tool(client, token, "search_work_items", project="billing-api", limit=50)
    assert "error" not in answer, answer
    shown = {w["key"]: w["state_display"] for w in answer["result"]["structuredContent"]["work_items"]}
    assert shown == {"BRK-1": "request", "BRK-2": "request"}, shown


async def test_pending_decisions_read_in_statements_that_do_not_grow_with_the_rows(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    (few, many), answer = await _grow(client, project, "list_pending_decisions")
    assert len(answer["pending"]) == 18
    assert many == few, "list_pending_decisions: statements grew with the rows"


async def test_search_filters_and_limits_in_the_query_with_the_same_results(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _item(project["id"], "BIL-1", "Invoice 100% paid", waiting=False)
    await _item(project["id"], "BIL-2", "Refund the customer", waiting=True)
    await _item(project["id"], "XYZ_3", "Plain", waiting=True)
    token = await _token(client, "mcp:read")
    client.cookies.clear()

    async def keys(**arguments: Any) -> list[str]:
        got = (await _tool(client, token, "search_work_items", **arguments))["result"]["structuredContent"]
        return [w["key"] for w in got["work_items"]]

    assert sorted(await keys(project="billing-api")) == ["BIL-1", "BIL-2", "XYZ_3"]
    assert await keys(project="billing-api", query="REFUND") == ["BIL-2"], "case-insensitive on the title"
    assert await keys(project="billing-api", query="xyz_") == ["XYZ_3"], "and on the key"
    assert await keys(project="billing-api", query="100%") == ["BIL-1"]
    assert await keys(project="billing-api", query="%") == ["BIL-1"], "a wildcard is text, not a wildcard"
    assert sorted(await keys(project="billing-api", waiting_for_human=True)) == ["BIL-2", "XYZ_3"]
    assert len(await keys(project="billing-api", limit=2)) == 2
    assert len(await keys(project="billing-api", waiting_for_human=True, limit=1)) == 1, (
        "limit after the filter"
    )
    assert sorted(await keys()) == ["BIL-1", "BIL-2", "XYZ_3"], "the project is optional"
