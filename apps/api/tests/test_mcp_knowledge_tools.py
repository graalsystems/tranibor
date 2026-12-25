"""The knowledge tools of the MCP door (S93-05, ADR 0291): `knowledge_search` and `knowledge_read`.

A person's own Claude, connected to the platform's MCP endpoint, searches the organisation's knowledge with
THAT person's rights. Proven here through the door itself, against the fake index (an external base) and the
built-in index (SQLite, in-process ranking): what a person may not see is neither found nor read, a document
they may not see reads as one that does not exist, an index that did not answer is named, and a machine
account is nobody. NOT proven: a real Claude client connected to the door, a real Ecphoria."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.knowledge_index import FakeKnowledgeIndex, fake_knowledge_index
from tranibor_adapters.knowledge_index import IndexRefusedError

from .kits.knowledge_external import ALICE, BOB
from .kits.knowledge_external import connector as _connector
from .kits.knowledge_external import external as _external
from .kits.knowledge_external import stage as _stage
from .kits.mcp_docs import rpc as _rpc
from .kits.mcp_docs import token as _token
from .test_knowledge_rights import ORG, _as, _uid

PATHS = {"eng": "confluence/acme/ENG/1", "hr": "confluence/acme/HR/2", "public": "sharepoint/s/d/3"}
BOARD = "# Board minutes\n\n## Budget\n\nThe quokka budget was approved in full.\n"


@pytest.fixture(autouse=True)
def index() -> Iterator[FakeKnowledgeIndex]:
    fake = fake_knowledge_index()
    fake.clear()
    yield fake
    fake.clear()


async def _token_of(client: AsyncClient, email: str, **shape: Any) -> str:
    """A `mcp:read` token of this person (a member shaped as asked)."""
    async with _as(client, email, **shape) as person:
        created = await person.post("/api/v1/me/tokens", json={"name": "claude", "scopes": ["mcp:read"]})
        assert created.status_code == 201, created.text
        return str(created.json()["token"])


async def _call(client: AsyncClient, token: str, name: str, **arguments: Any) -> dict[str, Any]:
    client.cookies.clear()
    response = await _rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "error" not in body, body
    return dict(body["result"])


def _text(result: dict[str, Any]) -> str:
    return "".join(part["text"] for part in result["content"])


def _paths(result: dict[str, Any]) -> set[str]:
    return {hit["document_id"] for hit in result["structuredContent"]["hits"]}


async def _builtin_board(client: AsyncClient, **fields: Any) -> None:
    from tranibor_api.knowledge.conversion import conversions

    created = await client.post(
        ORG, json={"slug": "board", "name": "Board", "serving_mode": "index", **fields}
    )
    assert created.status_code == 201, created.text
    sent = await client.post(f"{ORG}/board/documents", files={"file": ("minutes.md", BOARD.encode())})
    assert sent.status_code == 202, sent.text
    await conversions.drain()


async def _board_document_id(client: AsyncClient) -> str:
    return str((await client.get(f"{ORG}/board")).json()["documents"][0]["id"])


# ───────────────────────────── announced ─────────────────────────────


async def test_both_tools_are_announced_read_only_to_a_read_token_on_every_door(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    token = await _token(client, "mcp:read")
    for path in ("/mcp", "/mcp/projects/northwind:billing-api"):
        found = {
            tool["name"]: tool
            for tool in (await _rpc(client, token, "tools/list", path=path)).json()["result"]["tools"]
        }
        assert {"knowledge_search", "knowledge_read"} <= set(found), path
        for name in ("knowledge_search", "knowledge_read"):
            assert found[name]["annotations"]["readOnlyHint"] is True, name
        assert "project" not in found["knowledge_search"]["inputSchema"]["properties"]
        assert found["knowledge_search"]["inputSchema"]["required"] == ["query"]
        assert found["knowledge_read"]["inputSchema"]["required"] == ["knowledge_base", "document_id"]
    root = (await _rpc(client, token, "tools/list")).json()["result"]["tools"]
    searcher = next(t for t in root if t["name"] == "knowledge_search")
    assert "organisation" in searcher["inputSchema"]["properties"]
    bound = (await _rpc(client, token, "tools/list", path="/mcp/projects/northwind:billing-api")).json()
    on_project = next(t for t in bound["result"]["tools"] if t["name"] == "knowledge_search")
    assert "organisation" not in on_project["inputSchema"]["properties"], "the project's door has its own"


# ───────────────────────────── an external index, for a person ─────────────────────────────


async def test_alice_finds_a_document_restricted_to_her_and_bob_does_not(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    alice = await _token_of(client, ALICE, org_role="viewer")
    bob = await _token_of(client, BOB, org_role="viewer")

    seen = await _call(client, alice, "knowledge_search", query="zebra")
    assert _paths(seen) == {PATHS["eng"], PATHS["public"]}
    assert "The rollout of the zebra platform" in _text(seen) and "salary bands" not in _text(seen)
    first = next(h for h in seen["structuredContent"]["hits"] if h["document_id"] == PATHS["eng"])
    assert first["base"] == "wiki" and first["document"] == "Migration plan"
    assert first["source_url"] == "https://acme.atlassian.net/wiki/1"
    assert first["heading_path"] and "https://acme.atlassian.net/wiki/1" in _text(seen)
    assert f'document_id="{PATHS["eng"]}"' in _text(seen), "the id knowledge_read needs"
    assert ("search", "kb", (f"user:{ALICE}",)) in index.calls, "the platform asserts the person's principals"

    other = await _call(client, bob, "knowledge_search", query="zebra")
    assert _paths(other) == {PATHS["hr"], PATHS["public"]}
    assert "rollout" not in _text(other)
    assert PATHS["eng"] not in _text(other)


async def test_a_document_read_through_the_door_is_the_persons_to_read(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    alice = await _token_of(client, ALICE, org_role="viewer")
    bob = await _token_of(client, BOB, org_role="viewer")

    whole = await _call(client, alice, "knowledge_read", knowledge_base="wiki", document_id=PATHS["eng"])
    assert "rollout of the zebra platform" in _text(whole) and whole["structuredContent"]["found"] is True
    # A client that shows its model the structured result alone reads the document too (S100-06).
    assert "rollout of the zebra platform" in whole["structuredContent"]["content"]
    part = await _call(
        client,
        alice,
        "knowledge_read",
        knowledge_base="wiki",
        document_id=PATHS["eng"],
        section="Migration plan > Rollout",
    )
    assert "zebra platform" in _text(part) and "salary" not in _text(part)
    invisible = await _call(client, bob, "knowledge_read", knowledge_base="wiki", document_id=PATHS["eng"])
    absent = await _call(client, bob, "knowledge_read", knowledge_base="wiki", document_id="confluence/x/404")
    assert _text(invisible) == _text(absent) == "no such document in this knowledge base"
    assert invisible["structuredContent"]["found"] is False
    assert not invisible["structuredContent"].get("content")
    assert not invisible.get("isError"), "an absent document is an answer, not a fault"


async def test_an_index_that_is_down_is_named_and_one_that_refuses_its_key_is_only_not_answering(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    token = await _token_of(client, ALICE, org_role="viewer")

    index.fail_next(operation="search")
    down = await _call(client, token, "knowledge_search", query="zebra")
    assert down["structuredContent"]["unavailable"] == ["wiki"] and down["structuredContent"]["hits"] == []
    assert "`wiki`" in _text(down) and "did not answer" in _text(down)
    assert "does not prove the knowledge is silent" in _text(down)

    index.fail_next(IndexRefusedError("[knowledge-index] 401: SECRET-DETAIL"), operation="search")
    refused = await _call(client, token, "knowledge_search", query="zebra")
    assert refused["structuredContent"]["unavailable"] == ["wiki"]
    assert "SECRET-DETAIL" not in _text(refused) and "SECRET-DETAIL" not in str(refused)

    index.fail_next(operation="read")
    unread = await _call(client, token, "knowledge_read", knowledge_base="wiki", document_id=PATHS["eng"])
    assert "not answering" in _text(unread) and "try again later" in _text(unread)
    index.fail_next(IndexRefusedError("[knowledge-index] 401: SECRET-DETAIL"), operation="read")
    refusing = await _call(client, token, "knowledge_read", knowledge_base="wiki", document_id=PATHS["eng"])
    assert "not answering" in _text(refusing) and _text(refusing) == _text(unread)
    assert "SECRET-DETAIL" not in _text(refusing)


async def test_a_machine_account_is_nobody_in_the_index(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller that is not a person reads only what carries no restriction: no principal is sent for it."""
    from tranibor_api.rbac import Principal

    await _connector()
    await _external(client)
    _stage(index)
    token = await _token_of(client, ALICE, org_role="viewer")
    from tranibor_api.mcp import knowledge_tools

    real = knowledge_tools._reader

    async def as_machine(ctx: Any, organisation: Any) -> Any:
        ctx.caller.principal = Principal(
            user_id=ctx.caller.principal.user_id,
            email=ctx.caller.principal.email,
            kind="machine",
            org_roles=dict(ctx.caller.principal.org_roles),
            project_roles=dict(ctx.caller.principal.project_roles),
        )
        return await real(ctx, organisation)

    monkeypatch.setattr(knowledge_tools, "_reader", as_machine)
    seen = await _call(client, token, "knowledge_search", query="zebra")
    assert _paths(seen) == {PATHS["public"]}
    assert ("search", "kb", ()) in index.calls, "no principal was sent for a machine"
    read = await _call(client, token, "knowledge_read", knowledge_base="wiki", document_id=PATHS["eng"])
    assert _text(read) == "no such document in this knowledge base"


# ───────────────────────────── the built-in index and the console's visibility ─────────────────────────────


async def test_a_restricted_built_in_base_is_not_searched_for_a_person_without_a_grant(
    client: AsyncClient, admin: str
) -> None:
    await _builtin_board(client, restricted=True)
    document = await _board_document_id(client)
    await _uid(client, BOB, org_role="viewer")
    alice = await _token_of(client, ALICE, org_role="viewer")
    bob = await _token_of(client, BOB, org_role="viewer")
    granted = await client.put(
        f"{ORG}/board/grants", json={"grants": [{"subject_type": "user", "subject": ALICE, "role": "viewer"}]}
    )
    assert granted.status_code == 200, granted.text

    found = await _call(client, alice, "knowledge_search", query="quokka")
    assert [h["base"] for h in found["structuredContent"]["hits"]] == ["board"]
    nothing = await _call(client, bob, "knowledge_search", query="quokka")
    assert nothing["structuredContent"]["hits"] == [] and "quokka" not in _text(nothing)
    assert "board" not in _text(nothing), "a base the person may not read is not even named"
    named = await _call(client, bob, "knowledge_search", query="quokka", knowledge_bases=["board"])
    unknown = await _call(client, bob, "knowledge_search", query="quokka", knowledge_bases=["nope"])
    assert named["isError"] is True and unknown["isError"] is True
    # A base Bob may not read and one that does not exist: the same sentence, but for the slug he typed.
    assert _text(named).replace("board", "X") == _text(unknown).replace("nope", "X")

    read_ok = await _call(client, alice, "knowledge_read", knowledge_base="board", document_id=document)
    assert "quokka budget" in _text(read_ok)
    hidden = await _call(client, bob, "knowledge_read", knowledge_base="board", document_id=document)
    absent = await _call(client, bob, "knowledge_read", knowledge_base="board", document_id="no-such-id")
    assert _text(hidden) == _text(absent) == "no such document in this knowledge base"


async def test_the_tools_narrow_to_the_bases_asked_and_a_base_hidden_from_ask_stays_readable_here(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    await _builtin_board(client)
    hidden = await client.patch(f"{ORG}/board", json={"hidden_from_ask": True})
    assert hidden.status_code == 200, hidden.text
    token = await _token_of(client, ALICE, org_role="viewer")

    both = await _call(client, token, "knowledge_search", query="zebra quokka")
    assert {h["base"] for h in both["structuredContent"]["hits"]} == {"wiki", "board"}
    only = await _call(client, token, "knowledge_search", query="zebra quokka", knowledge_bases=["board"])
    assert {h["base"] for h in only["structuredContent"]["hits"]} == {"board"}


async def test_the_organisation_is_named_when_a_person_belongs_to_several(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    token = await _token_of(client, ALICE, org_role="viewer")
    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == ALICE))).scalar_one()
        other = Organization(slug="elsewhere", name="Elsewhere", settings={})
        session.add(other)
        await session.flush()
        session.add(Membership(user_id=user.id, org_id=other.id, role="viewer"))
    ambiguous = await _call(client, token, "knowledge_search", query="zebra")
    assert (
        ambiguous["isError"] is True
        and "`northwind`" in _text(ambiguous)
        and "`elsewhere`" in _text(ambiguous)
    )
    stranger = await _call(client, token, "knowledge_search", query="zebra", organisation="nowhere")
    assert stranger["isError"] is True and "not found" in _text(stranger)
    named = await _call(client, token, "knowledge_search", query="zebra", organisation="elsewhere")
    assert not named.get("isError") and named["structuredContent"]["organisation"] == "elsewhere"


async def test_a_call_leaves_an_audit_row_under_the_organisation_and_writes_nothing(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope

    await _connector()
    await _external(client)
    _stage(index)
    token = await _token_of(client, ALICE, org_role="viewer")
    await _call(client, token, "knowledge_search", query="zebra")
    await _call(client, token, "knowledge_read", knowledge_base="wiki", document_id=PATHS["public"])
    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        rows = (
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == "mcp.call").order_by(AuditLog.ts)
                )
            )
            .scalars()
            .all()
        )
    calls = [(r.target_id, r.payload["issue"], r.payload["write"], r.org_id) for r in rows]
    assert calls == [
        ("knowledge_search", "ok", False, org.id),
        ("knowledge_read", "ok", False, org.id),
    ]
