"""`ask_assistant(about)` and `list_discussions` of the MCP door (S63-48, ADR 0235).

A discussion opened through the door says what it is about (a work item or a project), and keeps what the
token was: bound to a project it stays inside it, without `mcp:write` it proposes nothing on the platform.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import re
from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import as_user
from .kits.assistant_door import ORG, connector, idp, idp_token, install_plugin, offline  # noqa: F401
from .kits.mcp_assistants import _call, _names, _rpc
from .kits.mcp_two_organisations import _item
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_mcp_assistants import _person, installed  # noqa: F401

ASSISTANT = "northwind:investment-assistant"
EMAIL = "ines@northwind.dev"


async def _bound(client: AsyncClient, project: str, *scopes: str) -> str:
    await as_user(client, EMAIL)
    created = await client.post(
        "/api/v1/me/tokens", json={"name": "bound", "scopes": list(scopes), "project": project}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["token"])


async def _second_project(client: AsyncClient) -> dict[str, Any]:
    await as_user(client, "admin@northwind.dev")
    made = await client.post(
        f"{ORG}/projects",
        json={"slug": "ledger", "name": "Ledger", "config": {"slug": "ledger", "org": "northwind"}},
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _record(conversation_id: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation_id)
        assert record is not None
        session.expunge(record)
        return record


async def _failure(client: AsyncClient, token: str, tool: str, arguments: dict[str, Any]) -> str:
    response = await _rpc(client, token, "tools/call", {"name": tool, "arguments": arguments})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["isError"], result
    return str(result["content"][0]["text"])


async def test_a_discussion_asked_about_a_work_item_is_about_it(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    await _item(project["id"], "BIL-7", "Late supplier", waiting=False)
    upstream.model.say("It is late.")
    asked = await _call(
        client, installed, "ask_assistant", {"assistant": ASSISTANT, "message": "Why?", "about": "BIL-7"}
    )
    await as_user(client, EMAIL)
    read = (await client.get(f"/api/v1/me/conversations/{asked['conversation_id']}")).json()
    assert read["scope_kind"] == "work_item" and read["scope_name"].startswith("BIL-7"), read
    assert (await _record(asked["conversation_id"])).origin == {"project_id": None, "writes": False}


def test_about_reads_org_key_as_a_work_item_and_org_slug_as_a_project() -> None:
    """S63-110: `northwind:REC-12` is the work item `REC-12` of `northwind` (the qualifier S63-95 gave the
    REST scope); it used to be read as a project named `REC-12`. A lower-case slug stays a project."""
    from tranibor_api.services.conversation_scope import scope_from_about

    assert scope_from_about("northwind:REC-12").model_dump() == {
        "kind": "work_item",
        "ref": "northwind:REC-12",
    }
    assert scope_from_about("northwind/REC-12").model_dump() == {
        "kind": "work_item",
        "ref": "northwind:REC-12",
    }
    assert scope_from_about("northwind:ledger").model_dump() == {"kind": "project", "ref": "northwind:ledger"}
    assert scope_from_about("REC-12").model_dump() == {"kind": "work_item", "ref": "REC-12"}


async def test_a_discussion_asked_about_a_qualified_key_is_about_that_work_item(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    """S63-110, end to end through the door: `about: northwind:BIL-7` opens it about the work item."""
    item_id = await _item(project["id"], "BIL-7", "Late supplier", waiting=False)
    upstream.model.say("It is late.")
    asked = await _call(
        client,
        installed,
        "ask_assistant",
        {"assistant": ASSISTANT, "message": "Why?", "about": "northwind:BIL-7"},
    )
    record = await _record(asked["conversation_id"])
    assert (record.scope_kind, record.scope_ref) == ("work_item", item_id)


async def test_about_a_work_item_nobody_reads_is_not_found(client: AsyncClient, installed: str) -> None:
    refused = await _failure(
        client, installed, "ask_assistant", {"assistant": ASSISTANT, "message": "Why?", "about": "NOPE-1"}
    )
    assert "NOPE-1" in refused or "not found" in refused.lower(), refused


async def test_a_token_bound_to_a_project_cannot_ask_about_another_one(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    other = await _second_project(client)
    await _item(other["id"], "LED-1", "Elsewhere", waiting=False)
    await _item(project["id"], "BIL-8", "Here", waiting=False)
    token = await _bound(client, "northwind:billing-api", "mcp:read", "mcp:write")
    for about in ("LED-1", "northwind:ledger"):
        refused = await _failure(
            client, token, "ask_assistant", {"assistant": ASSISTANT, "message": "Why?", "about": about}
        )
        assert "nothing found" in refused, refused
    upstream.model.say("Here.").say("Default.")
    named = await _call(
        client, token, "ask_assistant", {"assistant": ASSISTANT, "message": "Why?", "about": "BIL-8"}
    )
    assert named["status"] == "completed"
    plain = await _call(client, token, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    await as_user(client, EMAIL)
    read = (await client.get(f"/api/v1/me/conversations/{plain['conversation_id']}")).json()
    assert read["scope_kind"] == "project", "a bound token that says nothing is about its project"
    record = await _record(plain["conversation_id"])
    assert record.origin == {"project_id": project["id"], "writes": True}


async def test_the_platform_tools_of_a_bound_discussion_see_its_project_only(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_launches import person_of

    await _second_project(client)
    token = await _bound(client, "northwind:billing-api", "mcp:read", "mcp:write")
    upstream.model.say("Ok.")
    asked = await _call(client, token, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    free = await _call(client, installed, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    upstream.model.say("Ok.")
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import AgentSessionRecord

        bound = await person_of(session, await session.get(AgentSessionRecord, asked["conversation_id"]))
        wide = await person_of(session, await session.get(AgentSessionRecord, free["conversation_id"]))
    assert bound is not None and wide is not None
    assert bound.org_roles == {} and list(bound.project_roles) == ["northwind/billing-api"]
    assert wide.org_roles, "a console or unbound discussion keeps the person's own rights"


async def test_a_read_only_token_gets_no_proposal_and_the_platform_refuses_one(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_extras import conversation_extras
    from tranibor_api.services.conversation_platform import call

    upstream.model.say("Ok.")
    asked = await _call(client, installed, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    record = await _record(asked["conversation_id"])
    assert record.origin == {"project_id": None, "writes": False}
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import AgentSessionRecord

        live = await session.get(AgentSessionRecord, asked["conversation_id"])
        told = await call(session, live, "propose_item_action", {"work_item": "BIL-1", "action": "pause"})
        extras = await conversation_extras(session, live, [])
    assert told.startswith("not proposed: this discussion was opened with a read-only token"), told
    assert extras.platform == {} and extras.tasks == {} and extras.launches == {}


async def test_list_discussions_is_the_callers_own_and_filters(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    await _item(project["id"], "BIL-9", "Late supplier", waiting=False)
    upstream.model.say("a").say("b")
    one = await _call(
        client,
        installed,
        "ask_assistant",
        {"assistant": ASSISTANT, "message": "Supplier delay?", "about": "BIL-9"},
    )
    two = await _call(
        client, installed, "ask_assistant", {"assistant": ASSISTANT, "message": "Weather today"}
    )
    everything = await _call(client, installed, "list_discussions", {})
    ids = [d["conversation_id"] for d in everything["discussions"]]
    assert set(ids) == {one["conversation_id"], two["conversation_id"]}
    first = everything["discussions"][0]
    assert {"title", "about", "last_activity_at", "url"} <= set(first)
    assert first["url"].endswith(f"/conversations/{first['conversation_id']}")
    about = await _call(client, installed, "list_discussions", {"about": "BIL-9"})
    assert [d["conversation_id"] for d in about["discussions"]] == [one["conversation_id"]]
    text = await _call(client, installed, "list_discussions", {"q": "weather"})
    assert [d["conversation_id"] for d in text["discussions"]] == [two["conversation_id"]]
    # Someone else sees none of them.
    other = await _person(client, "paul@northwind.dev", ["grp-investors"])
    assert (await _call(client, other, "list_discussions", {}))["discussions"] == []


async def test_list_discussions_of_a_bound_token_holds_its_project_only(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    other = await _second_project(client)
    await _item(other["id"], "LED-2", "Elsewhere", waiting=False)
    await _item(project["id"], "BIL-10", "Here", waiting=False)
    upstream.model.say("a").say("b")
    await _call(
        client, installed, "ask_assistant", {"assistant": ASSISTANT, "message": "x", "about": "LED-2"}
    )
    here = await _call(
        client, installed, "ask_assistant", {"assistant": ASSISTANT, "message": "y", "about": "BIL-10"}
    )
    token = await _bound(client, "northwind:billing-api", "mcp:read")
    listed = await _call(client, token, "list_discussions", {})
    assert [d["conversation_id"] for d in listed["discussions"]] == [here["conversation_id"]]


async def test_list_discussions_is_read_only_and_named_without_a_decision(
    client: AsyncClient, installed: str
) -> None:
    response = await _rpc(client, installed, "tools/list")
    tool = next(t for t in response.json()["result"]["tools"] if t["name"] == "list_discussions")
    assert tool["annotations"]["readOnlyHint"] is True
    assert not re.search(r"decid|approv|reject|answer", tool["name"])
    assert "list_discussions" in await _names(client, installed)


async def test_ask_without_an_assistant_uses_the_only_one(
    client: AsyncClient, installed: str, upstream: Upstream
) -> None:
    upstream.model.say("Hello.")
    asked = await _call(client, installed, "ask_assistant", {"message": "Hi"})
    assert asked["status"] == "completed" and asked["text"] == "Hello."


async def test_an_unbound_writer_leaves_no_restriction(
    client: AsyncClient, installed: str, upstream: Upstream
) -> None:
    await as_user(client, EMAIL)
    created = await client.post("/api/v1/me/tokens", json={"name": "w", "scopes": ["mcp:read", "mcp:write"]})
    upstream.model.say("Hello.")
    asked = await _call(client, str(created.json()["token"]), "ask_assistant", {"message": "Hi"})
    assert (await _record(asked["conversation_id"])).origin is None


async def _writer(client: AsyncClient) -> str:
    await as_user(client, EMAIL)
    created = await client.post(
        "/api/v1/me/tokens", json={"name": "wide", "scopes": ["mcp:read", "mcp:write"]}
    )
    return str(created.json()["token"])


async def test_a_bound_token_cannot_continue_or_read_a_discussion_it_did_not_open(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    await _second_project(client)
    wide = await _writer(client)
    upstream.model.say("Ok.")
    opened = await _call(client, wide, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    assert (await _record(opened["conversation_id"])).origin is None
    bound = await _bound(client, "northwind:billing-api", "mcp:read", "mcp:write")
    for tool, arguments in (
        (
            "ask_assistant",
            {"assistant": ASSISTANT, "message": "More", "conversation_id": opened["conversation_id"]},
        ),
        ("get_conversation", {"conversation_id": opened["conversation_id"]}),
    ):
        assert "not found" in await _failure(client, bound, tool, arguments)
    # Nor one bound to another project.
    other = await _bound(client, "northwind:ledger", "mcp:read", "mcp:write")
    upstream.model.say("Ok.")
    mine = await _call(client, bound, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    assert "not found" in await _failure(
        client, other, "get_conversation", {"conversation_id": mine["conversation_id"]}
    )
    # The opener still reads its own.
    assert (await _call(client, bound, "get_conversation", {"conversation_id": mine["conversation_id"]}))[
        "status"
    ]


async def test_a_read_only_token_cannot_continue_a_discussion_opened_with_write(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    wide = await _writer(client)
    upstream.model.say("Ok.")
    opened = await _call(client, wide, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    arguments = {"assistant": ASSISTANT, "message": "More", "conversation_id": opened["conversation_id"]}
    assert "not found" in await _failure(client, installed, "ask_assistant", arguments)
    # Reading it stays possible: its pending proposals are confirmed in the console.
    read = await _call(client, installed, "get_conversation", {"conversation_id": opened["conversation_id"]})
    assert read["status"]


async def test_a_bound_discussion_starts_no_task(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_extras import conversation_extras
    from tranibor_api.services.conversation_tasks import call

    bound = await _bound(client, "northwind:billing-api", "mcp:read", "mcp:write")
    upstream.model.say("Ok.")
    asked = await _call(client, bound, "ask_assistant", {"assistant": ASSISTANT, "message": "Hi"})
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import AgentSessionRecord

        live = await session.get(AgentSessionRecord, asked["conversation_id"])
        told = await call(session, live, {"task": "anything"})
        extras = await conversation_extras(session, live, [])
    assert told.startswith("task not started: this discussion was opened with a restricted token"), told
    assert extras.tasks == {}
