"""A knowledge base that is a window on an external index (S93-03, ADR 0291), under the fakes.

The index is the shared `FakeKnowledgeIndex`, which applies the contract's visibility rule: a document with no
ACL is visible to all, one with an ACL to the principals it lists, `[]` to nobody. What is proven here is what
the platform SENDS (the principals it derives for the person) and what it does with the answer; Ecphoria
itself is not called."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.knowledge_index import FakeKnowledgeIndex, fake_knowledge_index
from tranibor_adapters.knowledge_index import IndexRefusedError

from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401
from .test_knowledge_files import _run
from .test_knowledge_index import MODES, _indexed_base
from .test_knowledge_rights import ORG, SOURCE, _as, _uid

ALICE, BOB = "alice@northwind.dev", "bob@northwind.dev"
PLAN = "# Migration plan\n\n## Rollout\n\nThe rollout of the zebra platform starts in March.\n"
SALARY = "# Salary bands\n\n## Grades\n\nThe zebra salary bands are listed per grade.\n"
PUBLIC = "# Handbook\n\n## Holidays\n\nThe zebra holidays are listed in the handbook.\n"
ALICE_ONLY = f"user:{ALICE}"


@pytest.fixture(autouse=True)
def index() -> Iterator[FakeKnowledgeIndex]:
    fake = fake_knowledge_index()
    fake.clear()
    yield fake
    fake.clear()


async def _connector(name: str = "idx", **fields: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            OrgConnector(
                org_id=org.id,
                name=name,
                kind="knowledge-index",
                type="ecphoria",
                config={"base_url": "http://ecphoria.test:8432", "tenant": "kb", **fields},
                status="ok",
            )
        )


async def _external(client: AsyncClient, slug: str = "wiki", **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "slug": slug,
        "name": "Wiki",
        "serving_mode": "index",
        "index_backend": "external",
        "index_connector": "idx",
        "index_config": {"project": "kb"},
        **fields,
    }
    created = await client.post(ORG, json=body)
    assert created.status_code == 201, created.text
    return dict(created.json())


def _stage(index: FakeKnowledgeIndex) -> None:
    index.put(
        "kb",
        "confluence/acme/ENG/1",
        PLAN,
        acl=[ALICE_ONLY],
        facets={
            "title": "Migration plan",
            "url": "https://acme.atlassian.net/wiki/1",
            "source": "confluence",
            "container": "ENG",
        },
    )
    index.put(
        "kb",
        "confluence/acme/HR/2",
        SALARY,
        acl=[f"user:{BOB}"],
        facets={"title": "Salary bands", "source": "confluence", "container": "HR"},
    )
    index.put(
        "kb",
        "sharepoint/s/d/3",
        PUBLIC,
        acl=None,
        facets={
            "title": "Handbook",
            "url": "https://acme.sharepoint.com/3",
            "source": "sharepoint",
            "container": "s",
        },
    )


async def _search(c: AsyncClient, query: str = "zebra", slug: str = "wiki") -> dict[str, Any]:
    answer = await c.post(f"{ORG}/{slug}/search", json={"query": query})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _paths(result: dict[str, Any]) -> set[str]:
    return {hit["document_id"] for hit in result["hits"]}


# ───────────────────────────── creation ─────────────────────────────


async def test_an_external_base_is_created_with_its_connector_and_its_index_config(
    client: AsyncClient, admin: str
) -> None:
    await _connector()
    base = await _external(
        client,
        index_config={
            "project": "kb",
            "sources": ["confluence", "confluence"],
            "everyone_principal": "org:all",
        },
    )
    assert (base["index_backend"], base["index_connector"], base["serving_mode"]) == (
        "external",
        "idx",
        "index",
    )
    assert base["index_config"] == {
        "project": "kb",
        "sources": ["confluence"],
        "containers": [],
        "everyone_principal": "org:all",
    }
    again = (await client.get(f"{ORG}/wiki")).json()
    assert again["index_config"] == base["index_config"]
    assert (await client.post(ORG, json={"slug": "plain", "name": "P"})).json()["index_backend"] == "builtin"


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"serving_mode": "files"}, "served as `index`"),
        ({"index_connector": None}, "names the `knowledge-index` connector"),
        ({"index_connector": "nope"}, "unknown `knowledge-index` connector `nope`"),
        ({"index_config": None}, "`index_config.project`"),
        ({"index_config": {"project": ""}}, "String should have at least 1 character"),
    ],
)
async def test_an_external_base_without_a_coherent_declaration_is_refused(
    client: AsyncClient, admin: str, fields: dict[str, Any], reason: str
) -> None:
    await _connector()
    body = {
        "slug": "wiki",
        "name": "Wiki",
        "serving_mode": "index",
        "index_backend": "external",
        "index_connector": "idx",
        "index_config": {"project": "kb"},
        **fields,
    }
    refused = await client.post(ORG, json=body)
    assert refused.status_code == 422, refused.text
    assert reason in refused.text


async def test_a_connector_of_another_kind_is_not_a_knowledge_index(client: AsyncClient, admin: str) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            OrgConnector(
                org_id=org.id, name="docs", kind="documents", type="sharepoint", config={}, status="ok"
            )
        )
    refused = await client.post(
        ORG,
        json={
            "slug": "wiki",
            "name": "W",
            "serving_mode": "index",
            "index_backend": "external",
            "index_connector": "docs",
            "index_config": {"project": "kb"},
        },
    )
    assert refused.status_code == 422 and "unknown `knowledge-index` connector `docs`" in refused.text


async def test_a_builtin_base_takes_no_connector(client: AsyncClient, admin: str) -> None:
    await _connector()
    refused = await client.post(
        ORG, json={"slug": "plain", "name": "P", "index_connector": "idx", "index_config": {"project": "kb"}}
    )
    assert refused.status_code == 422 and "belong to an external knowledge base" in refused.text


async def test_an_external_base_stays_indexed_and_its_config_changes_through_a_patch(
    client: AsyncClient, admin: str
) -> None:
    await _connector()
    await _connector("idx2")
    await _external(client)
    assert (await client.patch(f"{ORG}/wiki", json={"serving_mode": "files"})).status_code == 422
    assert (await client.patch(f"{ORG}/wiki", json={"index_connector": "ghost"})).status_code == 422
    moved = await client.patch(
        f"{ORG}/wiki",
        json={"index_connector": "idx2", "index_config": {"project": "kb2", "containers": ["ENG"]}},
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["index_connector"], moved.json()["index_config"]["project"]) == ("idx2", "kb2")
    renamed = await client.patch(f"{ORG}/wiki", json={"name": "Wiki 2"})
    assert renamed.status_code == 200 and renamed.json()["index_config"]["containers"] == ["ENG"]
    await client.post(ORG, json={"slug": "plain", "name": "P"})
    assert (await client.patch(f"{ORG}/plain", json={"index_connector": "idx"})).status_code == 422


# ───────────────────────────── the web search ─────────────────────────────


async def test_an_external_base_is_searched_through_the_index_and_cites_its_source(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    result = await _search(client)
    assert result["mode"] == "external" and result["unavailable"] == []
    by_path = {hit["document_id"]: hit for hit in result["hits"]}
    # The administrator is neither Alice nor Bob: the index shows them the document with no restriction.
    assert set(by_path) == {"sharepoint/s/d/3"}
    hit = by_path["sharepoint/s/d/3"]
    assert (hit["knowledge_base"], hit["document"], hit["filename"]) == ("wiki", "Handbook", "Handbook")
    assert (
        hit["heading_path"] == ["Handbook", "Holidays"]
        and hit["source_url"] == "https://acme.sharepoint.com/3"
    )
    assert "holidays" in hit["excerpt"]
    assert index.calls[-1] == ("search", "kb", ("user:admin@northwind.dev",))


async def test_the_sources_and_containers_of_the_base_narrow_the_search(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client, "sp", index_config={"project": "kb", "sources": ["sharepoint"]})
    await _external(client, "hr", index_config={"project": "kb", "containers": ["HR"]})
    _stage(index)
    index.put(
        "kb",
        "confluence/acme/HR/9",
        "# Policy\n\nzebra policy\n",
        facets={"container": "HR", "source": "confluence"},
    )
    assert _paths(await _search(client, slug="sp")) == {"sharepoint/s/d/3"}
    assert _paths(await _search(client, slug="hr")) == {"confluence/acme/HR/9"}


async def test_a_document_restricted_to_alice_is_found_by_alice_and_not_by_bob_in_the_console(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    async with _as(client, ALICE, org_role="viewer") as alice:
        assert _paths(await _search(alice)) == {"confluence/acme/ENG/1", "sharepoint/s/d/3"}
    async with _as(client, BOB, org_role="viewer") as bob:
        assert _paths(await _search(bob)) == {"confluence/acme/HR/2", "sharepoint/s/d/3"}
        assert "confluence/acme/ENG/1" not in _paths(await _search(bob, "rollout"))
    # The emails go to the index in lower case, whatever case the person signs in with.
    assert ("search", "kb", (f"user:{ALICE}",)) in index.calls


async def test_a_directory_group_reads_what_its_group_principal_lists(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    from tranibor_api.db.models import OrgGroup, OrgGroupMember
    from tranibor_api.db.session import session_scope

    await _connector()
    await _external(client)
    index.put("kb", "p/1", PLAN, acl=["group:entra-eng"], facets={"title": "Plan"})
    bob = await _uid(client, BOB, org_role="viewer")
    async with _as(client, BOB, org_role="viewer") as as_bob:
        assert _paths(await _search(as_bob)) == set()
        async with session_scope(orgs="*") as session:
            from sqlalchemy import select
            from tranibor_api.db.models import Organization

            org = (
                await session.execute(select(Organization).where(Organization.slug == "northwind"))
            ).scalar_one()
            group = OrgGroup(org_id=org.id, slug="eng", name="eng", source="scim", external_id="entra-eng")
            session.add(group)
            await session.flush()
            session.add(OrgGroupMember(org_id=org.id, group_id=group.id, user_id=bob))
        assert _paths(await _search(as_bob)) == {"p/1"}


async def test_the_everyone_principal_of_the_base_opens_the_documents_that_name_it(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client, "open", index_config={"project": "kb", "everyone_principal": "org:all"})
    await _external(client, "closed")
    index.put("kb", "p/everyone", PLAN, acl=["org:all"], facets={"title": "Plan"})
    async with _as(client, BOB, org_role="viewer") as bob:
        assert _paths(await _search(bob, slug="open")) == {"p/everyone"}
        assert _paths(await _search(bob, slug="closed")) == set()


async def test_an_empty_acl_is_visible_to_nobody(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client, "open", index_config={"project": "kb", "everyone_principal": "org:all"})
    index.put("kb", "p/none", PLAN, acl=[], facets={"title": "Plan"})
    assert _paths(await _search(client, slug="open")) == set()


# ───────────────────────────── built-in and external together ─────────────────────────────


async def test_a_search_over_both_backends_fuses_their_rankings(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.backends import router as backends
    from tranibor_api.knowledge.principals import reader_of_user

    await _connector()
    await _indexed_base(client, "framework")
    await _external(client)
    _stage(index)
    index.put(
        "kb",
        "p/tls",
        "# TLS\n\n## Versions\n\nTLS 1.3 is required in transit, zebra.\n",
        facets={"title": "TLS"},
    )
    async with session_scope(orgs="*") as session:
        bases = list((await session.execute(select(KnowledgeBase).order_by(KnowledgeBase.slug))).scalars())
        user_id = (await session.execute(select(User.id))).scalars().first()
        reader = await reader_of_user(session, bases[0].org_id, user_id)
        both = await backends.search(session, bases, "TLS version in transit", k=5, reader=reader)
        only_outside = await backends.search(
            session, [b for b in bases if b.slug == "wiki"], "TLS", k=5, reader=reader
        )
        only_inside = await backends.search(
            session, [b for b in bases if b.slug == "framework"], "TLS", k=5, reader=reader
        )
    assert {h.knowledge_base for h in both.hits} == {"framework", "wiki"}
    assert both.mode in MODES, "both answered: the built-in mode is kept"
    assert only_outside.mode == "external" and only_inside.mode in MODES
    assert both.unavailable == []
    # Reciprocal rank fusion: the first of each ranking scores 1 / (60 + 1).
    assert max(h.score for h in both.hits) == pytest.approx(1 / 61, abs=1e-5)
    assert [h.score for h in both.hits] == sorted((h.score for h in both.hits), reverse=True)


async def test_an_index_that_is_down_degrades_the_search_and_the_other_bases_still_answer(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.backends import router as backends

    await _connector()
    await _indexed_base(client, "framework")
    await _external(client)
    _stage(index)
    index.fail_next(operation="search")
    down = await _search(client)
    assert down["hits"] == [] and down["unavailable"] == ["wiki"], (
        "not an error: the search says it is incomplete"
    )
    index.fail_next(operation="search")
    async with session_scope(orgs="*") as session:
        bases = list((await session.execute(select(KnowledgeBase))).scalars())
        mixed = await backends.search(session, bases, "TLS version in transit", k=5)
    assert mixed.unavailable == ["wiki"] and {h.knowledge_base for h in mixed.hits} == {"framework"}
    assert mixed.mode in MODES and not mixed.misconfigured


async def test_an_index_that_refuses_the_credential_is_a_configuration_error_for_administrators(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    index.fail_next(
        IndexRefusedError("[knowledge-index] POST /documents/search → 401: bad key"), operation="search"
    )
    refused = await client.post(f"{ORG}/wiki/search", json={"query": "zebra"})
    assert refused.status_code == 502, refused.text
    assert "refused the connector `idx`" in refused.text and "401" in refused.text
    index.fail_next(IndexRefusedError("403"), operation="stats")
    page = (await client.get(f"{ORG}/wiki")).json()
    assert "refused the connector `idx`" in page["index"]["error"] and page["index"]["mode"] == "external"


async def test_a_connector_that_is_gone_is_a_configuration_error_too(client: AsyncClient, admin: str) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    await _connector()
    await _external(client)
    async with session_scope(orgs="*") as session:
        await session.execute(delete(OrgConnector))
    refused = await client.post(f"{ORG}/wiki/search", json={"query": "zebra"})
    assert refused.status_code == 502 and "`knowledge-index` connector `idx`" in refused.text
    assert "does not exist" in (await client.get(f"{ORG}/wiki")).json()["index"]["error"]


async def test_the_page_of_an_external_base_shows_what_the_index_holds(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    state = (await client.get(f"{ORG}/wiki")).json()["index"]
    assert (state["documents"], state["chunks"], state["mode"], state["restricted_documents"]) == (
        3,
        6,
        "external",
        2,
    )


# ───────────────────────────── what an external base cannot do ─────────────────────────────


async def test_an_external_base_has_no_uploads_sources_reindex_eval_or_distillation(
    client: AsyncClient, admin: str
) -> None:
    await _connector()
    await _external(client)
    base = f"{ORG}/wiki"
    refused = {
        "upload": await client.post(f"{base}/documents", files={"file": ("n.md", b"# N\n")}),
        "convert": await client.post(f"{base}/documents/some-id/convert"),
        "source": await client.post(f"{base}/sources", json=SOURCE),
        "sync": await client.post(f"{base}/sync"),
        "reindex": await client.post(f"{base}/reindex"),
        "eval set": await client.put(f"{base}/eval", json={"cases": [{"question": "q", "expected": ["d"]}]}),
        "eval run": await client.post(f"{base}/eval/run"),
        "estimate": await client.get(f"{base}/distill/estimate"),
        "distill": await client.post(f"{base}/distill"),
        "relaunch": await client.post(f"{base}/distill/relaunch"),
    }
    for what, answer in refused.items():
        assert answer.status_code == 409, (what, answer.text)
        assert "knowledge base `wiki` is an external index" in answer.text, what
    assert "fed there, not through the platform" in refused["upload"].text
    assert "owns its own indexing" in refused["reindex"].text
    assert "depend on the permissions of whoever asks" in refused["eval run"].text
    assert "principles skill" in refused["distill"].text


# ───────────────────────────── a run reads for a person ─────────────────────────────


async def _run_search(
    client: AsyncClient, project: dict[str, Any], initiated_by: str | None
) -> dict[str, Any]:
    token = await _run(project, [{"slug": "wiki", "mode": "index"}], initiated_by)
    client.cookies.clear()
    answer = await client.post(
        "/api/v1/internal/runs/run-kb/knowledge/search",
        json={"query": "zebra"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


@pytest.mark.parametrize(
    ("initiated_by", "expected"),
    [
        (f"person:{ALICE}", {"confluence/acme/ENG/1", "sharepoint/s/d/3"}),
        (f"person:{BOB}", {"confluence/acme/HR/2", "sharepoint/s/d/3"}),
        (f"mcp:{ALICE}", {"confluence/acme/ENG/1", "sharepoint/s/d/3"}),
        # Nobody behind the run: it still gets what carries no restriction, and nothing else.
        ("schedule:nightly", {"sharepoint/s/d/3"}),
        (None, {"sharepoint/s/d/3"}),
        ("person:ghost@northwind.dev", {"sharepoint/s/d/3"}),
    ],
)
async def test_a_run_reads_an_external_base_for_the_person_it_acts_for(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    index: FakeKnowledgeIndex,
    initiated_by: str | None,
    expected: set[str],
) -> None:
    await _connector()
    await _external(client)
    await _uid(client, ALICE, org_role="viewer")
    await _uid(client, BOB, org_role="viewer")
    _stage(index)
    result = await _run_search(client, project, initiated_by)
    assert _paths(result) == expected and result["mode"] == "external"
    sent = index.calls[-1][2]
    assert sent is not None and (
        sent == ()
        if expected == {"sharepoint/s/d/3"}
        and initiated_by not in {f"person:{BOB}"}
        and initiated_by != f"person:{ALICE}"
        and initiated_by != f"mcp:{ALICE}"
        else True
    )


async def test_a_run_is_told_when_the_index_did_not_answer_and_never_why(
    client: AsyncClient, admin: str, project: dict[str, Any], index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    index.fail_next(IndexRefusedError("[knowledge-index] 401: SECRET-DETAIL"), operation="search")
    result = await _run_search(client, project, f"person:{ALICE}")
    assert result["hits"] == [] and result["unavailable"] == ["wiki"]
    assert "SECRET-DETAIL" not in str(result)


async def test_a_run_reads_a_visible_document_and_cannot_tell_an_invisible_from_an_absent_one(
    client: AsyncClient, admin: str, project: dict[str, Any], index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    await _uid(client, ALICE, org_role="viewer")
    await _uid(client, BOB, org_role="viewer")
    _stage(index)
    token = await _run(project, [{"slug": "wiki", "mode": "index"}], f"person:{BOB}")
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}

    async def read(document_id: str, **extra: Any) -> Any:
        return await client.post(
            "/api/v1/internal/runs/run-kb/knowledge/read",
            json={"knowledge_base": "wiki", "document_id": document_id, **extra},
            headers=headers,
        )

    seen = await read("confluence/acme/HR/2")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["found"] and "zebra salary bands" in body["text"] and body["document"] == "Salary bands"
    assert body["knowledge_base"] == "wiki" and body["document_id"] == "confluence/acme/HR/2"
    section = await read("confluence/acme/HR/2", section="Salary bands > Grades")
    assert section.status_code == 200 and section.json()["heading_path"] == ["Salary bands", "Grades"]
    outline = await read("confluence/acme/HR/2", section="No such section")
    assert outline.status_code == 200 and outline.json()["found"] is False
    invisible, absent = await read("confluence/acme/ENG/1"), await read("confluence/acme/ENG/404")
    assert invisible.status_code == absent.status_code == 404
    # The same sentence: only the id the caller itself named differs.
    assert invisible.json()["detail"].replace("ENG/1", "X") == absent.json()["detail"].replace("ENG/404", "X")
    index.fail_next(operation="read")
    down = await read("confluence/acme/HR/2")
    assert down.status_code == 502 and "not answering" in down.text


async def test_a_run_with_nobody_behind_it_reads_only_unrestricted_documents(
    client: AsyncClient, admin: str, project: dict[str, Any], index: FakeKnowledgeIndex
) -> None:
    await _connector()
    await _external(client)
    _stage(index)
    token = await _run(project, [{"slug": "wiki", "mode": "index"}], "schedule:nightly")
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}
    for path, status in (("sharepoint/s/d/3", 200), ("confluence/acme/ENG/1", 404)):
        answer = await client.post(
            "/api/v1/internal/runs/run-kb/knowledge/read",
            json={"knowledge_base": "wiki", "document_id": path},
            headers=headers,
        )
        assert answer.status_code == status, (path, answer.text)
    assert {call[2] for call in index.calls if call[0] == "read"} == {()}, "no principal was sent"


async def test_the_person_of_a_run_is_resolved_for_an_unrestricted_external_base_only(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.on_behalf import OnBehalf

    await _connector()
    await _external(client)
    await client.post(ORG, json={"slug": "plain", "name": "P"})
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        project_id = (await session.execute(select(Project.id))).scalar_one()
        wiki, plain = [
            (await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == slug))).scalar_one()
            for slug in ("wiki", "plain")
        ]
        on_behalf = OnBehalf(session, org.id, project_id, f"person:{ADMIN}")
        assert await on_behalf.refusal(plain, "billing-api") is None and on_behalf.email is None, (
            "built-in: unchanged"
        )
        assert await on_behalf.refusal(wiki, "billing-api") is None and on_behalf.email == ADMIN
        reader = await on_behalf.reader()
        assert reader.user is not None and reader.user.email == ADMIN
        nobody = OnBehalf(session, org.id, project_id, "schedule:nightly")
        assert await nobody.refusal(wiki, "billing-api") is None
        assert (await nobody.reader()).user is None


ADMIN = "admin@northwind.dev"


# ───────────────────────────── a conversation (Ask, the MCP door) ─────────────────────────────


async def test_a_conversation_searches_and_reads_an_external_base_for_its_person(
    client: AsyncClient, admin: str, index: FakeKnowledgeIndex
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.principals import Reader, reader_of_user
    from tranibor_api.services.conversation_knowledge import serve

    await _connector()
    await _external(client)
    _stage(index)
    async with session_scope(orgs="*") as session:
        wiki = [(await session.execute(select(KnowledgeBase))).scalar_one()]
        admin_user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        readers = {
            "alice": Reader(org_id=wiki[0].org_id, user=User(id="a", email=ALICE.upper(), display_name="A")),
            "bob": Reader(org_id=wiki[0].org_id, user=User(id="b", email=BOB, display_name="B")),
            "nobody": None,
            "admin": await reader_of_user(session, wiki[0].org_id, admin_user.id),
        }
        seen: dict[str, str] = {}
        for name, reader in readers.items():
            seen[name] = await serve(
                session, wiki, "knowledge_search", {"base": "wiki", "query": "zebra"}, None, None, reader
            )
        cited: list[dict[str, str]] = []
        read_visible = await serve(
            session,
            wiki,
            "knowledge_get",
            {"base": "wiki", "document_id": "confluence/acme/ENG/1"},
            cited,
            None,
            readers["alice"],
        )
        read_hidden = await serve(
            session,
            wiki,
            "knowledge_get",
            {"base": "wiki", "document_id": "confluence/acme/ENG/1"},
            None,
            None,
            readers["bob"],
        )
        read_absent = await serve(
            session,
            wiki,
            "knowledge_get",
            {"base": "wiki", "document_id": "confluence/acme/ENG/404"},
            None,
            None,
            readers["bob"],
        )
        index.fail_next(operation="search")
        degraded = await serve(
            session,
            wiki,
            "knowledge_search",
            {"base": "wiki", "query": "zebra"},
            None,
            None,
            readers["alice"],
        )
    assert "rollout of the zebra platform" in seen["alice"] and "salary bands" not in seen["alice"]
    assert "salary bands" in seen["bob"] and "rollout of the zebra platform" not in seen["bob"]
    for name in ("alice", "bob", "nobody", "admin"):
        assert "zebra holidays" in seen[name], "the document with no restriction is everyone's"
    assert (
        "rollout" not in seen["nobody"] and "salary" not in seen["nobody"] and "rollout" not in seen["admin"]
    )
    assert 'document_id="confluence/acme/ENG/1"' in seen["alice"] and "Migration plan" in seen["alice"]
    assert (
        "rollout of the zebra platform" in read_visible and cited[0]["document_id"] == "confluence/acme/ENG/1"
    )
    assert read_hidden == read_absent == "no such document in this knowledge base"
    assert "did not answer" in degraded and "does not prove the knowledge is silent" in degraded
    assert ("search", "kb", (f"user:{ALICE}",)) in index.calls, "the address is lowercased before it is sent"


@pytest.mark.usefixtures("synthetic_installation")
async def test_the_installation_of_an_assistant_serves_its_external_base_to_its_conversation(
    client: AsyncClient,
    admin: str,
    index: FakeKnowledgeIndex,
    upstream: Upstream,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    from .kits.conversation_bases import _bases, _tool_results
    from .kits.conversations import _open, _say

    ids = await _bases()
    await _connector()
    await _external(client)
    async with session_scope(orgs="*") as session:
        (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "wiki"))
        ).scalar_one().installation_id = ids["installation"]
    index.put(
        "kb", "p/mine", PLAN, acl=[f"user:{ADMIN}"], facets={"title": "Plan", "url": "https://acme.test/plan"}
    )
    index.put("kb", "p/theirs", SALARY, acl=[f"user:{BOB}"], facets={"title": "Salary"})
    await _agent(client)
    upstream.model.call("knowledge_search", {"base": "wiki", "query": "zebra"}).say("done")
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    assert (await _say(client, conversation, "what about zebras?")).status_code == 200
    (result,) = _tool_results(upstream)
    assert "rollout of the zebra platform" in result and "salary bands" not in result
    assert f"user:{ADMIN}" in {p for call in index.calls if call[0] == "search" for p in call[2] or ()}


# ───────────────────────────── a base scoped to containers scopes its reads too ─────────────────────────────


async def test_a_base_scoped_to_a_container_cannot_read_another_container_of_the_project(
    client: AsyncClient, admin: str, project: dict[str, Any], index: FakeKnowledgeIndex
) -> None:
    """The person may see the HR page (their ACL allows it); the base is scoped to ENG: no door to HR.
    The console has no read-by-path route for an external base: its door is the search, which the scope
    already narrowed (`test_the_sources_and_containers_of_the_base_narrow_the_search`)."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.principals import Reader
    from tranibor_api.services.conversation_knowledge import serve

    await _connector()
    await _external(client, index_config={"project": "kb", "containers": ["ENG"]})
    await _uid(client, BOB, org_role="viewer")
    index.put("kb", "confluence/acme/ENG/1", PLAN, acl=None, facets={"container": "ENG"})
    index.put("kb", "confluence/acme/HR/2", SALARY, acl=None, facets={"container": "HR"})
    # a run
    token = await _run(project, [{"slug": "wiki", "mode": "index"}], f"person:{BOB}")
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}
    statuses = {}
    for path in ("confluence/acme/ENG/1", "confluence/acme/HR/2"):
        answer = await client.post(
            "/api/v1/internal/runs/run-kb/knowledge/read",
            json={"knowledge_base": "wiki", "document_id": path},
            headers=headers,
        )
        statuses[path] = answer.status_code
    assert statuses == {"confluence/acme/ENG/1": 200, "confluence/acme/HR/2": 404}
    # a conversation
    async with session_scope(orgs="*") as session:
        wiki = [(await session.execute(select(KnowledgeBase))).scalar_one()]
        reader = Reader(org_id=wiki[0].org_id, user=User_(BOB))
        inside = await serve(
            session,
            wiki,
            "knowledge_get",
            {"base": "wiki", "document_id": "confluence/acme/ENG/1"},
            None,
            None,
            reader,
        )
        outside = await serve(
            session,
            wiki,
            "knowledge_get",
            {"base": "wiki", "document_id": "confluence/acme/HR/2"},
            None,
            None,
            reader,
        )
    assert "zebra platform" in inside
    assert outside == "no such document in this knowledge base"


def User_(email: str) -> Any:  # noqa: N802
    from tranibor_api.db.models import User

    return User(id="u-" + email, email=email, display_name=email)
