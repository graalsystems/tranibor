"""Knowledge sources (S33-04, ADR 0051): synced from SharePoint/OneDrive, a web site or git; a document
deleted at the source leaves the base and its index."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from . import knowledge_fixtures as fx
from .kits.knowledge_sources import sharepoint as _sharepoint
from .kits.knowledge_sources import sync as _sync

BASE = "/api/v1/orgs/northwind/knowledge"


async def _search(client: AsyncClient, query: str) -> set[str]:
    found = await client.post(f"{BASE}/framework/search", json={"query": query})
    assert found.status_code == 200, found.text
    return {hit["filename"] for hit in found.json()["hits"]}


async def _chunks_of(document_id: str) -> int:
    from sqlalchemy import func, select
    from tranibor_api.db.models import KnowledgeChunk
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return int(
            (
                await session.execute(select(func.count()).where(KnowledgeChunk.document_id == document_id))
            ).scalar_one()
        )


async def test_a_sharepoint_source_keeps_its_excluded_paths_and_refuses_bad_ones(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = await _sharepoint(client, monkeypatch)
    url = f"{BASE}/framework/sources/{source['id']}"
    kept = await client.patch(
        url,
        json={"config": {"site_id": "acme.sharepoint.com,1,2", "folder": "Policies", "exclude": ["/Z-*/*"]}},
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["config"]["exclude"] == ["/Z-*/*"]
    for bad in (["Z-*/*"], "/Z-*/*", ["/x"] * 51):
        refused = await client.patch(
            url, json={"config": {"site_id": "acme.sharepoint.com,1,2", "exclude": bad}}
        )
        assert refused.status_code == 422, (bad, refused.text)
        assert "exclude" in refused.text


async def test_a_document_deleted_at_the_source_leaves_the_index(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The acceptance of S33-04."""
    from tranibor_adapters.fakes.documents import fake_source

    source = await _sharepoint(client, monkeypatch)
    site = fake_source(source["id"])
    site.put("item-zoning", "zoning.pptx", fx.pptx([("Network zoning", "Every zone has its own firewall")]))
    site.put("item-tls", "encryption.md", b"# Encryption\n\n## In transit\n\nTLS 1.3 is required.\n")
    site.put("item-logo", "logo.png", b"\x89PNG")

    first = await _sync(source["id"])
    assert (first["added"], first["skipped"]) == (2, 1), first
    base = (await client.get(f"{BASE}/framework")).json()
    zoning = next(d for d in base["documents"] if d["filename"] == "zoning.pptx")
    assert zoning["status"] == "ready" and zoning["source_id"] == source["id"]
    assert await _search(client, "firewall zone") >= {"zoning.pptx"}
    assert await _chunks_of(zoning["id"]) > 0

    site.delete("item-zoning")
    second = await _sync(source["id"])
    assert second["deleted"] == 1, second
    assert "zoning.pptx" not in await _search(client, "firewall zone"), "gone from the index"
    assert await _chunks_of(zoning["id"]) == 0
    assert (await client.get(f"{BASE}/framework/documents/{zoning['id']}")).status_code == 404

    read = (await client.get(f"{BASE}/framework")).json()
    (state,) = read["sources"]
    assert state["status"] == "idle" and state["last_synced_at"] and state["document_count"] == 1
    assert state["last_summary"]["deleted"] == 1


async def test_a_sync_names_the_spreadsheets_it_cut(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S42-09e: `last_summary` says how many documents were cut and which sheets, like `skipped_reasons`."""
    from tranibor_adapters.fakes.documents import fake_source

    source = await _sharepoint(client, monkeypatch, mode="files")
    site = fake_source(source["id"])
    rows: list[list[object]] = [["id"]] + [[i] for i in range(2100)]
    site.put("item-big", "big.xlsx", fx.xlsx({"Big": rows}))
    site.put("item-notes", "notes.md", b"# Notes\n\nshort\n")
    done = await _sync(source["id"])
    assert (done["added"], done["truncated"]) == (2, 1), done
    assert done["truncated_reasons"] == [
        'big.xlsx: Sheet "Big": 101 more rows not shown (the first 2000 are kept)'
    ]
    (state,) = (await client.get(f"{BASE}/framework")).json()["sources"]
    assert state["last_summary"]["truncated"] == 1
    assert state["last_summary"]["truncated_reasons"] == done["truncated_reasons"]
    documents = (await client.get(f"{BASE}/framework")).json()["documents"]
    assert {d["filename"]: len(d["warnings"]) for d in documents} == {"big.xlsx": 1, "notes.md": 0}


async def test_a_sync_replayed_changes_nothing_twice(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0008: the cursor moves only once the changes are applied; replaying them is a no-op."""
    from tranibor_adapters.fakes.documents import fake_source
    from tranibor_api.db.models import KnowledgeSource
    from tranibor_api.db.session import session_scope

    source = await _sharepoint(client, monkeypatch, mode="files")
    site = fake_source(source["id"])
    site.put("a", "a.md", b"# A\n")
    await _sync(source["id"])
    async with session_scope() as session:
        row = await session.get(KnowledgeSource, source["id"])
        assert row is not None
        row.cursor = None  # as if the cursor had not been saved: the whole delta comes again
    fetched = len(site.fetched)
    again = await _sync(source["id"])
    assert (again["added"], again["updated"], again["unchanged"]) == (0, 0, 1)
    assert len(site.fetched) == fetched, "a version already stored is not fetched again"

    site.put("a", "a.md", b"# A, revised\n")
    changed = await _sync(source["id"])
    assert changed["updated"] == 1
    base = (await client.get(f"{BASE}/framework")).json()
    (document,) = base["documents"]
    read = (await client.get(f"{BASE}/framework/documents/{document['id']}")).json()
    assert read["markdown"].startswith("# A, revised")


async def test_a_failed_sync_says_why_and_keeps_its_cursor(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.documents.base import Changes
    from tranibor_api.db.models import KnowledgeSource
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.sync import sync_source

    source = await _sharepoint(client, monkeypatch, mode="files")

    class Broken:
        async def changes(self, cursor: Any) -> Changes:
            raise RuntimeError("graph unreachable")

        async def fetch(self, item: Any) -> bytes:
            raise AssertionError

    with pytest.raises(RuntimeError):
        await sync_source("northwind", source["id"], adapter=Broken())
    async with session_scope() as session:
        row = await session.get(KnowledgeSource, source["id"])
        assert row is not None
        assert (row.status, row.cursor) == ("failed", None)
        assert "graph unreachable" in (row.last_error or "")


async def test_a_full_listing_deletes_what_it_does_not_list_unless_a_page_was_unreadable() -> None:
    from types import SimpleNamespace

    from tranibor_adapters.documents.base import Changes, SourceItem
    from tranibor_api.knowledge.sync import _deleted

    known: dict[str, Any] = {"a": SimpleNamespace(), "b": SimpleNamespace()}
    listed = [SourceItem(ref="a", name="a.md", version="1")]
    assert await _deleted(Changes(items=listed, full=True), known) == {"b"}
    assert await _deleted(Changes(items=listed, full=True, unreadable=["c"]), known) == set()
    assert await _deleted(Changes(items=[], deleted=["b", "z"]), known) == {"b"}


async def test_an_unknown_source_kind_is_unavailable_not_faked(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from tranibor_api.knowledge.sync import SourceUnavailableError, open_source

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    from tranibor_adapters import registry

    monkeypatch.setattr(registry, "fakes_enabled", lambda: False)
    monkeypatch.setattr("tranibor_api.knowledge.sync.fakes_enabled", lambda: False)
    source = SimpleNamespace(kind="carrier-pigeon", config={}, connector=None, org_id="o", id="s")
    with pytest.raises(SourceUnavailableError, match="carrier-pigeon"):
        await open_source(None, source)  # type: ignore[arg-type]


async def test_the_loop_starts_with_the_source_and_syncs_on_demand(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, app: Any
) -> None:
    from tranibor_api.temporal import get_temporal

    source = await _sharepoint(client, monkeypatch, mode="files")
    temporal: Any = get_temporal()
    loop = f"knowledge-sync-{source['id']}"
    assert temporal.started[loop] == {"org": "northwind", "source_id": source["id"], "interval_seconds": 1800}
    assert (await client.post(f"{BASE}/framework/sources/{source['id']}/sync")).status_code == 202
    assert (loop, "sync_now", {}) in temporal.signals
    assert (await client.delete(f"{BASE}/framework/sources/{source['id']}")).status_code == 204
    assert (loop, "stop", {}) in temporal.signals
    assert (await client.get(f"{BASE}/framework")).json()["sources"] == []


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"kind": "web", "name": "w", "config": {"url": "http://docs.example.com/"}}, "https"),
        (
            {
                "kind": "git",
                "name": "g",
                "config": {"url": "https://git.test/r.git", "ref": "--upload-pack=x"},
            },
            "ref",
        ),
        ({"kind": "sharepoint", "name": "s", "config": {"site_id": "x"}}, "connector"),
        (
            {"kind": "sharepoint", "name": "s", "connector": "nope", "config": {"site_id": "x"}},
            "no `documents`",
        ),
    ],
)
async def test_a_source_is_refused_before_its_first_sync(
    client: AsyncClient, admin: str, body: dict[str, Any], reason: str
) -> None:
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    refused = await client.post(f"{BASE}/framework/sources", json=body)
    assert refused.status_code == 422, refused.text
    assert reason in refused.json()["detail"]


async def _declare(client: AsyncClient, name: str, kind: str, type_: str) -> None:
    created = await client.post(
        "/api/v1/orgs/northwind/connectors", json={"name": name, "kind": kind, "type": type_, "config": {}}
    )
    assert created.status_code == 201, created.text


async def _source_refused(client: AsyncClient, connector: str) -> str:
    refused = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "sharepoint", "name": "s", "connector": connector, "config": {"site_id": "x"}},
    )
    assert refused.status_code == 422, refused.text
    return str(refused.json()["detail"])


async def test_a_sharepoint_source_names_an_existing_documents_connector(
    client: AsyncClient, admin: str
) -> None:
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    # No connector at all: the message says who declares one.
    refused = await _source_refused(client, "Globex")
    assert "none: an org admin declares one in /connectors/installed" in refused
    # An `identity` connector of that name is named for what it is.
    await _declare(client, "globex", "identity", "fake")
    assert "`globex` is a identity/fake connector, not a documents one" in await _source_refused(
        client, "globex"
    )
    # A documents connector under another name: the message lists the ones that exist.
    await _declare(client, "wiki", "documents", "fake")
    assert "documents connectors here: wiki" in await _source_refused(client, "other")
    # Names are lowercase: the capitalised name is not found, and the message says what to type.
    await _declare(client, "sharepoint", "documents", "sharepoint")
    assert 'did you mean "sharepoint"?' in await _source_refused(client, "Sharepoint")


async def test_a_sharepoint_source_refuses_a_connector_of_another_type(
    client: AsyncClient, admin: str
) -> None:
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    await _declare(client, "wiki", "documents", "fake")
    reason = await _source_refused(client, "wiki")
    assert "`wiki` is a documents/fake connector: a sharepoint source needs sharepoint" in reason


async def test_a_sync_refuses_a_connector_of_another_type(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same check at sync time: a connector whose type changed after the source was declared."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeSource, OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.sync import SourceUnavailableError, open_source

    source = await _sharepoint(client, monkeypatch)
    async with session_scope() as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "sharepoint"))
        ).scalar_one()
        connector.type = "fake"
    async with session_scope() as session:
        row = await session.get(KnowledgeSource, source["id"])
        assert row is not None
        with pytest.raises(SourceUnavailableError, match="documents/fake connector"):
            await open_source(session, row)


async def test_web_and_git_sources_sync_through_their_fakes(client: AsyncClient, admin: str) -> None:
    from tranibor_adapters.fakes.documents import fake_source

    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    for body, name, content in (
        ({"kind": "web", "name": "Runbooks",
          "config": {"url": "https://docs.example.com/", "max_pages": 900}},
         "restart.html", b"<html><body><h1>Restart</h1></body></html>"),
        ({"kind": "git", "name": "Platform docs", "config": {"url": "https://git.example.com/p.git"}},
         "adr.md", b"# ADR\n"),
    ):  # fmt: skip
        created = await client.post(f"{BASE}/framework/sources", json=body)
        assert created.status_code == 201, created.text
        if body["kind"] == "web":
            assert created.json()["config"]["max_pages"] == 500, "capped"
        fake_source(created.json()["id"]).put(name, name, content)
        assert (await _sync(created.json()["id"]))["added"] == 1
    titles = {d["title"] for d in (await client.get(f"{BASE}/framework")).json()["documents"]}
    assert titles == {"Restart", "ADR"}


async def test_a_git_source_syncs_yaml_and_json_under_their_path(client: AsyncClient, admin: str) -> None:
    """S51-05: a `.yaml` from git is no longer skipped as an unsupported format; its path heads it."""
    from tranibor_adapters.fakes.documents import fake_source

    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    created = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "git", "name": "Platform", "config": {
            "url": "https://git.example.com/p.git", "paths": ["**/*.yaml", "**/*.json", "*.md"]}},
    )  # fmt: skip
    assert created.status_code == 201, created.text
    source = fake_source(created.json()["id"])
    source.put("deploy/values.yaml", "deploy-values.yaml", b"# replicas\nreplicas: 3\n")
    source.put("schemas/project.json", "schemas-project.json", b'{"type": "object"}\n')
    source.put("bin/tool.exe", "bin-tool.exe", b"MZ")
    summary = await _sync(created.json()["id"])
    assert summary["added"] == 2, summary
    assert summary["skipped_reasons"] == ["bin-tool.exe: format not converted"], summary
    documents = {d["filename"]: d for d in (await client.get(f"{BASE}/framework")).json()["documents"]}
    assert set(documents) == {"deploy-values.yaml", "schemas-project.json"}
    assert documents["deploy-values.yaml"]["title"] == "deploy/values.yaml"
    read = await client.get(f"{BASE}/framework/documents/{documents['deploy-values.yaml']['id']}")
    assert read.json()["markdown"] == "# deploy/values.yaml\n\n```yaml\n# replicas\nreplicas: 3\n```\n"


async def test_the_activity_skips_a_pass_that_is_not_due(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S39-19: a restarted worker or a `continue_as_new` pass must not sync off-schedule."""
    from datetime import UTC, datetime, timedelta

    from tranibor_adapters.fakes.documents import fake_source
    from tranibor_api.knowledge import refresh
    from tranibor_orchestrator.activities.knowledge import sync_knowledge_source

    now = [datetime(2026, 10, 16, 8, 0, tzinfo=UTC)]
    monkeypatch.setattr(refresh, "utcnow", lambda: now[0])
    await client.post(BASE, json={"slug": "framework", "name": "Framework", "serving_mode": "files"})
    created = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "git", "name": "Docs", "config": {"url": "https://git.example.com/p.git"}},
    )
    source_id = created.json()["id"]
    fake_source(source_id).put("a", "a.md", b"# A\n")
    payload = {"org": "northwind", "source_id": source_id}

    first = await sync_knowledge_source(payload)
    assert first["added"] == 1
    assert first["interval_seconds"] == 3600
    shown = (await client.get(f"{BASE}/framework")).json()["sources"][0]
    assert datetime.fromisoformat(shown["next_sync_at"]).replace(tzinfo=UTC) == now[0] + timedelta(minutes=60)

    fetched = len(fake_source(source_id).fetched)
    now[0] += timedelta(minutes=10)
    second = await sync_knowledge_source(payload)
    assert second == {"status": "not_due", "interval_seconds": 3000}
    assert len(fake_source(source_id).fetched) == fetched

    now[0] += timedelta(minutes=51)
    third = await sync_knowledge_source(payload)
    assert third["status"] == "synced"


async def _confluence(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, site: Any, **config: Any
) -> dict[str, Any]:
    """An `index` base, a `documents/confluence` connector, and a source on the fake site, with the
    real adapter (fakes off) talking to `FakeConfluence` through the module's transport seam."""
    from tranibor_adapters.documents import confluence

    monkeypatch.setenv("CONNECTOR_KB_CONFLUENCE_TOKEN", site.token)
    created = await client.post(
        BASE, json={"slug": "framework", "name": "Framework", "serving_mode": "index"}
    )
    assert created.status_code == 201, created.text
    declared = await client.post(
        "/api/v1/orgs/northwind/connectors",
        json={
            "name": "wiki",
            "kind": "documents",
            "type": "confluence",
            "config": {"base_url": "https://fake.atlassian.net", "email": site.email},
            "secret_refs": {"api_token": "env:CONNECTOR_KB_CONFLUENCE_TOKEN"},
        },
    )
    assert declared.status_code == 201, declared.text
    monkeypatch.delenv("TRANIBOR_FAKES")
    monkeypatch.setattr(confluence, "TRANSPORT", site.transport())
    source = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "confluence", "name": "Engineering wiki", "connector": "wiki", "config": config},
    )
    assert source.status_code == 201, source.text
    return dict(source.json())


async def test_a_confluence_page_tree_syncs_and_follows_the_source(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.confluence import FakeConfluence

    site = FakeConfluence()
    site.add_space("ENG")
    site.put_page("ENG", "100", "Handbook", "<p>how we work</p>")
    site.put_page("ENG", "101", "Deploy guide", "<h2>Rollout</h2><p>use argo rollouts</p>", parent="100")
    site.put_page("ENG", "102", "Runbook", "<p>restart the pod</p>", parent="101")
    site.put_page("ENG", "103", "Pager", "<p>call the oncall</p>", parent="100")
    site.put_page("ENG", "900", "Lunch", "<p>pasta</p>")
    source = await _confluence(client, monkeypatch, site, space_key="ENG", page_id="100")
    assert source["config"] == {
        "space_key": "ENG", "page_id": "100", "include_root": True, "include_attachments": False,
    }  # fmt: skip

    first = await _sync(source["id"])
    assert (first["added"], first["unchanged"]) == (4, 0), first
    documents = (await client.get(f"{BASE}/framework")).json()["documents"]
    assert len(documents) == 4
    deploy = next(d for d in documents if "deploy-guide" in d["filename"])
    assert deploy["status"] == "ready"
    assert deploy["source_url"] == "https://fake.atlassian.net/wiki/spaces/ENG/pages/101/Deploy+guide"
    assert "Lunch" not in {d["title"] for d in documents}

    site.requests.clear()
    site.put_page("ENG", "101", "Deploy guide", "<p>use flux and canaries</p>", parent="100")
    second = await _sync(source["id"])
    assert (second["updated"], second["unchanged"], second["deleted"]) == (1, 3, 0), second
    assert [site.fetched(pid) for pid in ("100", "101", "102", "103")] == [0, 1, 0, 0], "only the edited page"
    assert "deploy-guide-101.html" in await _search(client, "canaries")

    site.delete_page("102")
    site.restrict("103")
    third = await _sync(source["id"])
    assert third["deleted"] == 2, third
    assert {d["filename"] for d in (await client.get(f"{BASE}/framework")).json()["documents"]} == {
        "handbook-100.html", "deploy-guide-101.html",
    }  # fmt: skip


async def test_chosen_pages_without_their_sub_pages_sync_and_one_leaving_is_deleted(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S42-09d: `page_ids` + `descendants: false` mirror exactly those pages."""
    from tranibor_adapters.fakes.confluence import FakeConfluence
    from tranibor_adapters.http import rest

    monkeypatch.setattr(rest, "_backoff", lambda response, attempt: 0.0)
    site = FakeConfluence()
    site.add_space("ENG")
    site.put_page("ENG", "100", "Handbook", "<p>how we work</p>")
    site.put_page("ENG", "101", "Deploy guide", "<p>use argo rollouts</p>", parent="100")
    site.put_page("ENG", "103", "Pager", "<p>call the oncall</p>")
    source = await _confluence(
        client, monkeypatch, site, space_key="ENG", page_ids=["100", "103", "103"], descendants=False
    )
    assert source["config"] == {
        "space_key": "ENG", "page_ids": ["100", "103"], "descendants": False,
        "include_root": True, "include_attachments": False,
    }  # fmt: skip
    first = await _sync(source["id"])
    assert first["added"] == 2, first
    names = {d["filename"] for d in (await client.get(f"{BASE}/framework")).json()["documents"]}
    assert names == {"handbook-100.html", "pager-103.html"}, "the sub-page 101 was not asked for"
    site.restrict("103")
    with pytest.raises(
        Exception, match="103"
    ):  # a chosen page the account cannot read is refused, not skipped
        await _sync(source["id"])
    assert len((await client.get(f"{BASE}/framework")).json()["documents"]) == 2


async def test_a_listing_that_fails_deletes_nothing(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.confluence import FakeConfluence
    from tranibor_adapters.http import rest

    monkeypatch.setattr(rest, "_backoff", lambda response, attempt: 0.0)
    site = FakeConfluence()
    site.add_space("ENG")
    site.put_page("ENG", "100", "Handbook", "<p>how we work</p>")
    source = await _confluence(client, monkeypatch, site, space_key="ENG")
    assert (await _sync(source["id"]))["added"] == 1
    site.fail_next("/pages", 503, times=10)
    with pytest.raises(Exception, match="503"):
        await _sync(source["id"])
    assert len((await client.get(f"{BASE}/framework")).json()["documents"]) == 1


@pytest.mark.parametrize(
    ("config", "needle"),
    [
        ({}, "space_key"),
        ({"space_key": "eng lowercase"}, "space_key"),
        ({"space_key": "ENG", "page_id": "abc"}, "page_id"),
        ({"space_key": "ENG", "include_attachments": "yes"}, "include_attachments"),
        ({"space_key": "ENG", "labels": ["x"] * 21}, "labels"),
        ({"space_key": "ENG", "page_ids": ["1"] * 51}, "page_ids"),
        ({"space_key": "ENG", "page_ids": ["12", "ab"]}, "page_ids"),
        ({"space_key": "ENG", "page_ids": ["12"], "page_id": "13"}, "not both"),
        ({"space_key": "ENG", "page_id": "12", "descendants": "no"}, "descendants"),
        ({"space_key": "ENG", "page_id": "12", "descendants": False, "include_root": False}, "no page"),
    ],
)
async def test_a_confluence_source_is_refused_before_its_first_sync(
    client: AsyncClient, admin: str, config: dict[str, Any], needle: str
) -> None:
    await client.post(BASE, json={"slug": "framework", "name": "Framework", "serving_mode": "index"})
    declared = await client.post(
        "/api/v1/orgs/northwind/connectors",
        json={"name": "wiki", "kind": "documents", "type": "confluence",
              "config": {"base_url": "https://x.atlassian.net", "email": "a@b.c"},
              "secret_refs": {"api_token": "env:CONNECTOR_KB_CONFLUENCE_TOKEN"}},
    )  # fmt: skip
    assert declared.status_code == 201, declared.text
    refused = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "confluence", "name": "w", "connector": "wiki", "config": config},
    )
    assert refused.status_code == 422 and needle in refused.text, refused.text


async def test_a_confluence_source_refuses_a_connector_of_another_type(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sharepoint(client, monkeypatch)
    refused = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "confluence", "name": "w", "connector": "sharepoint", "config": {"space_key": "ENG"}},
    )
    assert refused.status_code == 422 and "documents/sharepoint" in refused.text, refused.text
    missing = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "confluence", "name": "w", "config": {"space_key": "ENG"}},
    )
    assert missing.status_code == 422 and "connector" in missing.text


async def test_the_confluence_connector_type_is_listed_with_its_secret_field(
    client: AsyncClient, admin: str
) -> None:
    types = {(t["kind"], t["type"]): t for t in (await client.get("/api/v1/connectors/types")).json()}
    spec = types[("documents", "confluence")]
    assert spec["secret_fields"] == ["api_token"] and spec["capabilities"] == ["documents"]
    assert set(spec["config_schema"]["required"]) == {"base_url", "email"}
    clear = await client.post(
        "/api/v1/orgs/northwind/connectors",
        json={"name": "w", "kind": "documents", "type": "confluence",
              "config": {"base_url": "https://x.atlassian.net", "email": "a@b.c", "api_token": "plain"}},
    )  # fmt: skip
    assert clear.status_code == 422


async def test_a_crawl_that_suddenly_lists_nothing_deletes_nothing(client: AsyncClient, admin: str) -> None:
    """The start redirects off the site: no page, and no mass deletion of what was indexed."""
    import httpx
    from tranibor_adapters.documents.web import WebCrawlSource

    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    created = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "web", "name": "Site", "config": {"url": "https://docs.example.com/"}},
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["id"]
    state = {"up": True}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="")
        if not state["up"]:
            return httpx.Response(301, headers={"location": "https://other.example.com/"})
        page = {"https://docs.example.com/": '<a href="a">a</a><a href="b">b</a>'}.get(url, f"<h1>{url}</h1>")
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]

    def crawl() -> WebCrawlSource:
        return WebCrawlSource(
            url="https://docs.example.com/", transport=httpx.MockTransport(handler), resolver=public
        )

    from tranibor_api.knowledge.sync import sync_source

    assert (await sync_source("northwind", source_id, adapter=crawl()))["added"] == 3
    state["up"] = False
    second = await sync_source("northwind", source_id, adapter=crawl())
    assert second["deleted"] == 0, second
    assert len((await client.get(f"{BASE}/framework")).json()["documents"]) == 3


async def test_a_web_source_starting_on_a_redirect_is_refused(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import respx
    from tranibor_adapters.documents import web

    monkeypatch.setenv("TRANIBOR_FAKES", "0")

    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr(web, "resolve", public)
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://www.example.test/").respond(301, headers={"location": "https://example.test/"})
        refused = await client.post(
            f"{BASE}/framework/sources",
            json={"kind": "web", "name": "w", "config": {"url": "https://www.example.test/"}},
        )
    assert refused.status_code == 422, refused.text
    assert "redirects to `https://example.test/`" in refused.json()["detail"]


async def test_a_web_source_keeps_its_exclusions_and_refuses_a_bad_one(
    client: AsyncClient, admin: str
) -> None:
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    url = {"url": "https://docs.example.com/"}
    ok = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "web", "name": "w", "config": {**url, "exclude": ["/es", "/es/*"]}},
    )
    assert ok.status_code == 201 and ok.json()["config"]["exclude"] == ["/es", "/es/*"]
    bad = await client.post(
        f"{BASE}/framework/sources", json={"kind": "web", "name": "x", "config": {**url, "exclude": ["es"]}}
    )
    assert bad.status_code == 422 and "exclude" in bad.json()["detail"]


async def _git_connector(client: AsyncClient, name: str = "globex-github") -> None:
    created = await client.post(
        "/api/v1/orgs/northwind/connectors",
        json={"name": name, "kind": "documents", "type": "git", "config": {"host": "github.com"},
              "secret_refs": {"token": "env:CONNECTOR_KB_GIT_TOKEN"}},
    )  # fmt: skip
    assert created.status_code == 201, created.text


async def test_a_git_source_names_a_git_connector_for_a_private_repository(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.documents import fake_source

    monkeypatch.setenv("CONNECTOR_KB_GIT_TOKEN", "t" + "ok-" + "x")

    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    await _git_connector(client)
    created = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "git", "name": "brand", "connector": "globex-github",
              "config": {"url": "https://github.com/acme/private.git"}},
    )  # fmt: skip
    assert created.status_code == 201, created.text
    assert created.json()["connector"] == "globex-github"
    fake_source(created.json()["id"]).put("brand.md", "brand.md", b"# Brand\n")
    assert (await _sync(created.json()["id"]))["added"] == 1, "through the connector, here its fake"


async def test_a_git_source_refuses_another_kind_of_connector_and_still_works_without_one(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sharepoint(client, monkeypatch)
    refused = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "git", "name": "g", "connector": "sharepoint",
              "config": {"url": "https://github.com/acme/private.git"}},
    )  # fmt: skip
    assert refused.status_code == 422 and "a git source needs git" in refused.json()["detail"]
    missing = await client.post(
        f"{BASE}/framework/sources",
        json={
            "kind": "git",
            "name": "g",
            "connector": "nope",
            "config": {"url": "https://github.com/a/b.git"},
        },
    )
    assert missing.status_code == 422 and "no `documents` connector" in missing.json()["detail"]
    public = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "git", "name": "pub", "config": {"url": "https://github.com/a/public.git"}},
    )
    assert public.status_code == 201 and public.json()["connector"] is None


async def test_a_web_source_with_linked_documents_stores_the_pdf_converted(
    client: AsyncClient, admin: str
) -> None:
    """S42-09b: a PDF the crawl lists goes through the same pipeline as an upload (fakes: no network)."""
    from tranibor_adapters.fakes.documents import fake_source
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope

    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    created = await client.post(
        f"{BASE}/framework/sources",
        json={
            "kind": "web",
            "name": "Offer",
            "config": {"url": "https://docs.example.com/offer", "max_depth": 1, "include_documents": True},
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["config"]["include_documents"] is True
    fake_source(created.json()["id"]).put("deck", "deck.pdf", fx.pdf(["Group revenue grew twelve percent"]))
    assert (await _sync(created.json()["id"]))["added"] == 1
    document = (await client.get(f"{BASE}/framework")).json()["documents"][0]
    assert document["filename"] == "deck.pdf" and document["status"] == "ready"
    async with session_scope() as session:
        row = await session.get(KnowledgeDocument, document["id"])
        assert row is not None and row.mime == "application/pdf"


async def test_a_web_source_config_accepts_one_page_and_refuses_a_bad_flag(
    client: AsyncClient, admin: str
) -> None:
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    one = await client.post(
        f"{BASE}/framework/sources",
        json={
            "kind": "web",
            "name": "One",
            "config": {"url": "https://docs.example.com/a", "max_depth": 0, "max_pages": 1},
        },
    )
    assert one.status_code == 201, one.text
    assert one.json()["config"] == {"url": "https://docs.example.com/a", "max_depth": 0, "max_pages": 1}
    bad = await client.post(
        f"{BASE}/framework/sources",
        json={
            "kind": "web",
            "name": "x",
            "config": {"url": "https://docs.example.com/", "include_documents": "yes"},
        },
    )
    assert bad.status_code == 422 and "include_documents" in bad.json()["detail"]


async def _web_connector(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, host: str = "intranet.example.com"
) -> None:
    monkeypatch.setenv("CONNECTOR_KB_WEB_TOKEN", "t" + "0k")
    created = await client.post(
        "/api/v1/orgs/northwind/connectors",
        json={"name": "intranet", "kind": "documents", "type": "web",
              "config": {"host": host, "auth": "bearer"},
              "secret_refs": {"secret": "env:CONNECTOR_KB_WEB_TOKEN"}},
    )  # fmt: skip
    assert created.status_code == 201, created.text


async def test_a_web_source_behind_a_login_names_a_web_connector_pinned_to_its_host(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S47-48: the credential lives in a `documents/web` connector; the source keeps plain headers only."""
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    await _web_connector(client, monkeypatch)
    created = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "web", "name": "Intranet", "connector": "intranet",
              "config": {"url": "https://intranet.example.com/docs/", "headers": {"Accept-Language": "fr"}}},
    )  # fmt: skip
    assert created.status_code == 201, created.text
    assert created.json()["connector"] == "intranet"
    assert created.json()["config"]["headers"] == {"Accept-Language": "fr"}
    elsewhere = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "web", "name": "Other", "connector": "intranet",
              "config": {"url": "https://other.example.com/"}},
    )  # fmt: skip
    assert elsewhere.status_code == 422 and "never sent to another host" in elsewhere.json()["detail"]
    in_clear = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "web", "name": "Leaky",
              "config": {"url": "https://docs.example.com/", "headers": {"Authorization": "Bearer x"}}},
    )  # fmt: skip
    assert in_clear.status_code == 422 and "looks like a credential" in in_clear.json()["detail"]
    missing = await client.post(
        f"{BASE}/framework/sources",
        json={
            "kind": "web",
            "name": "Bad",
            "connector": "nope",
            "config": {"url": "https://docs.example.com/"},
        },
    )
    assert missing.status_code == 422 and "no `documents` connector" in missing.json()["detail"]


async def test_a_web_source_behind_a_login_is_checked_and_crawled_with_the_connector_credential(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import respx
    from tranibor_adapters.documents import web
    from tranibor_api.db.models import KnowledgeSource
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.sync import open_source

    monkeypatch.setenv("TRANIBOR_FAKES", "0")

    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr(web, "resolve", public)
    await client.post(BASE, json={"slug": "framework", "name": "Framework"})
    await _web_connector(client, monkeypatch)
    url = "https://intranet.example.com/docs/"
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url)
        # Anonymous, the site sends its login page; with the token, its documentation.
        route.side_effect = lambda request: (
            httpx.Response(200, text="docs")
            if request.headers.get("authorization") == "Bearer t0k"
            else httpx.Response(302, headers={"location": "https://login.example.com/"})
        )
        anonymous = await client.post(
            f"{BASE}/framework/sources", json={"kind": "web", "name": "a", "config": {"url": url}}
        )
        signed_in = await client.post(
            f"{BASE}/framework/sources",
            json={"kind": "web", "name": "b", "connector": "intranet", "config": {"url": url}},
        )
    assert anonymous.status_code == 422 and "redirects to" in anonymous.json()["detail"]
    assert signed_in.status_code == 201, signed_in.text
    async with session_scope() as session:
        row = await session.get(KnowledgeSource, signed_in.json()["id"])
        assert row is not None
        crawl = await open_source(session, row)
    assert isinstance(crawl, web.WebCrawlSource)
    assert crawl._http.headers["authorization"] == "Bearer t0k"
    await crawl.aclose()


async def _documents(client: AsyncClient) -> dict[str, str]:
    """The base's documents, file name to id."""
    return {d["filename"]: d["id"] for d in (await client.get(f"{BASE}/framework")).json()["documents"]}


async def test_a_file_overwritten_with_another_files_bytes_serves_no_old_text(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S88-16, the review's reproduction: `policy.md` said 30 days, then was overwritten with the bytes of
    `policy-final.md` (90 days). It was skipped as a twin and the cursor moved on, so "30 days" was served
    for good. Its document now leaves the base, said in the summary; the 90 days stay, once."""
    from tranibor_adapters.fakes.documents import fake_source

    source = await _sharepoint(client, monkeypatch)
    site = fake_source(source["id"])
    final = b"# Retention policy\n\nLogs are kept for a retention of 90 days.\n"
    site.put("item-policy", "policy.md", b"# Retention policy\n\nLogs are kept for a retention of 30 days.\n")
    site.put("item-final", "policy-final.md", final)
    first = await _sync(source["id"])
    assert first["added"] == 2, first
    stale_id = (await _documents(client))["policy.md"]
    assert "policy.md" in await _search(client, "retention 30 days")

    site.put("item-policy", "policy.md", final)
    second = await _sync(source["id"])
    assert (second["removed_as_duplicate"], second["skipped"], second["updated"]) == (1, 0, 0), second
    assert second["removed_reasons"] == ["policy.md: same content as `policy-final.md`, removed"]
    assert sorted(await _documents(client)) == ["policy-final.md"]
    assert await _chunks_of(stale_id) == 0
    found = await client.post(f"{BASE}/framework/search", json={"query": "retention 30 days"})
    assert not [hit for hit in found.json()["hits"] if "30 days" in hit["excerpt"]], found.json()

    again = await _sync(source["id"])
    assert (again["removed_as_duplicate"], again["added"], again["updated"]) == (0, 0, 0), again
    assert sorted(await _documents(client)) == ["policy-final.md"]


async def test_two_files_that_swap_their_bytes_both_keep_them(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S88-16: a twin is decided once every item of the pass is applied, so two documents that swap their
    contents (or one taking the bytes another left in the same pass) are both rewritten, keeping their ids."""
    from tranibor_adapters.fakes.documents import fake_source

    source = await _sharepoint(client, monkeypatch, mode="files")
    site = fake_source(source["id"])
    one, two = b"# Alpha\n\nfirst text\n", b"# Beta\n\nsecond text\n"
    site.put("a", "a.md", one)
    site.put("b", "b.md", two)
    await _sync(source["id"])
    ids = await _documents(client)

    site.put("a", "a.md", two)
    site.put("b", "b.md", one)
    swapped = await _sync(source["id"])
    assert (swapped["updated"], swapped["removed_as_duplicate"], swapped["skipped"]) == (2, 0, 0), swapped
    assert await _documents(client) == ids
    for filename, text in (("a.md", "second text"), ("b.md", "first text")):
        read = (await client.get(f"{BASE}/framework/documents/{ids[filename]}")).json()
        assert text in read["markdown"], (filename, read["markdown"])


async def test_an_item_unreadable_once_is_fetched_at_the_next_sync(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S88-16: a delta lists a change once. An item that could not be read then is kept with the cursor
    and fetched again at the next pass, which a delta that no longer lists it would never do."""
    from tranibor_adapters.fakes.documents import fake_source
    from tranibor_api.db.models import KnowledgeSource
    from tranibor_api.db.session import session_scope

    source = await _sharepoint(client, monkeypatch, mode="files")
    site = fake_source(source["id"])
    site.put("a", "a.md", b"# A\n\nversion one\n")
    await _sync(source["id"])
    site.put("a", "a.md", b"# A\n\nversion two\n")
    site.unreadable.add("a")
    locked = await _sync(source["id"])
    assert (locked["skipped"], locked["retry_pending"]) == (1, 1), locked
    assert locked["skipped_reasons"] == ["a.md: unreadable: a.md: locked"]
    async with session_scope() as session:
        row = await session.get(KnowledgeSource, source["id"])
        assert row is not None and row.cursor is not None
        assert [entry["ref"] for entry in row.cursor["_retry"]] == ["a"]

    site.unreadable.clear()
    read = await _sync(source["id"])
    assert (read["updated"], read["retry_pending"]) == (1, 0), read
    (document_id,) = (await _documents(client)).values()
    body = (await client.get(f"{BASE}/framework/documents/{document_id}")).json()
    assert "version two" in body["markdown"]
    fetched = len(site.fetched)
    assert (await _sync(source["id"]))["updated"] == 0
    assert len(site.fetched) == fetched, "nothing is left to fetch again"


async def test_a_file_left_out_is_still_said_after_a_sync_that_does_not_list_it(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S88-31: a file over the ceiling is in the summary of one pass; a delta does not list it again, so
    the health report would forget that the base misses it."""
    from tranibor_adapters.fakes.documents import fake_source
    from tranibor_api.config import get_settings

    async def said() -> list[tuple[str, str]]:
        report = (await client.get(f"{BASE}/framework/health")).json()
        (line,) = [line for line in report["lines"] if line["key"] == "left_out"]
        assert line["level"] == "blocking" and line["count"] == len(line["items"])
        return [(item["name"], item["error"]) for item in line["items"]]

    source = await _sharepoint(client, monkeypatch, mode="files")
    site = fake_source(source["id"])
    monkeypatch.setattr(get_settings(), "knowledge_max_upload_mib", 1)
    site.put("deck", "deck.md", b"# Deck\n" + b"x" * (1024 * 1024))
    site.put("logo", "logo.png", b"png")
    site.put("a", "a.md", b"# A\n\nshort\n")
    first = await _sync(source["id"])
    assert (first["added"], first["skipped"]) == (1, 2), first
    ((name, reason),) = await said()  # an image is not a missing document
    assert name == "deck.md" and "at most 1 MiB" in reason

    quiet = await _sync(source["id"])
    assert quiet["skipped"] == 0, "the delta no longer lists it"
    assert [name for name, _ in await said()] == ["deck.md"]

    site.put("deck", "deck.md", b"# Deck\n\nshorter\n")
    assert (await _sync(source["id"]))["added"] == 1
    assert await said() == []


async def test_the_files_left_out_follow_the_source_and_stay_out_of_the_adapter() -> None:
    from tranibor_adapters.documents.base import Changes, SourceItem
    from tranibor_api.knowledge.sync import _with_left_out, adapter_cursor, left_out

    before = [{"ref": "a", "name": "a.md", "reason": "too large", "url": None}]
    cursor = {"clock": 4, "_left_out": before}
    assert adapter_cursor(cursor) == {"clock": 4}
    assert left_out(cursor) == before and left_out(None) == []
    a = SourceItem(ref="a", name="a.md", version="5")

    def kept(changes: Changes, applied: list[SourceItem]) -> list[str]:
        return [e["ref"] for e in left_out(_with_left_out({"clock": 5}, before, [], changes, applied))]

    assert kept(Changes(), []) == ["a"]
    assert kept(Changes(items=[a]), [a]) == [], "read again"
    assert kept(Changes(deleted=["a"]), []) == [], "deleted at the source"
    assert kept(Changes(full=True), []) == [], "absent from a complete listing"
    assert kept(Changes(full=True, unreadable=["x"]), []) == ["a"], "a listing with a hole proves nothing"
    assert _with_left_out({"clock": 5}, [], [], Changes(), []) == {"clock": 5}


async def test_the_retry_list_stays_out_of_the_adapter_and_follows_the_source() -> None:
    """S88-16: the adapter reads its own cursor; a pending item the source has since listed, deleted, or
    left out of a complete listing is not fetched from the old entry."""
    from tranibor_adapters.documents.base import Changes, SourceItem
    from tranibor_api.knowledge.sync import _to_apply, adapter_cursor, retry_items

    cursor = {"clock": 4, "_retry": [{"ref": "a", "name": "a.md", "version": "3", "url": None, "size": 9}]}
    assert adapter_cursor(cursor) == {"clock": 4}
    assert adapter_cursor({"_retry": []}) is None
    pending = retry_items(cursor)
    assert pending == [SourceItem(ref="a", name="a.md", version="3", size=9)]
    fresh = SourceItem(ref="a", name="a.md", version="5")
    assert _to_apply(Changes(), pending) == pending
    assert _to_apply(Changes(items=[fresh]), pending) == [fresh]
    assert _to_apply(Changes(deleted=["a"]), pending) == []
    assert _to_apply(Changes(full=True), pending) == []
    assert _to_apply(Changes(full=True, unreadable=["x"]), pending) == pending


async def test_two_rows_sharing_a_digest_do_not_fail_the_twin_lookup() -> None:
    """S88-16: the base's unique (base, digest) constraint keeps one row per digest; were it ever missing
    (a schema that drifted), the twin lookup still answers one name instead of failing the whole sync."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from tranibor_api.knowledge.sync import _twin

    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.execute(
            text("CREATE TABLE knowledge_documents (id, knowledge_base_id, digest, filename)")
        )
        await connection.execute(
            text(
                "INSERT INTO knowledge_documents VALUES ('1', 'kb', 'sha256:x', 'b.md'), "
                "('2', 'kb', 'sha256:x', 'a.md'), ('3', 'other', 'sha256:y', 'c.md')"
            )
        )
    base: Any = type("Base", (), {"id": "kb"})()
    async with AsyncSession(engine) as session:
        assert await _twin(session, base, "sha256:x") == "a.md"
        assert await _twin(session, base, "sha256:y") is None
    await engine.dispose()


async def test_a_base_refuses_two_documents_of_one_digest(client: AsyncClient, admin: str) -> None:
    """S88-16: why a stale twin is removed rather than rewritten with the other's bytes: a base holds one
    document per digest (ADR 0051), and such a rewrite would break the constraint and fail the sync."""
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument
    from tranibor_api.db.session import session_scope

    created = await client.post(
        BASE, json={"slug": "framework", "name": "Framework", "serving_mode": "files"}
    )
    assert created.status_code == 201, created.text
    with pytest.raises(IntegrityError):
        async with session_scope() as session:
            base = (
                await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "framework"))
            ).scalar_one()
            for name in ("a.md", "b.md"):
                session.add(
                    KnowledgeDocument(
                        org_id=base.org_id,
                        knowledge_base_id=base.id,
                        filename=name,
                        title=name,
                        mime="text/markdown",
                        size_bytes=1,
                        digest="sha256:same",
                    )
                )
            await session.flush()
