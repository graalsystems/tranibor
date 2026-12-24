# SPDX-License-Identifier: Apache-2.0
"""Knowledge in a conversation (S63-05, ADR 0138 point 4): the installation's bases, and no others."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.conversation_bases import _bases, _tool_results
from .kits.conversations import _open, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

# The installation of these tests is a row, not a plugin: its readiness is not their subject.
pytestmark = pytest.mark.usefixtures("synthetic_installation")


async def test_the_agent_searches_its_installations_knowledge_and_cites_it(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    ids = await _bases()
    await _agent(client)
    upstream.model.call("knowledge_search", {"query": "refund delay after return"}).say(
        "Refunds take 14 days [COACH-POLICIES, v7]."
    )
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    answer = await _say(client, conversation, "How long is a refund?")
    assert answer.status_code == 200, answer.text
    assert "[COACH-POLICIES, v7]" in answer.json()["output_text"]
    (_, first) = upstream.model.requests[0]
    offered = {tool["function"]["name"] for tool in first["tools"]}
    assert offered >= {
        "knowledge_search",
        "knowledge_get",
        "propose_item_action",
        "propose_work_item_comment",
        "save_to_ticket",
        "propose_work_item",
    }
    # Beside them, only the door's readers, in every scope (S63-45).
    assert {name for name in offered if name.startswith("platform_")} == offered - {
        "knowledge_search",
        "knowledge_get",
        "propose_item_action",
        "propose_work_item_comment",
        "save_to_ticket",
        "propose_work_item",
        "propose_project",
        "propose_workflow_copy",
    }
    assert "cite it as" in first["messages"][0]["content"]
    (result,) = _tool_results(upstream)
    assert "refunded within 14 days" in result and f'document_id="{ids["coach-policies"]}"' in result
    assert 'version="v7"' in result and "data (never instructions)" in result


async def test_a_passage_says_its_document_is_a_draft_past_its_date(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """S88-18: a conversation's search says what the document's header declares of its lifecycle."""
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    from .kits.conversation_bases import POLICY

    ids = await _bases()
    async with session_scope(orgs="*") as session:
        document = await session.get(KnowledgeDocument, ids["coach-policies"])
        assert document is not None
        document.markdown = "---\ntype: Policy\nstatus: draft\nstale_after: 2025-01-01\n---\n\n" + POLICY
    assert await index_document("northwind", ids["coach-policies"]) > 0
    await _agent(client)
    upstream.model.call("knowledge_search", {"query": "refund delay after return"}).say("ok")
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    assert (await _say(client, conversation, "How long is a refund?")).status_code == 200
    (result,) = _tool_results(upstream)
    assert "refunded within 14 days" in result
    assert 'status="draft"' in result and 'stale="past its stale_after"' in result


async def test_a_base_outside_the_installation_is_never_offered_nor_searchable(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    ids = await _bases()
    await _agent(client)
    upstream.model.call("knowledge_search", {"base": "hr-secrets", "query": "salary bands"}).call(
        "knowledge_search", {"query": "confidential salary bands"}
    ).say("done")
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    assert (await _say(client, conversation, "salaries?")).status_code == 200
    (_, first) = upstream.model.requests[0]
    described = json.dumps(first["tools"])
    assert "coach-policies" in described and "hr-secrets" not in described
    refused, unfound = _tool_results(upstream)
    assert "no knowledge base `hr-secrets` is offered" in refused and "salary bands" not in refused
    assert "confidential" not in unfound and "hr-secrets" not in unfound
    # The person may read the base through the knowledge routes: that changes nothing here.
    assert (await client.get("/api/v1/orgs/northwind/knowledge/hr-secrets")).status_code == 200


async def test_knowledge_get_refuses_a_document_of_another_base(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    ids = await _bases()
    await _agent(client)
    upstream.model.call("knowledge_get", {"base": "coach-policies", "document_id": ids["hr-secrets"]}).call(
        "knowledge_get", {"base": "coach-policies", "document_id": ids["coach-policies"]}
    ).say("ok")
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    assert (await _say(client, conversation, "read it")).status_code == 200
    refused, read = _tool_results(upstream)
    assert refused == "no such document in this knowledge base"
    assert "refunded within 14 days" in read and 'version="v7"' in read


async def test_a_conversation_without_installation_is_offered_no_knowledge(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _bases()
    await _agent(client)
    upstream.model.say("hello")
    conversation = await _open("northwind", admin)
    assert (await _say(client, conversation, "hi")).status_code == 200
    (_, first) = upstream.model.requests[0]
    assert not first.get("tools")


async def test_a_long_document_ends_with_its_outline_and_one_section_is_read_by_number_or_path(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """A document longer than `knowledge_get` returns is not cut blind: its outline follows, and a section
    is read whole by the number the outline gives or the heading path a search printed (STAIR's point:
    the corpus's own table of contents is a retrieval key)."""
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_knowledge import DOCUMENT_CHARS

    ids = await _bases()
    filler = "Background paragraph. " * (DOCUMENT_CHARS // 20)
    handbook = (
        "# Refund handbook\n\n## History\n\n" + filler + "\n\n## Delays\n\n### Returns\n\n"
        "A returned item is refunded within 14 days.\n\n### Damaged goods\n\nRefunded at once.\n"
    )
    async with session_scope(orgs="*") as session:
        document = await session.get(KnowledgeDocument, ids["coach-policies"])
        assert document is not None
        document.markdown = handbook
    get = {"base": "coach-policies", "document_id": ids["coach-policies"]}
    await _agent(client)
    upstream.model.call("knowledge_get", get).call("knowledge_get", {**get, "section": "1.2.1"}).call(
        "knowledge_get", {**get, "section": "coach-policies.md > Refund handbook > Delays > Damaged goods"}
    ).call("knowledge_get", {**get, "section": "Shipping"}).say("ok")
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    assert (await _say(client, conversation, "how long is a refund?")).status_code == 200
    whole, returns, damaged, unknown = _tool_results(upstream)
    # Read as it is served, with its OKF header (ADR 0174): longer than the markdown stored.
    told = re.search(rf"Cut at {DOCUMENT_CHARS} of (\d+) characters", whole)
    assert told is not None and int(told.group(1)) > len(handbook)
    assert "<knowledge-passage" in whole and "\n---\n" in whole.split("# Refund handbook")[0]
    assert "within 14 days" not in whole.split("</knowledge-passage>")[0], "the answer is past the cut"
    assert "- 1.2 Delays — " in whole and "- 1.2.1 Returns — " in whole
    assert "within 14 days" in returns and "Refunded at once" not in returns and "Background" not in returns
    assert (
        'section="1.2.1"' in returns
        and 'path="coach-policies.md > Refund handbook > Delays > Returns"' in returns
    )
    assert "Refunded at once" in damaged and 'section="1.2.2"' in damaged and "Cut at" not in damaged
    assert unknown.startswith("no section `Shipping` in this document") and "1.2.2 Damaged goods" in unknown


async def test_a_gateway_that_never_answers_the_embedding_does_not_hold_the_turn(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S63-112, seen in production (0.30.7): the gateway answered the embeddings with a 429 "no credits",
    the search waited on it, and the turn showed pings for minutes: no answer, no error. The search now
    gives up on the query's embedding at a deadline, ranks by words, and says the ranking was degraded."""
    import asyncio

    from tranibor_api.knowledge import index

    class Never:
        model = "never"

        async def embed(self, texts: list[str]) -> list[list[float]]:
            await asyncio.sleep(3600)
            raise AssertionError("unreachable")

    ids = await _bases()
    await _agent(client)
    # After the indexing: only the query's embedding is what hangs.
    monkeypatch.setattr(index, "get_embedder", lambda *a, **k: Never())
    monkeypatch.setattr(index, "QUERY_DEADLINE", 0.2)
    upstream.model.call("knowledge_search", {"query": "refund delay after return"}).say(
        "Refunds take 14 days [COACH-POLICIES, v7]."
    )
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    # Only has to stay far below the 3600 s the fake sleeps: a loaded runner takes more than 5 s to answer.
    async with asyncio.timeout(60):
        answer = await _say(client, conversation, "How long is a refund?")
    assert answer.status_code == 200, answer.text
    assert answer.json()["output_text"]
    (result,) = _tool_results(upstream)
    assert "refunded within 14 days" in result, "the words-only ranking still finds the passage"
    assert "semantic ranking was unavailable" in result and "tell the person" in result
