"""The door's readers stay in one organisation and search work items in SQL (S63-42).

Three properties: a context organisation is a fence (`_visible_projects`, key lookups); a key that several
readable projects hold is refused rather than guessed; and `search_work_items` and
`list_pending_decisions` read in a number of statements that does not grow with the rows they return.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event

from .conftest import login
from .test_mcp_door import _token, _tool

ADMIN = "admin@northwind.dev"


@pytest.fixture
async def two_organisations(client: AsyncClient, admin: str, project: dict[str, Any]) -> dict[str, Any]:
    """A second organisation (the enterprise edition opens it) with a project; the admin reads both."""
    from tranibor_api import edition

    edition.declare(edition.ENTERPRISE)
    try:
        created = await client.post("/api/v1/orgs", json={"slug": "subsidiary", "name": "The subsidiary"})
        assert created.status_code == 201, created.text
        await login(client, ADMIN)
        other = await client.post(
            "/api/v1/orgs/subsidiary/projects",
            json={"slug": "ledger", "name": "Ledger", "config": {"slug": "ledger", "org": "subsidiary"}},
        )
        assert other.status_code == 201, other.text
        yield dict(other.json())
    finally:
        edition.reset()


async def _item(project_id: str, key: str, title: str, *, waiting: bool, marked: bool = False) -> str:
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        item = WorkItem(
            project_id=project_id,
            tracker_key=key,
            title=title,
            state="review",
            restricted_knowledge=["hr"] if marked else None,
        )
        session.add(item)
        await session.flush()
        if waiting:
            session.add(
                HumanRequest(
                    work_item_id=item.id,
                    project_id=project_id,
                    kind="approval",
                    payload={"question": "Merge?"},
                    requested_at=utcnow(),
                )
            )
        return item.id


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


async def _principal(email: str) -> Any:
    """The person as the chat will hold them: read in both organisations, as an organisation admin."""
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_contracts import Role

    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        return Principal(
            user_id=user.id,
            email=email,
            org_roles={"northwind": Role.ORG_ADMIN, "subsidiary": Role.ORG_ADMIN},
        )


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
