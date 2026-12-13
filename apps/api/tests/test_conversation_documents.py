# SPDX-License-Identifier: Apache-2.0
"""Ask writes a file and leaves it in the discussion (ADR 0293): under the answer that wrote it, private to
the person, erased with the discussion, and never a source, an input or one of the person's own files."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from pptx import Presentation

from .agent_scopes_kit import as_user
from .kits.ask_sources import _ask_turn, _told
from .kits.conversations import ME, _events, _record
from .kits.discussion_offers import ADMIN, MEMBER, _house, _offered, plugins  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401
from .test_discussion_files import _file_audit, _rows, _upload

DECK = "# Northwind\n\nWho we are\n\n# What we do\n\n- Trade the ZEBRAQUOKKA spice\n"
ASKED = {"filename": "Northwind: intro", "format": "pptx", "content": DECK}


async def _answer(client: AsyncClient, conversation: str, index: int = -1) -> dict[str, Any]:
    read = await client.get(f"{ME}/{conversation}")
    assert read.status_code == 200, read.text
    return [m for m in read.json()["messages"] if m["role"] == "assistant"][index]


async def _again(client: AsyncClient, upstream: Upstream, conversation: str, *calls: dict[str, Any]) -> None:
    script = upstream.model
    for arguments in calls:
        script = script.call("create_file", arguments)
    script.say("Done again.")
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Shorter"})
    assert said.status_code == 200, said.text


async def test_the_file_is_under_the_answer_and_downloads(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("create_file", ASKED))
    assert "create_file" in _offered(upstream, 0)
    (told,) = _told(upstream)
    assert told.startswith("Created `Northwind intro.pptx`"), told

    answer = await _answer(client, conversation)
    (file,) = answer["files"]
    assert (file["filename"], file["state"], file["kind"]) == ("Northwind intro.pptx", "ready", "document")
    (step,) = [s for s in answer["steps"] if s["label_key"] == "ask.step.create_file.done"]
    assert step["label"] == "Wrote Northwind: intro" and step["state"] == "done"

    served = await client.get(f"{ME}/{conversation}/files/{file['id']}/content")
    assert served.status_code == 200 and len(served.content) == file["size"]
    assert served.headers["content-disposition"] == "attachment; filename*=UTF-8''Northwind%20intro.pptx"
    assert served.headers["content-type"].endswith("presentationml.presentation")
    assert len(Presentation(io.BytesIO(served.content)).slides) == 2

    assert ("conversation.file.produce", file["id"]) in await _file_audit()
    assert (await _events(conversation)).count("turn.file") == 1


async def test_it_is_the_persons_alone_and_goes_with_the_discussion(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import ConversationSource, KnowledgeDocument

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("create_file", ASKED))
    ((file,),) = ((await _answer(client, conversation))["files"],)
    address = f"{ME}/{conversation}/files/{file['id']}/content"
    await as_user(client, MEMBER)
    assert (await client.get(address)).status_code == 404
    await as_user(client, ADMIN)
    other, _ = await _ask_turn(client, upstream)
    assert (await client.get(f"{ME}/{other}/files/{file['id']}/content")).status_code == 404

    assert (await client.delete(f"{ME}/{conversation}/files/{file['id']}")).status_code == 204
    assert (await _answer(client, conversation))["files"] == [], "erased: no longer shown"
    await _again(client, upstream, conversation, ASKED)
    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204
    assert await _rows(ConversationSource) == [] and await _rows(KnowledgeDocument) == []


async def test_what_ask_wrote_is_never_a_source_nor_one_of_the_persons_files(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import KnowledgeChunk
    from tranibor_api.services import discussion_files

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("create_file", ASKED))
    (file,) = (await _answer(client, conversation))["files"]
    assert await _rows(KnowledgeChunk) == [], "not indexed"
    assert (await client.get(f"{ME}/{conversation}/files")).json()["items"] == []
    named = await client.post(f"{ME}/{conversation}/messages", json={"input": "x", "files": [file["id"]]})
    assert named.status_code == 422, named.text

    # The person's own file opens the discussion's knowledge tools; the assistant's stays out of them.
    monkeypatch.setattr(discussion_files, "MAX_FILES", 1)
    assert (await _upload(client, conversation, "plan.md", b"# Plan\n\nPELICANWALRUS\n")).status_code == 201
    upstream.model.call("knowledge_search", {"query": "ZEBRAQUOKKA PELICANWALRUS"}).say("Found.")
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Search"})
    assert said.status_code == 200, said.text
    found = _told(upstream)[-1]
    assert "PELICANWALRUS" in found and "ZEBRAQUOKKA" not in found.replace("ZEBRAQUOKKA PELICANWALRUS", "")


async def test_the_same_file_again_is_one_file_and_a_new_content_is_a_new_one(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("create_file", ASKED), ("create_file", ASKED))
    (first,) = (await _answer(client, conversation))["files"]
    await _again(client, upstream, conversation, {**ASKED, "content": "# Northwind\n"})

    # "Shorter" has the previous content in view: the model's history keeps what it wrote.
    (_, sent) = upstream.model.requests[-2]
    written = [c for m in sent["messages"] for c in m.get("tool_calls") or []]
    assert any("ZEBRAQUOKKA" in c["function"]["arguments"] for c in written), written

    (second,) = (await _answer(client, conversation))["files"]
    assert second["filename"] == first["filename"] and second["id"] != first["id"]
    assert (await _answer(client, conversation, 0))["files"] == [first], "each version under its answer"


async def test_a_refusal_is_a_sentence_and_leaves_nothing(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import discussion_files

    monkeypatch.setattr(discussion_files, "MAX_PRODUCED", 1)
    await _house(client)
    conversation, _ = await _ask_turn(
        client,
        upstream,
        ("create_file", {**ASKED, "format": "pdf"}),
        ("create_file", {**ASKED, "format": "xlsx"}),
        ("create_file", {**ASKED, "content": "  "}),
        ("create_file", ASKED),
        ("create_file", {**ASKED, "filename": "Two"}),
    )
    told = _told(upstream)
    assert ["not created:" in t for t in told] == [True, True, True, False, True], told
    assert "pptx, docx, xlsx, md" in told[0] and "table" in told[1] and "maximum" in told[4]
    answer = await _answer(client, conversation)
    assert [f["filename"] for f in answer["files"]] == ["Northwind intro.pptx"]
    assert [s["state"] for s in answer["steps"]] == ["failed"] * 3 + ["done", "failed"]


async def test_only_ask_writes_files_and_only_where_the_person_sees_them(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_documents

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream)
    record = await _record(conversation)
    async with session_scope(orgs="*") as session:
        assert set(await conversation_documents.offered(session, record)) == {"create_file"}
        kept = await session.get(AgentSessionRecord, conversation)
        assert kept is not None
        kept.origin = {**(kept.origin or {}), "writes": False}
        assert await conversation_documents.offered(session, kept) == {}, "a read-only token"
        assert (await conversation_documents.call(session, kept, ASKED)).startswith("not created:")

    await _agent(client)
    from .kits.conversations import _open

    helper = await _open("northwind", ADMIN)
    async with session_scope(orgs="*") as session:
        assert await conversation_documents.offered(session, await _record(helper)) == {}, "another agent"


@pytest.mark.parametrize(
    ("asked", "kept"),
    [
        ("Deck", "Deck.pptx"),
        ("Deck.PPTX", "Deck.pptx"),
        ("Deck.docx", "Deck.pptx"),
        ("v1.2 notes", "v1.2 notes.pptx"),
        ("../../etc/passwd", "passwd.pptx"),
        ('a\r\nb: "c"', "a b c.pptx"),
        ("Présentation", "Présentation.pptx"),  # lang: fr-ok
        ("...", "document.pptx"),
        (None, "document.pptx"),
    ],
)
def test_the_name_is_safe_and_has_its_extension_once(asked: str | None, kept: str) -> None:
    from tranibor_api.services.conversation_documents import named

    assert named(asked, "pptx") == kept
