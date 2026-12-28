"""A person's principals for an external index, under forced row-level security (S93-09, ADR 0291).

`principals_of` reads `connected_accounts` (an Atlassian account's subject). That table has a RESTRICTIVE
owner-only policy (`e8c0e2a4b6d8`): only the platform scope and the person themselves read a row.
`test_knowledge_principals.py` reads under `orgs="*"` (the platform scope, which the policy lets through),
so it never met the policy.

Proven here, on a real PostgreSQL, as the non-superuser role with RLS forced: a session scoped to the
organisation that does NOT name the person (or names someone else) does not read their account, so the
principals it computes miss `atlassian:<subject>` (it fails closed: the person sees fewer documents, never
more); and every door that computes a person's principals does name them or runs in the platform scope, so
the principal reaches the index from the console's search route, the MCP door, a run's search, and an Ask
conversation. NOT proven: a context added later (the first test says what such a context must do: name the
person it computes for), a real Atlassian tenant, a real Ecphoria."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from tranibor_adapters.fakes.knowledge_index import FakeKnowledgeIndex, fake_knowledge_index

from .conftest import without_postgres
from .kits.knowledge_external import ALICE, BOB, PLAN
from .kits.knowledge_external import connector as _connector
from .kits.knowledge_external import external as _external
from .kits.knowledge_external import stage as _stage
from .kits.knowledge_principals import connected as _connected
from .kits.knowledge_principals import org_id as _org_id
from .kits.knowledge_principals import user as _user
from .kits.mcp_docs import rpc as _rpc
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture, used by name
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401
from .test_knowledge_files import _run
from .test_knowledge_rights import ORG, _as, _uid

pytestmark = [without_postgres, pytest.mark.usefixtures("on_postgres")]

ATLASSIAN_URL = "https://mcp.atlassian.com/v1/sse"
SUBJECT = "712020:abc"
ADMIN = "admin@northwind.dev"


@pytest.fixture(autouse=True)
def index() -> Iterator[FakeKnowledgeIndex]:
    fake = fake_knowledge_index()
    fake.clear()
    yield fake
    fake.clear()


async def _search(client: AsyncClient) -> None:
    answer = await client.post(f"{ORG}/wiki/search", json={"query": "zebra"})
    assert answer.status_code == 200, answer.text


async def _run_search(client: AsyncClient, project: dict[str, Any], initiated_by: str) -> None:
    token = await _run(project, [{"slug": "wiki", "mode": "index"}], initiated_by)
    client.cookies.clear()
    answer = await client.post(
        "/api/v1/internal/runs/run-kb/knowledge/search",
        json={"query": "zebra"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert answer.status_code == 200, answer.text


async def _door_search(client: AsyncClient, email: str) -> None:
    """The person's own Claude: a `mcp:read` token of theirs, and `knowledge_search` on the MCP door."""
    async with _as(client, email, org_role="viewer") as person:
        created = await person.post("/api/v1/me/tokens", json={"name": "claude", "scopes": ["mcp:read"]})
        assert created.status_code == 201, created.text
    client.cookies.clear()
    answer = await _rpc(
        client,
        str(created.json()["token"]),
        "tools/call",
        {"name": "knowledge_search", "arguments": {"query": "zebra"}},
    )
    assert answer.status_code == 200 and "error" not in answer.json(), answer.text


def _sent(index: FakeKnowledgeIndex) -> set[str]:
    """Every principal the platform sent to the index with a search."""
    return {principal for call in index.calls if call[0] == "search" for principal in call[2] or ()}


async def _atlassian(email: str, subject: str = SUBJECT) -> None:
    await _connected(email, "atlassian", subject, url=ATLASSIAN_URL)


async def test_the_owner_only_policy_hides_an_account_from_a_session_that_does_not_name_its_owner(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.knowledge.principals import principals_of

    await _uid(client, ALICE, org_role="viewer")
    bob = await _uid(client, BOB, org_role="viewer")
    await _atlassian(ALICE)
    alice, org_id = await _user(ALICE), await _org_id()

    async with session_scope(orgs="*") as session:
        policies = {
            str(name): bool(permissive)
            for name, permissive in (
                await session.execute(
                    text(
                        "SELECT polname, polpermissive FROM pg_policy "
                        "WHERE polrelid = 'connected_accounts'::regclass"
                    )
                )
            ).all()
        }
    assert policies == {
        "connected_accounts_org_isolation": True,
        "connected_accounts_owner_only": False,
        "connected_accounts_project_wall": False,
    }

    async def principals(orgs: Any, named: str | None) -> tuple[str, ...]:
        async with session_scope(orgs=orgs) as session:
            if named is not None:
                await name_the_user(session, named)
            return await principals_of(session, org_id=org_id, user=alice, base=None)

    held = ("user:alice@northwind.dev", f"atlassian:{SUBJECT}")
    assert await principals(["northwind"], alice.id) == held, "the person's own session reads their account"
    assert await principals("*", None) == held, "the platform scope reads it (a run, the internal API)"
    only = ("user:alice@northwind.dev",)
    assert await principals(["northwind"], None) == only, "an organisation scope that names nobody does not"
    assert await principals(["northwind"], bob) == only, "nor one that names someone else"


async def test_the_console_search_sends_the_atlassian_principal_of_the_person(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    await _uid(client, ALICE, org_role="viewer")
    await _atlassian(ALICE)
    async with _as(client, ALICE, org_role="viewer") as alice:
        await _search(alice)
    assert {f"user:{ALICE}", f"atlassian:{SUBJECT}"} <= _sent(index)


async def test_the_mcp_door_sends_the_atlassian_principal_of_the_person(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    await _atlassian_for(client, ALICE)
    await _door_search(client, ALICE)
    assert {f"user:{ALICE}", f"atlassian:{SUBJECT}"} <= _sent(index)


async def _atlassian_for(client: AsyncClient, email: str) -> None:
    await _uid(client, email, org_role="viewer")
    await _atlassian(email)


async def test_a_run_sends_the_atlassian_principal_of_the_person_it_acts_for(
    client: AsyncClient, admin: str, project: dict[str, Any], index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    await _atlassian_for(client, ALICE)
    await _run_search(client, project, f"person:{ALICE}")
    assert {f"user:{ALICE}", f"atlassian:{SUBJECT}"} <= _sent(index)


@pytest.mark.usefixtures("synthetic_installation")
async def test_an_ask_conversation_sends_the_atlassian_principal_of_its_person(
    client: AsyncClient,
    admin: str,
    index: FakeKnowledgeIndex,
    upstream: Upstream,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    from .kits.conversation_bases import _bases
    from .kits.conversations import _open, _say

    ids = await _bases()
    await _connector()
    await _external(client)
    async with session_scope(orgs="*") as session:
        (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "wiki"))
        ).scalar_one().installation_id = ids["installation"]
    index.put("kb", "p/mine", PLAN, acl=[f"user:{ADMIN}"], facets={"title": "Plan"})
    await _atlassian(ADMIN, "712020:admin")
    await _agent(client)
    upstream.model.call("knowledge_search", {"base": "wiki", "query": "zebra"}).say("done")
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    assert (await _say(client, conversation, "what about zebras?")).status_code == 200
    assert {f"user:{ADMIN}", "atlassian:712020:admin"} <= _sent(index)
