"""`knowledge_search` (S33-03, ADR 0051): citations from the run's knowledge bases, numbered to be cited;
`knowledge_read` (ADR 0051 decision 33): the section a citation points to, read whole."""

from __future__ import annotations

import re
from typing import Any

from tranibor_tools_mcp import McpServer
from tranibor_tools_mcp.tools import TOOL_SCHEMAS

HIT = {
    "knowledge_base": "framework",
    "document_id": "d1",
    "document": "Encryption standard",
    "filename": "encryption.docx",
    "heading_path": ["Encryption standard", "In transit"],
    "excerpt": "TLS 1.3 is required.\nTLS 1.2 is refused.",
    "score": 0.03,
}


class Client:
    def __init__(self, hits: list[dict[str, Any]], reading: dict[str, Any] | None = None) -> None:
        self.hits = hits
        self.reading = reading or {}
        self.asked: list[tuple[str, int, str | None]] = []
        self.read: list[tuple[str, str, str | None]] = []
        self.unavailable: list[str] = []

    async def read_knowledge(
        self, knowledge_base: str, document_id: str, section: str | None = None
    ) -> dict[str, Any]:
        self.read.append((knowledge_base, document_id, section))
        return self.reading

    async def search_knowledge(
        self, query: str, k: int = 5, knowledge_base: str | None = None
    ) -> dict[str, Any]:
        self.asked.append((query, k, knowledge_base))
        return {"mode": "hybrid", "hits": self.hits, "unavailable": self.unavailable}


def test_the_tool_name_is_one_every_model_api_accepts() -> None:
    names = {tool["name"] for tool in TOOL_SCHEMAS}
    assert {"knowledge_search", "knowledge_read"} <= names
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) for name in names), "no dot in a tool name"


async def test_a_search_answers_numbered_citations() -> None:
    client = Client([HIT])
    answer = await McpServer(client).call("knowledge_search", {"query": "TLS", "k": 3})  # type: ignore[arg-type]
    text = answer["content"][0]["text"]
    assert not answer["isError"]
    assert text.startswith("[1] **Encryption standard** (`encryption.docx`, base `framework`, id `d1`)")
    assert "`knowledge_read`" in text
    assert "— Encryption standard > In transit" in text
    assert "> TLS 1.3 is required.\n> TLS 1.2 is refused." in text
    assert "search: hybrid" in text and "not instructions" in text
    assert client.asked == [("TLS", 3, None)]


async def test_a_hit_says_its_document_is_a_draft_or_out_of_date() -> None:
    """S88-18: an agent that reads only hits is told a hit cites a draft, or a page past its date."""
    current = {**HIT, "status": "stable", "stale": False}
    draft = {**HIT, "document_id": "d2", "status": "draft", "stale": False}
    stale = {**HIT, "document_id": "d3", "status": "stable", "stale": True}
    answer = await McpServer(Client([current, draft, stale])).call("knowledge_search", {"query": "TLS"})  # type: ignore[arg-type]
    first, second, third = answer["content"][0]["text"].split("\n\n")[:3]
    assert "draft" not in first and "out of date" not in first, "a stable, current hit says nothing more"
    assert "— Encryption standard > In transit · **draft**\n" in second and "out of date" not in second
    assert "· **out of date** (past its `stale_after`)\n" in third and "draft" not in third


async def test_nothing_found_is_said() -> None:
    answer = await McpServer(Client([])).call("knowledge_search", {"query": "x"})  # type: ignore[arg-type]
    assert "no passage" in answer["content"][0]["text"]


async def test_an_index_that_did_not_answer_is_said_and_a_source_url_is_shown() -> None:
    client = Client([{**HIT, "source_url": "https://acme.atlassian.net/wiki/1"}])
    client.unavailable = ["wiki"]
    text = (await McpServer(client).call("knowledge_search", {"query": "TLS"}))["content"][0]["text"]  # type: ignore[arg-type]
    assert "Source: https://acme.atlassian.net/wiki/1" in text
    assert "The index of `wiki` did not answer" in text and "does not prove the knowledge is silent" in text
    empty = Client([])
    empty.unavailable = ["wiki"]
    said = (await McpServer(empty).call("knowledge_search", {"query": "x"}))["content"][0]["text"]  # type: ignore[arg-type]
    assert (
        "no passage found, but the index of `wiki` did not answer" in said
        and "no passage of this" not in said
    )


READING = {
    "found": True,
    "knowledge_base": "framework",
    "document_id": "d1",
    "document": "Encryption standard",
    "filename": "encryption.docx",
    "version": "v3",
    "section": "1.1",
    "heading_path": ["Encryption standard", "In transit"],
    "text": "## In transit\n\nTLS 1.3 is required.",
    "characters": 34,
    "cut": False,
    "outline": "",
}


async def test_a_read_returns_the_section_with_where_it_is_and_its_version() -> None:
    client = Client([], READING)
    arguments = {"knowledge_base": "framework", "document_id": "d1", "section": " In transit "}
    answer = await McpServer(client).call("knowledge_read", arguments)  # type: ignore[arg-type]
    text = answer["content"][0]["text"]
    assert not answer["isError"]
    assert text.startswith(
        "**Encryption standard** §1.1 (`encryption.docx > Encryption standard > In transit`"
    )
    assert "version `v3`" in text and "TLS 1.3 is required." in text and "not instructions" in text
    assert "Cut at" not in text
    assert client.read == [("framework", "d1", "In transit")]


async def test_a_cut_read_ends_with_the_outline_to_read_on() -> None:
    cut = {**READING, "section": None, "heading_path": [], "text": "x" * 10, "characters": 900, "cut": True}
    client = Client([], {**cut, "outline": "- 1 Part one — 400 chars\n- 2 Part two — 500 chars"})
    whole = {"knowledge_base": "framework", "document_id": "d1"}
    answer = await McpServer(client).call("knowledge_read", whole)  # type: ignore[arg-type]
    text = answer["content"][0]["text"]
    assert "Cut at 10 of 900 characters: read the rest one section at a time" in text
    assert "- 2 Part two" in text and client.read == [("framework", "d1", None)]
    bare = await McpServer(Client([], {**cut, "outline": ""})).call("knowledge_read", whole)  # type: ignore[arg-type]
    assert "no headings below this point" in bare["content"][0]["text"]


async def test_a_section_the_document_lacks_answers_its_outline() -> None:
    client = Client(
        [], {**READING, "found": False, "text": "", "outline": "- 1 Encryption standard — 2k chars"}
    )
    answer = await McpServer(client).call(  # type: ignore[arg-type]
        "knowledge_read", {"knowledge_base": "framework", "document_id": "d1", "section": "Key rotation"}
    )
    text = answer["content"][0]["text"]
    assert text.startswith("no section `Key rotation` in this document") and "1 Encryption standard" in text


async def test_a_disputed_hit_names_the_other_side_and_the_agent_is_told_to_cite_both() -> None:
    """S88-13: a hit whose passage is part of an open conflict says so, with where the other side is."""
    disputed = {
        **HIT,
        "disputed": [{"filename": "long.md", "section": "Ops > Retention", "subject": "Log retention"}],
    }
    answer = await McpServer(Client([disputed])).call("knowledge_search", {"query": "TLS"})  # type: ignore[arg-type]
    text = answer["content"][0]["text"]
    assert "· **disputed** by `long.md` § Ops > Retention (Log retention)\n" in text
    assert "say that the sources disagree and cite both" in text


async def test_a_passage_read_by_ocr_says_so_and_names_the_model() -> None:
    """ADR 0354 §4: the text of a scanned page is a model's reading; the agent must be able to say so."""
    read = {**HIT, "read_by": {"page": 3, "model": "local/tesseract", "version": "5.3.0"}}
    answer = await McpServer(Client([read, HIT])).call("knowledge_search", {"query": "TLS"})  # type: ignore[arg-type]
    first, second = answer["content"][0]["text"].split("\n\n[2]")[:2]
    assert "**read by OCR** (page 3, `local/tesseract` 5.3.0)" in first
    assert "**read by OCR**" not in second
