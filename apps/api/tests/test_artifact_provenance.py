# SPDX-License-Identifier: Apache-2.0
"""A revision records what it was made from, and whether it is restricted (S95-05, ADR 0295 §10).

`write_artifact` and `edit_artifact` snapshot, on the revision they write, the references of what the
discussion had read by then: a knowledge document, a connector's operation, a file of the discussion, an
image, the web. Never their content: each source of these tests holds a marker word, and none is found in what
is stored. A revision written after a restricted read (ADR 0114) is `restricted`; the one written before is
not, and stays so. The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`).
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

from .kits.ask_sources import SUPPLIER, _open_to_ask, _told
from .kits.conversations import ME, _record
from .kits.discussion_files import BUDGET, upload
from .kits.discussion_images import image, vision
from .kits.discussion_images import upload as upload_image
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.user_exchange import _declare, _sign_in_sealed, idp, source  # noqa: F401
from .kits.web_in_conversation import (  # noqa: F401
    PAGE,
    PAGE_HOST,
    _ceiling,
    _search_connector,
    backend,
    pages,
)
from .test_agent_sessions import Upstream, _policy, upstream  # noqa: F401

API = "/api/v1"
#: One word per source, found nowhere in what a revision records.
IN_THE_BASE, IN_THE_RESTRICTED_BASE = "MARMOSETYAK", "NARWHALGECKO"
IN_THE_FILE, IN_THE_ANSWER, IN_THE_ARGUMENT, IN_THE_QUESTION = (
    "ZEBRAQUOKKA",
    "OSTRICHLLAMA",
    "IBEXPUFFIN",
    "TAPIRHERON",
)
IN_THE_PAGE = "OKAPIWOMBAT"
MARKERS = (
    IN_THE_BASE,
    IN_THE_RESTRICTED_BASE,
    IN_THE_FILE,
    IN_THE_ANSWER,
    IN_THE_ARGUMENT,
    IN_THE_QUESTION,
    IN_THE_PAGE,
)
NOTE = {"name": "Note", "layout": "document", "content": "# Note\n\nFirst.\n"}
EDIT = {"name": "Note", "old": "First.", "new": "Second."}
NOTHING_READ = {"sources": [], "truncated": False, "tainted": False}


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


async def _base(session: Any, org_id: str, slug: str, text: str, **fields: Any) -> dict[str, str]:
    """A base of the organisation with one ready document, its title the slug in capitals."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument

    base = KnowledgeBase(org_id=org_id, slug=slug, name=slug, scope="org", serving_mode="index", **fields)
    session.add(base)
    await session.flush()
    document = KnowledgeDocument(
        org_id=org_id,
        knowledge_base_id=base.id,
        filename=f"{slug}.md",
        title=slug.upper(),
        mime="text/markdown",
        size_bytes=1,
        digest=f"sha256:{slug}",
        markdown=text,
        status="ready",
        source_version="v1",
    )
    session.add(document)
    await session.flush()
    return {"base": base.id, "document": document.id}


async def _bases(*only: str) -> dict[str, str]:
    """An open base and a restricted one, each with one indexed document; their document ids by slug.

    `only` makes the named ones alone: a search that names no base reads every base the person reaches, and on
    PostgreSQL its vector half returns a passage whatever the words (a test that must not read the restricted
    base does not make it)."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        made = {}
        if not only or "open-a" in only:
            made["open-a"] = await _base(
                session, org_id, "open-a", f"Rates stay flat this quarter {IN_THE_BASE}."
            )
        if not only or "board-notes" in only:
            made["board-notes"] = await _base(
                session,
                org_id,
                "board-notes",
                f"Rates and the confidential merger {IN_THE_RESTRICTED_BASE}.",
                restricted=True,
            )
    for ids in made.values():
        await index_document("northwind", ids["document"])
    return {slug: ids["document"] for slug, ids in made.items()}


async def _open(client: AsyncClient) -> str:
    opened = await client.post(ME, json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"
    return str(opened.json()["id"])


async def _turn(
    client: AsyncClient,
    upstream: Upstream,
    conversation: str,
    *calls: tuple[str, dict[str, Any]],
    files: list[str] | None = None,
) -> list[str]:
    """One turn: the model makes `calls`, then answers; what each call told it."""
    script = upstream.model
    for tool, arguments in calls:
        script = script.call(tool, arguments)
    script.say(f"Done after {len(calls)} calls.")
    body: dict[str, Any] = {"input": "Go"}
    if files is not None:
        body["files"] = files
    said = await client.post(f"{ME}/{conversation}/messages", json=body)
    assert said.status_code == 200, said.text
    return _told(upstream)[-len(calls) :] if calls else []


async def _artifact(client: AsyncClient, conversation: str) -> str:
    listed = await client.get(f"{API}/me/artifacts", params={"conversation": conversation})
    assert listed.status_code == 200, listed.text
    (head,) = listed.json()["items"]
    return str(head["id"])


async def _version(client: AsyncClient, artifact: str, version: int) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}/versions/{version}")
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _rows(artifact: str) -> list[tuple[int, Any, bool]]:
    """Every revision of the artifact as the database holds it: version, provenance, restricted."""
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(ArtifactRecord.version, ArtifactRecord.provenance, ArtifactRecord.restricted)
            .where(ArtifactRecord.head_id == artifact)
            .order_by(ArtifactRecord.version)
        )
        return [(version, provenance, restricted) for version, provenance, restricted in found.tuples()]


def _named(provenance: dict[str, Any]) -> list[tuple[str, dict[str, str], str, bool]]:
    return [(s["kind"], s["ref"], s["label"], s["restricted"]) for s in provenance["sources"]]


# ───────────────────────── references, never content ─────────────────────────


async def test_a_revision_names_the_knowledge_the_connector_and_the_file_it_followed_and_no_content(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    source.answers["suivi_commande"] = f"The order ships on {IN_THE_ANSWER} day."
    documents = await _bases("open-a")
    conversation = await _open(client)
    (file,) = (await upload(client, conversation, "plan.md", BUDGET)).json()["items"]

    searched, called, read, wrote = await _turn(
        client,
        upstream,
        conversation,
        ("knowledge_search", {"base": "open-a", "query": "rates"}),
        (f"{SUPPLIER}__suivi_commande", {"numero": IN_THE_ARGUMENT}),
        ("knowledge_search", {"query": f"{IN_THE_FILE} launch budget"}),
        ("write_artifact", NOTE),
    )
    # the three sources were really read: the model was given the content of each
    assert IN_THE_BASE in searched and IN_THE_ANSWER in called and IN_THE_FILE in read, (
        searched,
        called,
        read,
    )
    assert wrote.startswith("Wrote `Note`, version 1."), wrote

    artifact = await _artifact(client, conversation)
    revision = await _version(client, artifact, 1)
    assert _named(revision["provenance"]) == [
        ("knowledge", {"base": "open-a", "document": documents["open-a"], "version": "v1"}, "OPEN-A", False),
        (
            "connector",
            {"connector": SUPPLIER, "operation": "suivi_commande"},
            f"{SUPPLIER} · suivi_commande",
            False,
        ),
        ("file", {"file": file["id"]}, "Launch plan", False),
    ]
    assert revision["provenance"]["truncated"] is False
    assert revision["provenance"]["tainted"] is True, "a file of the person's was read (ADR 0238 §5)"
    assert revision["restricted"] is False, "a file read marks the discussion, it is not a restricted read"

    ((version, stored, restricted),) = await _rows(artifact)
    assert (version, restricted) == (1, False) and stored == revision["provenance"] | {
        "sources": [{k: v for k, v in s.items() if v is not None} for s in revision["provenance"]["sources"]]
    }
    listed = (await client.get(f"{API}/artifacts/{artifact}")).json()
    for held in (json.dumps(stored), json.dumps(revision), json.dumps(listed)):
        for marker in MARKERS:
            assert marker not in held, f"{marker}: a reference, never the content"
        assert "discussion-files-" not in held, "a file is never named by its base (ADR 0237)"
        assert "rates" not in held.lower(), "nor what was asked of a source"
    assert listed["versions"]["items"][0]["provenance"] == revision["provenance"]


async def test_a_revision_written_before_anything_was_read_names_nothing(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation = await _open(client)
    await _turn(client, upstream, conversation, ("write_artifact", NOTE))
    artifact = await _artifact(client, conversation)
    revision = await _version(client, artifact, 1)
    assert revision["provenance"] == NOTHING_READ and revision["restricted"] is False
    assert await _rows(artifact) == [(1, NOTHING_READ, False)]


async def test_a_source_read_twice_is_named_once_and_a_call_that_read_nothing_is_not_named(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """The same document and the same operation, twice each: once each. A base that does not exist returned
    no document; a connector the person has no account on was not read (its step failed)."""
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    documents = await _bases()
    conversation = await _open(client)
    twice = [
        ("knowledge_search", {"base": "open-a", "query": "rates"}),
        (f"{SUPPLIER}__suivi_commande", {"numero": "42"}),
    ]
    await _turn(
        client,
        upstream,
        conversation,
        *twice,
        *twice,
        ("knowledge_search", {"base": "nope", "query": "rates"}),
        ("write_artifact", NOTE),
    )
    revision = await _version(client, await _artifact(client, conversation), 1)
    assert [(kind, ref) for kind, ref, _, _ in _named(revision["provenance"])] == [
        ("knowledge", {"base": "open-a", "document": documents["open-a"], "version": "v1"}),
        ("connector", {"connector": SUPPLIER, "operation": "suivi_commande"}),
    ]
    assert revision["provenance"]["tainted"] is False and revision["restricted"] is False


def test_a_connectors_step_is_taken_apart_as_it_was_put_together() -> None:
    from tranibor_api.services.conversation_steps import CONNECTOR_READ, connector_read_of, connector_titles

    (title,) = connector_titles(["finance__get_unpaid_invoices"]).values()
    done = {"label_key": CONNECTOR_READ, "params": {"what": title}, "state": "done"}
    assert connector_read_of(done) == ("finance", "get_unpaid_invoices")
    assert connector_read_of({**done, "state": "failed"}) is None, "the account was not connected"
    assert connector_read_of({**done, "label_key": "ask.step.knowledge_search.done"}) is None
    assert connector_read_of({**done, "params": {"what": "the documents"}}) is None
    assert connector_read_of({"label_key": CONNECTOR_READ, "state": "done"}) is None
    # The name the organisation gave its connector (ADR 0292) is the one recorded, whatever it holds.
    (shown,) = connector_titles(["finance__pay"], {"finance": "Ledger · Paris"}).values()
    assert connector_read_of({**done, "params": {"what": shown}}) == ("Ledger · Paris", "pay")


# ───────────────────────── restricted, from one version on ─────────────────────────


async def test_a_revision_written_after_a_restricted_read_is_restricted_and_the_earlier_one_is_not(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    documents = await _bases()
    conversation = await _open(client)
    await _turn(
        client,
        upstream,
        conversation,
        ("knowledge_search", {"base": "open-a", "query": "rates"}),
        ("write_artifact", NOTE),
    )
    artifact = await _artifact(client, conversation)
    first = await _version(client, artifact, 1)
    assert first["restricted"] is False and first["provenance"]["tainted"] is False
    listed = (await client.get(f"{API}/me/artifacts")).json()["items"]
    assert [(a["version"], a["restricted"]) for a in listed] == [(1, False)]
    before = await _rows(artifact)

    (read, edited) = await _turn(
        client,
        upstream,
        conversation,
        ("knowledge_search", {"base": "board-notes", "query": "merger"}),
        ("edit_artifact", EDIT),
    )
    assert IN_THE_RESTRICTED_BASE in read and edited.startswith("Edited `Note`, now version 2."), edited
    second = await _version(client, artifact, 2)
    assert second["restricted"] is True
    assert _named(second["provenance"]) == [
        ("knowledge", {"base": "open-a", "document": documents["open-a"], "version": "v1"}, "OPEN-A", False),
        (
            "knowledge",
            {"base": "board-notes", "document": documents["board-notes"], "version": "v1"},
            "BOARD-NOTES",
            True,
        ),
    ]
    assert second["provenance"]["tainted"] is True

    # the earlier revision is what it was: a row never changes
    assert await _version(client, artifact, 1) == first
    after = await _rows(artifact)
    assert after[0] == before[0] and (after[1][0], after[1][2]) == (2, True)
    # the head says what its latest revision is, and each answer what the version it wrote is
    shown = (await client.get(f"{API}/me/artifacts")).json()["items"]
    assert [(a["version"], a["restricted"]) for a in shown] == [(2, True)]
    detail = (await client.get(f"{API}/artifacts/{artifact}")).json()
    assert detail["restricted"] is True
    assert [(v["version"], v["restricted"]) for v in detail["versions"]["items"]] == [(2, True), (1, False)]
    answers = [
        m for m in (await client.get(f"{ME}/{conversation}")).json()["messages"] if m["role"] == "assistant"
    ]
    assert [[(a["version"], a["restricted"]) for a in m["artifacts"]] for m in answers] == [
        [(1, False)],
        [(2, True)],
    ]
    for held in (json.dumps(after), json.dumps(second)):
        assert IN_THE_RESTRICTED_BASE not in held and IN_THE_BASE not in held


async def test_the_same_content_written_again_keeps_the_snapshot_it_was_first_written_with(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    await _bases()
    conversation = await _open(client)
    await _turn(client, upstream, conversation, ("write_artifact", NOTE))
    artifact = await _artifact(client, conversation)
    before = await _rows(artifact)
    (_, again) = await _turn(
        client,
        upstream,
        conversation,
        ("knowledge_search", {"base": "board-notes", "query": "merger"}),
        ("write_artifact", NOTE),
    )
    assert again.startswith("Wrote `Note`, version 1."), again
    assert await _rows(artifact) == before == [(1, NOTHING_READ, False)]
    (_, answer) = [
        m for m in (await client.get(f"{ME}/{conversation}")).json()["messages"] if m["role"] == "assistant"
    ]
    assert [(a["version"], a["restricted"]) for a in answer["artifacts"]] == [(1, False)], (
        "the answer shows the version it is, not what the discussion has become"
    )


async def test_a_restricted_read_made_after_a_file_is_still_one(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """The discussion's mark names its first reason only (`tainted_by`). A file read first, then a restricted
    passage: the revision is restricted, and stays so when the base's restriction is lifted before the write
    (the read was restricted when it was made)."""
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    await _house(client)
    conversation = await _open(client)
    await upload(client, conversation, "plan.md", BUDGET)
    await _turn(
        client,
        upstream,
        conversation,
        ("knowledge_search", {"query": f"{IN_THE_FILE} launch budget"}),
        ("write_artifact", NOTE),
    )
    artifact = await _artifact(client, conversation)
    first = await _version(client, artifact, 1)
    assert first["restricted"] is False and first["provenance"]["tainted"] is True
    assert (await _record(conversation)).context["tainted_by"] == "discussion_file"

    await _bases("board-notes")
    await _turn(
        client, upstream, conversation, ("knowledge_search", {"base": "board-notes", "query": "merger"})
    )
    context = (await _record(conversation)).context
    assert context["tainted_by"] == "discussion_file" and context["restricted_bases_read"]
    async with session_scope(orgs="*") as session:
        base = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "board-notes"))
        ).scalar_one()
        base.restricted = False
    await _turn(client, upstream, conversation, ("edit_artifact", EDIT))
    second = await _version(client, artifact, 2)
    assert second["restricted"] is True
    assert [s["restricted"] for s in second["provenance"]["sources"]] == [False, False], (
        "a source says what its base is when the revision is written"
    )


async def test_a_base_that_is_restricted_when_the_revision_is_written_makes_it_restricted(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """A discussion marked before the mark remembered a restricted read made after a file (its context has no
    `restricted_read`): the revision is restricted by its sources themselves."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _house(client)
    await _bases()
    conversation = await _open(client)
    await _turn(
        client, upstream, conversation, ("knowledge_search", {"base": "board-notes", "query": "merger"})
    )
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None and record.context["tainted_by"] == "restricted_passage"
        record.context = {"tainted_restricted": True, "tainted_by": "discussion_file"}
    await _turn(client, upstream, conversation, ("write_artifact", NOTE))
    revision = await _version(client, await _artifact(client, conversation), 1)
    assert revision["restricted"] is True
    assert [(s["ref"]["base"], s["restricted"]) for s in revision["provenance"]["sources"]] == [
        ("board-notes", True)
    ]


def test_the_mark_remembers_a_restricted_read_whichever_reason_came_first() -> None:
    from types import SimpleNamespace

    from tranibor_api.services.conversation_web import is_tainted, read_restricted, taint

    for reason in ("restricted_passage", "marked_work_item"):
        first: Any = SimpleNamespace(context=None)
        assert taint(first, reason) is True and is_tainted(first) and read_restricted(first)
        assert first.context == {
            "restricted_bases_read": [],
            "tainted_restricted": True,
            "tainted_by": reason,
        }
        after_a_file: Any = SimpleNamespace(context={"kept": 1})
        assert taint(after_a_file, "discussion_file") is True
        assert is_tainted(after_a_file) and not read_restricted(after_a_file)
        assert taint(after_a_file, "discussion_file") is False and not read_restricted(after_a_file)
        assert taint(after_a_file, reason) is False, "it was marked already"
        assert read_restricted(after_a_file)
        assert after_a_file.context == {
            "kept": 1,
            "restricted_bases_read": [],
            "tainted_restricted": True,
            "tainted_by": "discussion_file",
            "restricted_read": True,
        }
    # A mark older than its reason (`tainted_by` came after the mark): the only reason then was a restricted
    # read, and an unknown one is read the same way. No mark, no restricted read.
    unnamed: Any = SimpleNamespace(context={"tainted_restricted": True})
    unknown: Any = SimpleNamespace(context={"tainted_restricted": True, "tainted_by": "later"})
    unmarked: Any = SimpleNamespace(context={"tainted_by": "restricted_passage"})
    assert read_restricted(unnamed) and read_restricted(unknown)
    assert not read_restricted(unmarked) and not read_restricted(SimpleNamespace(context=None))


# ───────────────────────── the web, an image, the platform ─────────────────────────


async def test_a_page_read_is_named_by_its_host_and_a_search_only_when_it_was_sent(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    backend: Any,
    pages: Any,
) -> None:
    from tranibor_adapters.web_search.base import result

    await _house(client)
    await _search_connector(client)
    await _ceiling(client, {"mode": "allow"})
    asked = f"cancel {IN_THE_QUESTION}"
    backend.results[asked] = [result(f"Guide {IN_THE_PAGE}", PAGE, f"About {IN_THE_PAGE}.")]
    pages.add(PAGE, f"<html><title>Guide</title><body><p>Cancel with {IN_THE_PAGE}.</p></body></html>")
    await _bases()
    conversation = await _open(client)
    project_id = (await _record(conversation)).project_id
    await _policy(client, {"id": project_id}, sandbox={"network": {"allow_domains": [PAGE_HOST]}})

    found, fetched, _ = await _turn(
        client,
        upstream,
        conversation,
        ("web_search", {"query": asked}),
        ("web_fetch", {"url": PAGE}),
        ("write_artifact", NOTE),
    )
    assert IN_THE_PAGE in found and IN_THE_PAGE in fetched, (found, fetched)
    artifact = await _artifact(client, conversation)
    revision = await _version(client, artifact, 1)
    assert _named(revision["provenance"]) == [
        ("web", {"operation": "web_search"}, "Web search", False),
        ("web", {"host": PAGE_HOST}, PAGE_HOST, False),
    ]
    for marker in MARKERS:
        assert marker not in json.dumps(await _rows(artifact))
    assert "/guide" not in json.dumps(await _rows(artifact)), "the host, not the address"

    # A search refused because the discussion is marked still ends its step: it is not a source.
    other = await _open(client)
    refused, _, _ = await _turn(
        client,
        upstream,
        other,
        ("knowledge_search", {"base": "board-notes", "query": "merger"}),
        ("web_search", {"query": "cancel"}),
        ("write_artifact", NOTE),
    )
    assert IN_THE_RESTRICTED_BASE in refused
    after = await _version(client, await _artifact(client, other), 1)
    assert [s["kind"] for s in after["provenance"]["sources"]] == ["knowledge"]
    assert after["restricted"] is True


async def test_an_image_shown_with_a_message_is_a_file_of_the_revision(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation = await _open(client)
    await vision((await _record(conversation)).model, reads=True)
    (picture,) = (await upload_image(client, conversation, "chart.png", image("PNG"))).json()["items"]
    await _turn(client, upstream, conversation, ("write_artifact", NOTE), files=[picture["id"]])
    revision = await _version(client, await _artifact(client, conversation), 1)
    assert _named(revision["provenance"]) == [("file", {"file": picture["id"]}, "chart.png", False)]
    assert revision["restricted"] is False


async def _journaled(conversation: str, rows: list[tuple[str, dict[str, Any]]], **context: Any) -> Any:
    """What `snapshot` says of the discussion once `rows` are in its journal."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import artifact_provenance
    from tranibor_api.services.agent_sessions import journal

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        if context:
            record.context = context
        for type_, payload in rows:
            await journal(session, record, type_, payload)
        return await artifact_provenance.snapshot(session, record)


def _source(kind: str, title: str, url: str, **more: Any) -> tuple[str, dict[str, Any]]:
    return "turn.source", {"n": 1, "kind": kind, "title": title, "url": url, **more}


async def test_what_the_platform_showed_is_named_by_its_page_and_a_marked_work_item_restricts(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """The journal rows of the platform's readers (`conversation_platform_reads`), as they are written: a work
    item, a run, a work item's artifact and a list. A document or a file is named by its `knowledge.cited`
    row, not twice."""
    await _house(client)
    conversation = await _open(client)
    listed = {"title_key": "ask.source.tickets_found", "params": None}
    taken = await _journaled(
        conversation,
        [
            _source("work_item", "REC-12 — Refunds", "http://localhost:3000/projects/billing/items/REC-12"),
            _source("run", "Run build (succeeded)", "/projects/billing/runs/r1?tab=log"),
            _source(
                "artifact", "REC-12 · plan", "/projects/billing/items/REC-12/artifacts/plan", version="v2"
            ),
            _source("work_item", "Tickets found", "", **listed),
            _source("work_item", "Tickets found", "", **listed),
            _source("document", "OPEN-A", "/knowledge/open-a?document=d1"),
            _source("file", "Launch plan › Budget", "/ask?discussion=x&file=f1"),
            ("turn.step", {"label_key": "ask.step.family.memory.done", "state": "done", "params": None}),
        ],
        tainted_restricted=True,
        tainted_by="marked_work_item",
    )
    assert [(s["kind"], s["ref"], s["label"]) for s in taken.provenance["sources"]] == [
        ("platform", {"type": "work_item", "url": "/projects/billing/items/REC-12"}, "REC-12 — Refunds"),
        ("platform", {"type": "run", "url": "/projects/billing/runs/r1?tab=log"}, "Run build (succeeded)"),
        (
            "platform",
            {"type": "artifact", "url": "/projects/billing/items/REC-12/artifacts/plan"},
            "REC-12 · plan",
        ),
        ("platform", {"type": "work_item", "name": "ask.source.tickets_found"}, "Tickets found"),
    ]
    assert taken.provenance["sources"][3]["label_key"] == "ask.source.tickets_found"
    assert "label_key" not in taken.provenance["sources"][0]
    assert taken.restricted is True, "a work item marked by a restricted base was read (ADR 0114)"
    assert not any(s["restricted"] for s in taken.provenance["sources"]), "its row does not say which"
    assert taken.provenance["tainted"] is True


async def test_the_sources_are_bounded_and_the_restricted_ones_are_kept(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.services.artifact_provenance import MAX_SOURCES

    await _house(client)
    documents = await _bases()
    conversation = await _open(client)
    cited = [
        (
            "knowledge.cited",
            {"document_id": f"d{i:03d}", "title": f"Doc {i}", "version": "v1", "base": "open-a"},
        )
        for i in range(MAX_SOURCES + 20)
    ]
    last = {"document_id": documents["board-notes"], "title": "BOARD-NOTES", "version": "v1"}
    taken = await _journaled(conversation, [*cited, ("knowledge.cited", {**last, "base": "board-notes"})])
    sources = taken.provenance["sources"]
    assert len(sources) == MAX_SOURCES and taken.provenance["truncated"] is True
    assert [s["ref"]["document"] for s in sources[:3]] == ["d000", "d001", "d002"], "in the order read"
    assert sources[-1]["ref"]["base"] == "board-notes" and sources[-1]["restricted"] is True
    assert taken.restricted is True

    under = await _journaled(await _open(client), cited[:MAX_SOURCES])
    assert len(under.provenance["sources"]) == MAX_SOURCES and under.provenance["truncated"] is False


# ───────────────────────── outside a discussion, and a work item's ─────────────────────────


async def test_a_revision_written_outside_a_discussion_records_what_it_is_given_or_nothing(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts
    from tranibor_api.services.artifacts import to_contract

    given = {"sources": [], "truncated": False, "tainted": True}
    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        owner = (await session.execute(select(User.id).where(User.email == admin))).scalar_one()
        about = {"org_id": org_id, "owner_user_id": owner, "origin": "elsewhere", "type_": "markdown"}
        _, bare = await person_artifacts.write_revision(session, store, name="bare", content="# A", **about)
        assert bare.provenance is None and bare.restricted is False
        assert to_contract(bare).provenance is None and to_contract(bare).restricted is False
        _, told = await person_artifacts.write_revision(
            session, store, name="told", content="# A", provenance=given, restricted=True, **about
        )
        assert told.provenance == given and told.restricted is True
        _, same = await person_artifacts.write_revision(session, store, name="told", content="# A", **about)
        assert same.id == told.id and same.provenance == given and same.restricted is True
        shown = to_contract(told)
        assert shown.restricted is True and shown.provenance is not None and shown.provenance.tainted is True


async def test_a_work_items_revision_records_none_of_it(client: AsyncClient, project: dict[str, Any]) -> None:
    """Its restriction is its work item's mark (ADR 0114), and what it was made from is its run."""
    from .kits.artifacts import _post, _run, _work_item
    from .kits.artifacts import _rows as _of_the_item

    item = await _work_item(client, project)
    headers = await _run(item, project, "run-refine", "refine")
    await _post(client, "run-refine", headers, {"spec_markdown": "# Spec\n\nDeduct credit notes.\n"})
    (row,) = await _of_the_item(item["id"])
    assert (row.provenance, row.restricted) == (None, False)
    read = await client.get(f"{API}/work-items/{item['id']}/artifacts/spec_markdown@1")
    assert read.status_code == 200, read.text
    assert (read.json()["provenance"], read.json()["restricted"]) == (None, False)


def test_the_list_of_a_restricted_base_is_a_restricted_read_without_a_taint() -> None:
    """A listing cites nothing and taints nothing, but the titles it shows are the base's content (S63-142):
    what is written afterwards is restricted. Also when a file had tainted the discussion before the bases
    were recorded, which then has no list to add to."""
    from types import SimpleNamespace

    from tranibor_api.services.conversation_web import is_tainted, note_bases_read, read_restricted

    listed: Any = SimpleNamespace(context=None)
    note_bases_read(listed, [])
    assert not read_restricted(listed)
    note_bases_read(listed, ["board-notes"])
    assert read_restricted(listed) and not is_tainted(listed)

    older: Any = SimpleNamespace(context={"tainted_restricted": True, "tainted_by": "discussion_file"})
    note_bases_read(older, [])
    assert not read_restricted(older)
    note_bases_read(older, ["board-notes"])
    assert read_restricted(older) and "restricted_bases_read" not in older.context
