# SPDX-License-Identifier: Apache-2.0
"""Ask writes an artifact of the person and edits it (S95-03, ADR 0295 §4 and §5).

`write_artifact` stores the Markdown as version 1, `edit_artifact` makes version 2 from one replaced passage,
and nothing is kept as a discussion file. A refused edit answers with the current text, bounded, and makes no
version. A pptx, docx or xlsx is an export of a revision: rendered once, served from memory the second time,
never a row nor an object. The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`): the turn's session names the person, and the policy of `artifact_heads`
lets the tools write for them and no one else.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import io
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from httpx import AsyncClient
from openpyxl import load_workbook
from pptx import Presentation
from tranibor_adapters.fakes import FakeObjectStore

from .agent_scopes_kit import as_user
from .conftest import SUITE_ON_POSTGRES
from .kits.ask_sources import _again, _ask_turn, _told
from .kits.conversations import ME, _events, _record
from .kits.discussion_files import rows, upload
from .kits.discussion_offers import ADMIN, MEMBER, _house, _offered, plugins  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

API = "/api/v1"
DECK = (
    "# Northwind\n\nWho we are\n\n# What we do\n\n- Trade the ZEBRAQUOKKA spice\n\n"
    "# Figures\n\n| Year | Revenue |\n|---|---|\n| 2025 | 12 |\n"
)
ASKED = {"name": "Northwind: intro", "layout": "slides", "content": DECK}
PASSAGE = {"name": "Northwind intro", "old": "the ZEBRAQUOKKA spice", "new": "PELICANWALRUS tea"}
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
SANDBOX = "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; frame-ancestors 'none'"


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


@pytest.fixture
def children(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The child processes started to lay a file out, by format."""
    from tranibor_api.services import artifact_exports

    started: list[str] = []
    real = artifact_exports.render_in_child

    async def counted(markdown: str, extension: str, **how: Any) -> bytes:
        started.append(extension)
        return await real(markdown, extension, **how)

    monkeypatch.setattr(artifact_exports, "render_in_child", counted)
    return started


def _refused(told: str, opening: str) -> bool:
    """Whether the model read a refusal: the line a failed call opens with, then the tool's sentence."""
    return told.startswith("FAILED (status 422)") and f"\n\n{opening} " in told


async def _answer(client: AsyncClient, conversation: str, index: int = -1) -> dict[str, Any]:
    read = await client.get(f"{ME}/{conversation}")
    assert read.status_code == 200, read.text
    return [m for m in read.json()["messages"] if m["role"] == "assistant"][index]


async def _versions(client: AsyncClient, artifact: str) -> list[int]:
    read = await client.get(f"{API}/artifacts/{artifact}")
    assert read.status_code == 200, read.text
    return [v["version"] for v in read.json()["versions"]["items"]]


async def _text(client: AsyncClient, artifact: str, version: int) -> str:
    read = await client.get(f"{API}/artifacts/{artifact}/versions/{version}/content")
    assert read.status_code == 200, read.text
    return read.text


async def _audited() -> list[tuple[str, str | None, Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(AuditLog)
            .where(AuditLog.action.in_(("artifact.write", "artifact.edit")))
            .order_by(AuditLog.ts)
        )
        return [(row.action, row.target_id, (row.payload or {}).get("version")) for row in found.scalars()]


# ───────────────────────── written, edited, and never a discussion file ─────────────────────────


async def test_write_stores_markdown_as_version_one_and_an_edit_makes_version_two(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ConversationSource, KnowledgeDocument

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", ASKED), ("edit_artifact", PASSAGE))
    assert {"write_artifact", "edit_artifact"} <= _offered(upstream, 0)
    assert "create_file" not in _offered(upstream, 0)
    wrote, edited = _told(upstream)
    assert wrote.startswith("Wrote `Northwind intro`, version 1."), wrote
    assert edited.startswith("Edited `Northwind intro`, now version 2."), edited

    answer = await _answer(client, conversation)
    (artifact,) = answer["artifacts"]
    assert artifact == {
        "id": artifact["id"],
        "name": "northwind-intro",
        "title": "Northwind intro",
        "version": 2,
        "layout": "slides",
        "restricted": False,
    }
    assert [(s["label"], s["state"]) for s in answer["steps"]] == [
        ("Wrote Northwind: intro", "done"),
        ("Edited Northwind intro", "done"),
    ]
    assert [s["label_key"] for s in answer["steps"]] == [
        "ask.step.write_artifact.done",
        "ask.step.edit_artifact.done",
    ]

    # The revisions are the Markdown itself, numbered by the server.
    assert await _versions(client, artifact["id"]) == [2, 1]
    assert await _text(client, artifact["id"], 1) == DECK
    assert await _text(client, artifact["id"], 2) == DECK.replace(
        "the ZEBRAQUOKKA spice", "PELICANWALRUS tea"
    )
    read = (await client.get(f"{API}/artifacts/{artifact['id']}/versions/2")).json()
    assert (read["type"], read["produced_by"]["run_id"]) == ("markdown", f"assistant:{conversation}")

    # No file is kept as a discussion file, and nothing went to the object store: not the source (inline),
    # not the export the tools laid out to check the content.
    assert (await client.get(f"{ME}/{conversation}/files")).json()["items"] == []
    assert await rows(ConversationSource) == [] and await rows(KnowledgeDocument) == []
    assert store.objects == {} and store.puts == 0

    assert (await _events(conversation)).count("turn.artifact") == 2
    assert await _audited() == [("artifact.write", artifact["id"], 1), ("artifact.edit", artifact["id"], 2)]


async def test_each_version_is_under_the_answer_that_wrote_it_and_the_same_content_is_the_same_version(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", ASKED), ("write_artifact", ASKED))
    (first,) = (await _answer(client, conversation))["artifacts"]
    assert first["version"] == 1, "written twice with the same content: one version, shown once"

    await _again(client, upstream, conversation, ("edit_artifact", PASSAGE))
    # Writing again under the same name replaces the content: the next version, the same artifact.
    await _again(client, upstream, conversation, ("write_artifact", {**ASKED, "content": "# Northwind\n"}))
    answers = [await _answer(client, conversation, index) for index in range(3)]
    assert [[(a["id"], a["version"]) for a in answer["artifacts"]] for answer in answers] == [
        [(first["id"], 1)],
        [(first["id"], 2)],
        [(first["id"], 3)],
    ]
    assert await _versions(client, first["id"]) == [3, 2, 1]


async def test_a_refused_edit_answers_with_the_current_text_and_makes_no_version(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(
        client,
        upstream,
        ("write_artifact", ASKED),
        ("edit_artifact", {**PASSAGE, "old": "the QUOKKAZEBRA spice"}),
        ("edit_artifact", {**PASSAGE, "old": "# "}),
        ("edit_artifact", {**PASSAGE, "name": "Southwind"}),
        ("edit_artifact", {**PASSAGE, "new": PASSAGE["old"]}),
    )
    _, absent, twice, unknown, same = _told(upstream)
    assert all(_refused(t, "not edited:") for t in (absent, twice, unknown, same)), _told(upstream)
    # The text to copy from comes back with the refusal: the model's history need not hold it.
    assert "`old` is not in the artifact" in absent and "(version 1):\n" + DECK in absent
    assert "found 3 times" in twice and DECK in twice
    assert "no artifact named `Southwind`" in unknown and "`Northwind intro`" in unknown

    answer = await _answer(client, conversation)
    (artifact,) = answer["artifacts"]
    assert artifact["version"] == 1 and await _versions(client, artifact["id"]) == [1]
    assert [s["state"] for s in answer["steps"]] == ["done", "failed", "failed", "failed", "failed"]
    assert (await _events(conversation)).count("turn.artifact") == 1
    assert [action for action, _, _ in await _audited()] == ["artifact.write"]


async def test_the_text_a_refused_edit_answers_with_is_bounded(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.services.conversation_documents import SHOWN_ON_REFUSAL

    long = "# Notes\n\n" + "".join(f"Line {i} of the notes.\n\n" for i in range(900))
    assert len(long) > 2 * SHOWN_ON_REFUSAL
    await _house(client)
    await _ask_turn(
        client,
        upstream,
        ("write_artifact", {"name": "Notes", "layout": "document", "content": long}),
        ("edit_artifact", {"name": "Notes", "old": "no such passage", "new": "x"}),
    )
    refusal = _told(upstream)[1]
    assert _refused(refusal, "not edited:") and long[:SHOWN_ON_REFUSAL] in refusal
    assert long[: SHOWN_ON_REFUSAL + 1] not in refusal
    assert f"[cut here: the first {SHOWN_ON_REFUSAL} of {len(long)} characters are shown]" in refusal
    assert len(refusal) < SHOWN_ON_REFUSAL + 400


async def test_a_refused_write_is_a_sentence_a_failed_step_and_leaves_nothing(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import person_artifacts

    monkeypatch.setattr(person_artifacts, "MAX_HEADS", 1)
    await _house(client)
    conversation, _ = await _ask_turn(
        client,
        upstream,
        ("write_artifact", {**ASKED, "layout": "pdf"}),
        ("write_artifact", {**ASKED, "layout": "sheet", "content": "# No table\n\nOnly words.\n"}),
        ("write_artifact", {**ASKED, "content": "  "}),
        ("write_artifact", ASKED),
        ("write_artifact", {**ASKED, "name": "Two"}),
    )
    told = _told(upstream)
    assert [_refused(t, "not created:") for t in told] == [True, True, True, False, True], told
    assert "document, slides, sheet" in told[0] and "table" in told[1] and "maximum" in told[4]
    answer = await _answer(client, conversation)
    assert [(a["name"], a["version"]) for a in answer["artifacts"]] == [("northwind-intro", 1)]
    assert [s["state"] for s in answer["steps"]] == ["failed"] * 3 + ["done", "failed"]
    listed = (await client.get(f"{API}/me/artifacts", params={"conversation": conversation})).json()["items"]
    assert [(a["name"], a["version"]) for a in listed] == [("northwind-intro", 1)]


# ───────────────────────── an Office file is an export ─────────────────────────


async def test_an_export_is_rendered_once_served_from_memory_after_and_is_never_a_row(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    store: FakeObjectStore,
    children: list[str],
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.services import artifact_exports

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", ASKED))
    (artifact,) = (await _answer(client, conversation))["artifacts"]
    address = f"{API}/artifacts/{artifact['id']}/versions/1/export"
    assert children == [".pptx"], "the tool laid the deck out once, to check it"

    # The default export of slides is a pptx, and the preview that follows the write starts no process.
    deck = await client.get(address)
    assert deck.status_code == 200, deck.text
    assert children == [".pptx"]
    assert deck.headers["content-type"] == PPTX
    assert deck.headers["content-disposition"] == "attachment; filename*=UTF-8''Northwind%20intro.pptx"
    assert deck.headers["x-content-type-options"] == "nosniff"
    assert deck.headers["content-security-policy"] == SANDBOX
    slides = list(Presentation(io.BytesIO(deck.content)).slides)
    assert [s.shapes.title.text_frame.text for s in slides] == ["Northwind", "What we do", "Figures"]

    # Each other format: one process the first time, none the second, the same bytes.
    for format_, opened in (("docx", Document), ("xlsx", load_workbook), ("pptx", Presentation)):
        before = list(children)
        first = await client.get(address, params={"format": format_})
        second = await client.get(address, params={"format": format_})
        assert first.status_code == second.status_code == 200, first.text
        assert first.content == second.content
        opened(io.BytesIO(first.content))
        assert children == before + ([] if format_ == "pptx" else [f".{format_}"]), (format_, children)
    assert children == [".pptx", ".docx", ".xlsx"]

    # `md` is the source itself: no process, no entry.
    source = await client.get(address, params={"format": "md"})
    assert source.text == DECK and source.headers["content-type"] == "text/markdown; charset=utf-8"
    assert source.headers["content-disposition"] == "attachment; filename*=UTF-8''Northwind%20intro.md"
    assert children == [".pptx", ".docx", ".xlsx"] and len(artifact_exports.CACHE) == 3

    # Forgotten by the process, it is rendered again: the cache is the only place an export ever was.
    artifact_exports.CACHE.clear()
    assert (await client.get(address)).content[:2] == b"PK"
    assert children == [".pptx", ".docx", ".xlsx", ".pptx"]
    (revision,) = await rows(ArtifactRecord, head_id=artifact["id"])
    assert (revision.type, revision.storage_key) == ("markdown", None)
    assert len(await rows(ArtifactRecord)) == 1 and store.objects == {} and store.puts == 0


async def test_an_export_is_its_owners_alone_even_from_memory_and_says_what_it_cannot_do(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, children: list[str]
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(
        client,
        upstream,
        ("write_artifact", ASKED),
        ("write_artifact", {"name": "Words", "layout": "document", "content": "# Words\n\nOnly words.\n"}),
    )
    deck, words = (await _answer(client, conversation))["artifacts"]
    address = f"{API}/artifacts/{deck['id']}/versions/1/export"
    assert (await client.get(address)).status_code == 200  # in memory from here on
    started = list(children)

    await as_user(client, MEMBER)
    for format_ in ("pptx", "docx", "xlsx", "md"):
        refused = await client.get(address, params={"format": format_})
        assert refused.status_code == 404, (format_, refused.status_code)
    assert children == started, "refused before anything is rendered or read from memory"

    await as_user(client, ADMIN)
    assert (await client.get(address, params={"format": "pdf"})).status_code == 422
    assert (await client.get(f"{API}/artifacts/{deck['id']}/versions/7/export")).status_code == 404
    # A document without a table has no workbook: a sentence, not a broken file.
    no_table = await client.get(f"{API}/artifacts/{words['id']}/versions/1/export", params={"format": "xlsx"})
    assert no_table.status_code == 422 and "table" in no_table.json()["detail"], no_table.text
    by_default = await client.get(f"{API}/artifacts/{words['id']}/versions/1/export")
    assert by_default.headers["content-disposition"].endswith("Words.docx")


async def test_a_file_revision_is_not_exported(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == admin))).scalar_one()
        head, _ = await person_artifacts.write_revision(
            session,
            store,
            org_id=organisation.id,
            owner_user_id=user.id,
            origin="conv-1",
            name="deck",
            type_="pptx",
            data=b"PK\x03\x04" + b"slides" * 50,
        )
        artifact = head.id
    refused = await client.get(f"{API}/artifacts/{artifact}/versions/1/export")
    assert refused.status_code == 422 and "markdown" in refused.json()["detail"], refused.text


def test_the_cache_is_bounded_by_its_bytes_and_by_the_age_of_each_export() -> None:
    from tranibor_api.services.artifact_exports import ExportCache, Key

    now = [0.0]
    cache = ExportCache(max_bytes=10, ttl_s=60, clock=lambda: now[0])

    def key(name: str) -> Key:
        return (name, "pptx", "0F766E", "title", 1)

    cache.put(key("a"), b"aaaa")
    cache.put(key("b"), b"bbbb")
    assert cache.get(key("a")) == b"aaaa"  # served: `b` is now the least recently used
    cache.put(key("c"), b"cccc")
    assert cache.get(key("b")) is None and cache.get(key("a")) == b"aaaa" and cache.get(key("c")) == b"cccc"
    assert cache.size == 8 and len(cache) == 2
    cache.put(key("huge"), b"x" * 11)
    assert cache.get(key("huge")) is None and cache.size == 8, "larger than the whole cache: not kept"
    # Another accent, another format, another renderer: another export.
    assert cache.get(("a", "pptx", "FF0000", "title", 1)) is None
    assert cache.get(("a", "docx", "0F766E", "title", 1)) is None
    assert cache.get(("a", "pptx", "0F766E", "title", 2)) is None
    now[0] = 61.0
    assert cache.get(key("a")) is None and cache.get(key("c")) is None
    assert cache.size == 0 and len(cache) == 0


# ───────────────────────── whose it is, and how long it lives ─────────────────────────


async def test_an_erased_artifact_is_no_longer_under_its_answer_and_it_goes_with_the_discussion(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import ArtifactRecord

    await _house(client)
    conversation, _ = await _ask_turn(
        client, upstream, ("write_artifact", ASKED), ("write_artifact", {**ASKED, "name": "Other"})
    )
    deck, other = (await _answer(client, conversation))["artifacts"]

    await as_user(client, MEMBER)
    assert (await client.get(f"{API}/artifacts/{deck['id']}")).status_code == 404
    assert (await client.get(f"{ME}/{conversation}")).status_code == 404
    await as_user(client, ADMIN)

    assert (await client.delete(f"{API}/artifacts/{deck['id']}")).status_code == 204
    assert [a["id"] for a in (await _answer(client, conversation))["artifacts"]] == [other["id"]]
    # Edited after its erasure, it is not there: a sentence, and the artifacts the discussion still has.
    await _again(client, upstream, conversation, ("edit_artifact", PASSAGE))
    assert "no artifact named `Northwind intro`" in _told(upstream)[-1] and "`Other`" in _told(upstream)[-1]

    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204
    assert (await client.get(f"{API}/artifacts/{other['id']}")).status_code == 404
    assert (await client.get(f"{API}/artifacts/{other['id']}/versions/1/export")).status_code == 404
    assert await rows(ArtifactRecord) == []


async def test_what_ask_wrote_is_not_a_discussion_file_nor_a_source(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """There is no produced discussion file any more: the listing, the 20-file quota, the index and the
    knowledge tools of a discussion hold what the PERSON gave, and an artifact is none of it."""
    from tranibor_api.db.models import KnowledgeChunk, KnowledgeDocument
    from tranibor_api.services import discussion_files

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", ASKED))
    (artifact,) = (await _answer(client, conversation))["artifacts"]
    assert await rows(KnowledgeChunk) == [] and await rows(KnowledgeDocument) == []
    assert (await client.get(f"{ME}/{conversation}/files")).json()["items"] == []
    named = await client.post(f"{ME}/{conversation}/messages", json={"input": "x", "files": [artifact["id"]]})
    assert named.status_code == 422, named.text

    # The person's one file fits a quota of one, and is the only thing a search of the discussion finds.
    monkeypatch.setattr(discussion_files, "MAX_FILES", 1)
    assert (await upload(client, conversation, "plan.md", b"# Plan\n\nPELICANWALRUS\n")).status_code == 201
    upstream.model.call("knowledge_search", {"query": "ZEBRAQUOKKA PELICANWALRUS"}).say("Found.")
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Search"})
    assert said.status_code == 200, said.text
    found = _told(upstream)[-1]
    assert "PELICANWALRUS" in found and "ZEBRAQUOKKA" not in found.replace("ZEBRAQUOKKA PELICANWALRUS", "")
    (listed,) = (await client.get(f"{ME}/{conversation}/files")).json()["items"]
    assert listed["filename"] == "plan.md"


async def test_only_ask_writes_artifacts_and_only_where_the_person_sees_them(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_documents

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream)
    record = await _record(conversation)
    async with session_scope(orgs="*") as session:
        assert set(await conversation_documents.offered(session, record)) == {
            "write_artifact",
            "edit_artifact",
        }
        kept = await session.get(AgentSessionRecord, conversation)
        assert kept is not None
        kept.origin = {**(kept.origin or {}), "writes": False}
        assert await conversation_documents.offered(session, kept) == {}, "a read-only token"
        refused = await conversation_documents.call(session, kept, "write_artifact", ASKED)
        assert refused.startswith("not created:")
        refused = await conversation_documents.call(session, kept, "edit_artifact", PASSAGE)
        assert refused.startswith("not edited:")

    await _agent(client)
    from .kits.conversations import _open

    helper = await _open("northwind", ADMIN)
    async with session_scope(orgs="*") as session:
        assert await conversation_documents.offered(session, await _record(helper)) == {}, "another agent"


@pytest.mark.skipif(
    not SUITE_ON_POSTGRES, reason="row-level security: PostgreSQL only (TRANIBOR_TEST_SUITE_ON_POSTGRES)"
)
async def test_on_postgresql_the_tool_writes_only_while_its_session_names_the_person(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """ADR 0295 §3: the policy of `artifact_heads` takes a row from the session of its owner. Every other
    test of this module passes on PostgreSQL because a turn's session names the person (`deps`,
    `turn_follow`); here the same write, from the same session once it names no one, is refused by the
    database, not by the application."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.services import conversation_documents
    from tranibor_api.services.conversation_launches import person_of

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream)
    owner = (await _record(conversation)).user_id
    async with session_scope(orgs=["northwind"]) as session:
        await name_the_user(session, owner)
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        told = await conversation_documents.call(session, record, "write_artifact", ASKED)
        assert told.startswith("Wrote `Northwind intro`, version 1."), told
    with pytest.raises(DBAPIError, match="row-level security"):
        async with session_scope(orgs=["northwind"]) as session:
            await name_the_user(session, owner)
            record = await session.get(AgentSessionRecord, conversation)
            assert record is not None
            person = await person_of(session, record)
            assert person is not None
            await name_the_user(session, None)
            await conversation_documents._write(session, record, person, {**ASKED, "name": "Unnamed"})
    listed = (await client.get(f"{API}/me/artifacts", params={"conversation": conversation})).json()["items"]
    assert [a["name"] for a in listed] == ["northwind-intro"]


@pytest.mark.parametrize(
    ("asked", "name", "title"),
    [
        ("Deck", "deck", "Deck"),
        ("Deck.PPTX", "deck", "Deck"),
        ("Quarterly Review.docx", "quarterly-review", "Quarterly Review"),
        ("quarterly-review", "quarterly-review", "quarterly-review"),
        ("v1.2 notes", "v1-2-notes", "v1.2 notes"),
        ("../../etc/passwd", "passwd", "passwd"),
        ('a\r\nb: "c"', "a-b-c", "a b c"),
        ("Présentation", "presentation", "Présentation"),  # lang: fr-ok
        ("...", "document", "document"),
        (None, "document", "document"),
    ],
)
def test_the_name_is_safe_and_the_same_words_name_the_same_artifact(
    asked: str | None, name: str, title: str
) -> None:
    import re

    from tranibor_api.services.conversation_documents import named
    from tranibor_contracts import ARTIFACT_NAME_PATTERN

    assert named(asked) == (name, title)
    assert re.fullmatch(ARTIFACT_NAME_PATTERN, name)


def test_a_title_with_no_latin_letter_still_has_a_stable_name() -> None:
    import re

    from tranibor_api.services.conversation_documents import named
    from tranibor_contracts import ARTIFACT_NAME_PATTERN

    name, title = named("四半期レビュー")
    assert title == "四半期レビュー" and name.startswith("artifact-")
    assert re.fullmatch(ARTIFACT_NAME_PATTERN, name) and named("四半期レビュー") == (name, title)
    assert named("別の文書")[0] != name


# ───────────────────────── a page and a diagram (S95-15) ─────────────────────────


HTML = "<!doctype html><title>Sales</title><p>ZEBRAQUOKKA</p><script>document.title = 'ran'</script>"
FLOW = "flowchart LR\n  A[Order] --> B[ZEBRAQUOKKA]"


@pytest.mark.usefixtures("content_host")
@pytest.mark.parametrize(
    ("layout", "type_", "content", "extension"),
    [("page", "html", HTML, "html"), ("diagram", "mermaid", FLOW, "mmd")],
)
async def test_a_page_and_a_diagram_are_kept_as_written_run_and_are_edited(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    store: FakeObjectStore,
    children: list[str],
    layout: str,
    type_: str,
    content: str,
    extension: str,
) -> None:
    """The content is the file itself, whatever the model put around it; nothing is laid out from it; and the
    discussion that wrote it read nothing, so the console is given an address to run it at."""
    fenced = f"```{type_}\n{content}\n```"
    await _house(client)
    conversation, _ = await _ask_turn(
        client,
        upstream,
        (
            "write_artifact",
            {"name": "Sales.html", "layout": layout, "content": fenced},
        ),
        ("edit_artifact", {"name": "Sales", "old": "ZEBRAQUOKKA", "new": "PELICANWALRUS"}),
    )
    wrote, edited = _told(upstream)
    assert wrote.startswith("Wrote `Sales`, version 1.") and "It does not run" not in wrote, wrote
    assert edited.startswith("Edited `Sales`, now version 2.") and "It does not run" not in edited, edited
    (artifact,) = (await _answer(client, conversation))["artifacts"]
    assert (artifact["name"], artifact["layout"], artifact["version"]) == ("sales", layout, 2)
    assert await _text(client, artifact["id"], 1) == content
    assert await _text(client, artifact["id"], 2) == content.replace("ZEBRAQUOKKA", "PELICANWALRUS")
    read = (await client.get(f"{API}/artifacts/{artifact['id']}/versions/2")).json()
    assert (read["type"], read["provenance"]["tainted"]) == (type_, False)
    assert children == [], "no Office file is laid out from it"
    source = await client.get(f"{API}/artifacts/{artifact['id']}/versions/1/export")
    assert source.text == content
    assert source.headers["content-disposition"].endswith(f"Sales.{extension}")
    address = await client.post(f"{API}/artifacts/{artifact['id']}/versions/2/page")
    assert address.status_code == 200, address.text


async def test_the_model_is_told_why_a_page_does_not_run(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """Kept all the same: the person reads its source and downloads it. Here the deployment has no host."""
    await _house(client)
    await _ask_turn(
        client, upstream, ("write_artifact", {"name": "Sales", "layout": "page", "content": HTML})
    )
    (wrote,) = _told(upstream)
    assert wrote.startswith("Wrote `Sales`, version 1.")
    assert "It does not run for them, only its source is shown: this deployment declares no host" in wrote


@pytest.mark.usefixtures("content_host")
@pytest.mark.parametrize(
    ("type_", "setting", "told"),
    [
        ("html", None, "It opens for them without its scripts: it was made from sources outside"),
        ("html", "all", None),
        (
            "mermaid",
            None,
            "It does not run for them, only its source is shown: this page was made from sources",
        ),
        ("html", "off", "It does not run for them, only its source is shown: this organisation does not run"),
    ],
)
async def test_the_model_is_told_that_a_page_made_from_sources_opens_without_its_scripts(
    type_: str, setting: str | None, told: str | None
) -> None:
    """ADR 0338 §5: the person sees it inert, so the model is told to draw with what still shows, HTML and
    CSS; a diagram, drawn by a script, stays its source, and `off` still refuses it."""
    from tranibor_api.db.models import AgentSessionRecord, ArtifactRecord, Organization
    from tranibor_api.services.conversation_documents import _SEEN, _seen

    web = {"kind": "web", "ref": {"host": "example.org"}, "label": "example.org", "restricted": False}
    organisation = Organization(id="o1", slug="o1", name="O1", settings={"artifacts.pages": setting})

    class Session:
        async def get(self, model: Any, key: str) -> Organization:
            assert (model, key) == (Organization, "o1")
            return organisation

    row = ArtifactRecord(
        name="sales",
        version=1,
        type=type_,
        size=100,
        provenance={"sources": [web], "truncated": False, "tainted": False},
    )
    said = await _seen(Session(), AgentSessionRecord(id="c1", org_id="o1"), row)  # type: ignore[arg-type]
    assert said == _SEEN if told is None else said.startswith(f"{_SEEN} {told}"), said
    if told and "without its scripts" in told:
        assert "not with a script" in said


@pytest.mark.usefixtures("content_host")
async def test_a_page_written_after_a_file_was_read_is_not_run(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """The discussion's mark reaches the address through the revision's provenance (ADR 0301 point 2)."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_web import taint

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream)
    async with session_scope(orgs="*") as session:
        record = await session.get_one(AgentSessionRecord, conversation)
        assert taint(record, "discussion_file") is True
    page = {"name": "Sales", "layout": "page", "content": HTML}
    await _again(client, upstream, conversation, ("write_artifact", page))
    assert "It opens for them without its scripts" in _told(upstream)[-1]  # ADR 0374
    (artifact,) = (await _answer(client, conversation))["artifacts"]
    shown = await client.post(f"{API}/artifacts/{artifact['id']}/versions/1/page")
    assert (shown.status_code, shown.json()["inert"]) == (200, True), shown.text
    assert await _text(client, artifact["id"], 1) == HTML


async def test_a_diagram_is_bounded_and_the_same_text_in_another_layout_is_another_version(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.content.diagram import MAX_CHARS

    long = FLOW + "\n%% " + "x" * MAX_CHARS
    grown = {"name": "Flow", "old": "Order", "new": "y" * MAX_CHARS}
    await _house(client)
    conversation, _ = await _ask_turn(
        client,
        upstream,
        ("write_artifact", {"name": "Flow", "layout": "diagram", "content": long}),
        ("write_artifact", {"name": "Flow", "layout": "document", "content": FLOW}),
        ("write_artifact", {"name": "Flow", "layout": "diagram", "content": FLOW}),
        ("edit_artifact", grown),
    )
    told = _told(upstream)
    assert _refused(told[0], "not created:") and "at most 50000 characters" in told[0]
    assert "version 1" in told[1] and "version 2" in told[2]
    assert _refused(told[3], "not edited:") and "over 50000 characters" in told[3]
    (artifact,) = (await _answer(client, conversation))["artifacts"]
    versions = (await client.get(f"{API}/artifacts/{artifact['id']}")).json()["versions"]["items"]
    assert [(v["version"], v["type"]) for v in versions] == [(2, "mermaid"), (1, "markdown")]


# ───────────────────────── a page declares its records (S97-09a) ─────────────────────────


def _with_records(manifest: dict[str, Any], marker: str = "ZEBRAQUOKKA") -> str:
    """A page that declares its records (ADR 0314 §1): one inert script element of the manifest's type."""
    return (
        "<!doctype html><title>Steps</title>"
        f'<script type="application/tranibor-records+json">{json.dumps(manifest)}</script>'
        f"<p>{marker}</p>"
    )


STEPS = {
    "collections": [
        {
            "name": "steps",
            "scope": "shared",
            "schema": {
                "type": "object",
                "properties": {"label": {"type": "string", "maxLength": 200}, "due": {"type": "string"}},
                "required": ["label"],
            },
        }
    ]
}


async def test_a_page_whose_records_manifest_is_refused_is_not_written_and_the_model_is_told_where(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """A manifest outside the closed subset never becomes a version: `write_artifact` and `edit_artifact`
    answer the sentence that says what is wrong and where, and a manifest that changes makes the next version,
    its digest over the manifest (ADR 0049 §5)."""
    wrong = json.loads(json.dumps(STEPS))
    wrong["collections"][0]["schema"]["properties"]["due"] = {"type": "string", "format": "date-time"}
    await _house(client)
    conversation, _ = await _ask_turn(
        client,
        upstream,
        ("write_artifact", {"name": "Steps", "layout": "page", "content": _with_records(wrong)}),
        ("write_artifact", {"name": "Steps", "layout": "page", "content": _with_records(STEPS)}),
        # an edit that breaks the manifest: the collection loses its scope
        ("edit_artifact", {"name": "Steps", "old": '"scope": "shared", ', "new": ""}),
        # an edit of the manifest that it accepts: a second collection's name
        ("edit_artifact", {"name": "Steps", "old": '"name": "steps"', "new": '"name": "tasks"'}),
    )
    refused, wrote, broken, edited = _told(upstream)
    assert _refused(refused, "not created:"), refused
    assert (
        'the page\'s records are refused: the records manifest, collection "steps", property `due`: the only '
        '`format` is "date"'
    ) in refused
    assert wrote.startswith("Wrote `Steps`, version 1."), wrote
    assert _refused(broken, "not edited:"), broken
    assert 'collection "steps": `scope` is "shared"' in broken and "Nothing changed." in broken
    assert edited.startswith("Edited `Steps`, now version 2."), edited
    (artifact,) = (await _answer(client, conversation))["artifacts"]
    assert await _versions(client, artifact["id"]) == [2, 1]
    first = (await client.get(f"{API}/artifacts/{artifact['id']}/versions/1")).json()
    second = (await client.get(f"{API}/artifacts/{artifact['id']}/versions/2")).json()
    assert first["digest"] != second["digest"], "the digest covers the manifest"
    assert '"name": "tasks"' in await _text(client, artifact["id"], 2)


async def test_write_revision_refuses_a_page_whose_manifest_it_cannot_read(
    client: AsyncClient, org: str, store: FakeObjectStore
) -> None:
    """The door every person's revision goes through (a discussion's write and a ticket's copy alike): code
    `records`, nothing written. A page with no manifest, and any other type, are not read for one."""
    from sqlalchemy import func, select
    from tranibor_api.db.models import ArtifactHead, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    async with session_scope(orgs="*") as session:
        organisation = Organization(slug="records-org", name="Records")
        person = User(oidc_sub="dev|keeper@records.test", email="keeper@records.test")
        session.add_all([organisation, person])
        await session.flush()
        written = {
            "org_id": organisation.id,
            "owner_user_id": person.id,
            "origin": "conv-records",
            "type_": "html",
        }
        two = _with_records(STEPS) + _with_records(STEPS)
        with pytest.raises(person_artifacts.ArtifactRefusedError) as refused:
            await person_artifacts.write_revision(session, store, name="twice", data=two.encode(), **written)
        assert refused.value.code == "records"
        assert "the page holds 2 `<script" in str(refused.value)
        heads = await session.execute(
            select(func.count()).select_from(ArtifactHead).where(ArtifactHead.owner_user_id == person.id)
        )
        assert heads.scalar_one() == 0 and store.objects == {}
        _, page = await person_artifacts.write_revision(
            session, store, name="steps", data=_with_records(STEPS).encode(), **written
        )
        assert page.version == 1
        _, plain = await person_artifacts.write_revision(
            session, store, name="plain", data=HTML.encode(), **written
        )
        assert plain.version == 1
        # A markdown text that quotes the element is a text, not a page: nothing is read from it.
        quoted = "```html\n" + _with_records({"collections": []}) + "\n```"
        markdown = {**written, "type_": "markdown"}
        _, note = await person_artifacts.write_revision(
            session, store, name="note", content=quoted, **markdown
        )
        assert note.version == 1


def test_the_tool_names_the_libraries_a_page_may_load_and_no_other() -> None:
    from tranibor_api.content import libraries
    from tranibor_api.services.conversation_documents import WRITE_TOOL, WRITE_TOOL_WITH_RECORDS

    # The report's renderer is the platform's page (S97-06) and the relay is the shell of a server's own
    # interface (ADR 0353), and a page of a discussion has no app to speak with (S112-41): none of the three
    # is a script a model's page loads.
    scripts = [
        library
        for library in libraries.load().values()
        if library.is_script and library.name not in {libraries.REPORT, libraries.INTERFACE, libraries.APP}
    ]
    firsts = {library.name: library for library in reversed(scripts)}
    for tool, records in ((WRITE_TOOL, False), (WRITE_TOOL_WITH_RECORDS, True)):
        named = set(re.findall(r"/libs/[a-z0-9._-]+?\.js", tool.description))
        # Where records are off, a page that loads the records library reaches nothing: it is not told of.
        told = [library for library in firsts.values() if records or library.name != libraries.RECORDS]
        assert named == {f"/libs/{library.file}" for library in told}, records
        assert not any(library.file in tool.description for library in scripts if library not in told)
        assert "report-" not in tool.description and "interface-" not in tool.description
        assert "woff2" not in tool.description, "a font is the stylesheet's, not the model's"


def test_where_records_are_on_write_artifact_teaches_the_manifest_and_the_library_and_otherwise_nothing() -> (
    None
):
    """S97-09j (ADR 0314 §1, §4 and §6): the page library, its calls, and the manifest with its closed subset,
    in `write_artifact`'s description where the organisation turned records on; not a word of records where
    it did not, so that a page written there never declares any."""
    from tranibor_api.content import libraries
    from tranibor_api.services import conversation_documents
    from tranibor_core.artifact_records import MANIFEST_TYPE, read_manifest

    told = conversation_documents.WRITE_TOOL_WITH_RECORDS.description
    (first, *_) = [file for file, library in libraries.load().items() if library.name == libraries.RECORDS]
    assert f"load /libs/{first}:" in told
    for call in (
        "await Records.ready",
        "Records.available()",
        "can('write',c)",
        "list(c)",
        "get(c,id)",
        "put(c,id,data,version)",
        "delete(c,id,version)",
    ):
        assert call in told, call
    example = re.search(rf'<script type="{re.escape(MANIFEST_TYPE)}">(.+?)</script>', told)
    assert example is not None, "the manifest's element, as a page writes it"
    assert read_manifest(json.loads(example.group(1))).collections[0].name == "steps", "a manifest it reads"
    for word in ("shared", "private", "50 properties", '"format":"date"', "required", "maxLength", "minimum"):
        assert word in told, word
    assert "with the artifact" in told

    off = conversation_documents.WRITE_TOOL.description
    assert "record" not in off.lower() and MANIFEST_TYPE not in off, "nothing of records where they are off"
    assert conversation_documents.TOOLS[conversation_documents.WRITE_ARTIFACT] is (
        conversation_documents.WRITE_TOOL_WITH_RECORDS
    )
    assert conversation_documents.TOOLS_WITHOUT_RECORDS == {
        "write_artifact": conversation_documents.WRITE_TOOL,
        "edit_artifact": conversation_documents.EDIT_TOOL,
    }


def test_the_tool_names_the_current_kit_and_the_classes_of_the_stylesheet() -> None:
    """S97-03 (ADR 0309 §4): a page written now names the kit listed first, and the classes the tool names are
    the design system's."""
    from tranibor_api.content import libraries
    from tranibor_api.services.conversation_documents import WRITE_TOOL

    (kit, *_) = [file for file, library in libraries.load().items() if library.name == libraries.KIT]
    assert f"/libs/{kit} sets `Kit={{React,createRoot,html}}`" in WRITE_TOOL.description
    (sheet,) = libraries.stylesheets().values()
    classes = set(re.findall(r"(?<!-)\bg-[a-z0-9-]*[a-z0-9]", WRITE_TOOL.description))
    assert {"g-card", "g-table", "g-btn--primary"} <= classes
    for name in classes:
        assert f".{name}" in sheet.content.decode(), name


def test_the_tool_names_every_colour_a_page_receives_and_no_other() -> None:
    from tranibor_api.content import look
    from tranibor_api.services.conversation_documents import WRITE_TOOL

    said = re.search(r"--g-\{(.+?),chart-1 to chart-5\}", WRITE_TOOL.description)
    assert said is not None
    assert tuple(said.group(1).split(",")) + tuple(f"chart-{n}" for n in range(1, 6)) == look.ROLES


def test_the_two_definitions_stay_short() -> None:
    """The definitions join the prefix of every Ask turn (ADR 0295 §5): their size is measured the way
    `tranibor_ask_tool_definition_tokens` measures a connector's (`characters / 4` of the definition as the
    model reads it), and held under a ceiling. Raising it is a decision: say the new figure in the PR (380
    until S95-15 added the page and the diagram, 470 until S95-19 named the organisation's colours, 560 until
    two stories raised it apart: S97-03 named the page kit and the design system's classes, 555 measured
    before it and 607 after, ceiling 610; S97-09f added `write_records`, 262 of them, which taught the records
    manifest, ceiling 820 without the kit; 870 when S97-09j joined the two, 869 measured; 960 when S97-09j
    moved the manifest into `write_artifact` and named the page library and its calls there, 958 measured).

    Measured where the organisation turned records on, the largest offer (`TOOLS`). Where they are off
    (`TOOLS_WITHOUT_RECORDS`, every organisation's default) the offer is S97-03's and stays under its 610."""
    from tranibor_api.services.conversation_documents import TOOLS, TOOLS_WITHOUT_RECORDS

    def size(offer: dict[str, Any]) -> int:
        return (
            sum(
                len(
                    json.dumps(
                        {"name": tool.name, "description": tool.description, "parameters": tool.parameters}
                    )
                )
                for tool in offer.values()
            )
            // 4
        )

    assert size(TOOLS) <= 960, size(TOOLS)
    assert size(TOOLS_WITHOUT_RECORDS) <= 610, size(TOOLS_WITHOUT_RECORDS)


async def test_the_tools_write_a_shared_artifact_and_publish_nothing(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, store: FakeObjectStore
) -> None:
    """S95-06 (ADR 0295 §9): `edit_artifact` and `write_artifact` make versions of an artifact that is
    shared, and its readers go on reading the version its owner published. Publishing is a person's
    gesture: no tool moves `published_version`."""
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", ASKED))
    (artifact,) = (await _answer(client, conversation))["artifacts"]
    grants = f"{API}/artifacts/{artifact['id']}/grants"
    shared = await client.post(grants, json={"subject_type": "org"})
    assert shared.status_code == 201 and shared.json()["published_version"] == 1, shared.text

    rewritten = {**ASKED, "content": DECK + "\n# More\n\nNARWHALIBIS\n"}
    await _again(client, upstream, conversation, ("edit_artifact", PASSAGE), ("write_artifact", rewritten))
    assert await _versions(client, artifact["id"]) == [3, 2, 1]
    mine = (await client.get(f"{API}/artifacts/{artifact['id']}")).json()
    assert (mine["version"], mine["published_version"], mine["shared"]) == (3, 1, True)
    assert (await client.get(grants)).json()["published_version"] == 1

    await as_user(client, MEMBER)
    read = await client.get(f"{API}/artifacts/{artifact['id']}")
    assert read.status_code == 200, read.text
    assert (read.json()["access"], read.json()["published_version"]) == ("reader", 1)
    assert await _text(client, artifact["id"], 1) == DECK
    for version in (2, 3):
        later = await client.get(f"{API}/artifacts/{artifact['id']}/versions/{version}/content")
        assert later.status_code == 404, version
        assert "PELICANWALRUS" not in later.text and "NARWHALIBIS" not in later.text
    await as_user(client, ADMIN)
