# SPDX-License-Identifier: Apache-2.0
"""What an answer says of its own making (S63-87): a connector's tool is named in its step, and each answer
carries what its turn cost (model, tokens, tool calls, money, time), read back from the journal."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.services.conversation_steps import connector_titles, label_of

from .kits.conversation_steps import events_of
from .kits.conversations import ME, _open
from .test_agent_sessions import ORG, Upstream, _agent, upstream  # noqa: F401


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    tools = [
        {
            "name": "get_unpaid_invoices",
            "description": "the unpaid customer invoices",
            "annotations": {"readOnlyHint": True},
            "inputSchema": {"type": "object", "properties": {"days": {"type": "integer"}}},
        }
    ]
    server = FakeMcpServer(tools=tools, token="ledger-key")
    server.answers["get_unpaid_invoices"] = "3 invoices are overdue."
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_LEDGER_KEY", "ledger-key")
    yield server


async def _conversation(client: AsyncClient, admin: str, upstream: Upstream) -> str:  # noqa: F811
    body = {"name": "ledger", "type": "mcp", "config": {"url": "https://ledger.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_LEDGER_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/ledger/discover")).status_code == 200
    opened = await client.patch(
        f"{ORG}/connectors/ledger/operations/get_unpaid_invoices", json={"policy": "allowed"}
    )
    assert opened.status_code == 200, opened.text
    await _agent(client, mcp_servers=[{"connector": "ledger", "tools": ["get_unpaid_invoices"]}])
    conversation = await _open("northwind", admin)
    upstream.model.call("ledger__get_unpaid_invoices", {"days": 30}).say("Three invoices are overdue.")
    return conversation


async def test_a_connector_tool_is_named_in_its_step_live_and_read_back(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    ledger: Any,
) -> None:
    conversation = await _conversation(client, admin, upstream)
    sent = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "Who is late?", "stream": True, "events": ["steps"]}
    )
    assert sent.status_code == 200, sent.text
    steps = [e[2] for e in events_of(sent.text) if e[1] == "step"]
    assert [(s["state"], s["label"]) for s in steps] == [
        ("started", "Reading ledger · get_unpaid_invoices"),
        ("done", "Read ledger · get_unpaid_invoices"),
    ]
    assert all("30" not in s["label"] for s in steps), "the call's arguments are never in its label"
    read = (await client.get(f"{ME}/{conversation}")).json()
    answer = next(m for m in read["messages"] if m["role"] == "assistant")
    assert [s["label"] for s in answer["steps"]] == ["Read ledger · get_unpaid_invoices"]


async def test_each_answer_carries_what_its_turn_cost(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    ledger: Any,
) -> None:
    conversation = await _conversation(client, admin, upstream)
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Who is late?"})
    assert said.status_code == 200, said.text
    model = said.json()["model"]
    assert model, "the answer names the model the conversation called"
    read = (await client.get(f"{ME}/{conversation}")).json()
    answer = next(m for m in read["messages"] if m["role"] == "assistant")
    usage = answer["usage"]
    assert usage is not None, "the turn's `turn.usage` row reaches the answer"
    assert usage["model"] == model and usage["tool_calls"] == 1
    assert usage["cost_usd"] is not None and usage["duration_s"] is not None
    assert usage["input_tokens"] >= 0 and usage["output_tokens"] >= 0
    assert usage["model_calls"] == 2, "the call that asked for the tool and the one that answered"
    assert usage["cache_read_tokens"] is not None and usage["cache_write_tokens"] is not None
    asking = next(m for m in read["messages"] if m["role"] == "user")
    assert asking["usage"] is None, "a question has no cost of its own"


async def test_an_answer_shows_the_last_context_of_its_turn_and_the_providers_model(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    ledger: Any,
) -> None:
    """S63-140: the turn's last `context.breakdown` row reaches the answer, and the model is the one the
    operator states behind the gateway's alias, not the alias another gateway gave it."""
    from sqlalchemy import select
    from tranibor_api.db.models import AgentSessionRecord, ModelCatalogueRow
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agent_sessions import journal
    from tranibor_api.services.model_catalogue import provider_model_of

    conversation = await _conversation(client, admin, upstream)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        row = (
            await session.execute(
                select(ModelCatalogueRow).where(
                    ModelCatalogueRow.org_id == record.org_id, ModelCatalogueRow.model_name == record.model
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = ModelCatalogueRow(org_id=record.org_id, model_name=record.model, updated_by="test")
            session.add(row)
        row.gateway_facts = {"provider_model": "anthropic/claude-sonnet-5-5"}
        await session.flush()
        assert await provider_model_of(session, record.org_id, "not-listed") is None
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Who is late?"})
    assert said.status_code == 200, said.text
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        for call, total in ((1, 900), (2, 1000)):
            sections = {"system": 100, "tools.mcp": total - 100}
            at = f"2026-12-13T12:00:0{call}+00:00"
            row_of = {"call": call, "at": at, "model": "m", "prompt_tokens": total, "sections": sections}
            await journal(session, record, "context.breakdown", row_of)
    read = (await client.get(f"{ME}/{conversation}")).json()
    usage = next(m for m in read["messages"] if m["role"] == "assistant")["usage"]
    assert usage["provider_model"] == "anthropic/claude-sonnet-5-5"
    assert usage["context"]["call"] == 2 and usage["context"]["prompt_tokens"] == 1000
    assert usage["context"]["sections"]["tools.mcp"] == 900


def test_a_need_tool_and_a_connector_tool_are_titled_by_their_two_names() -> None:
    titles = connector_titles(
        ["finance__get_unpaid_invoices", "ledger__get_aged_receivables", "knowledge_search"]
    )
    assert titles == {
        "finance__get_unpaid_invoices": "finance · get_unpaid_invoices",
        "ledger__get_aged_receivables": "ledger · get_aged_receivables",
    }
    done = label_of(
        "finance__get_unpaid_invoices",
        {"days": 30},
        "3 invoices",
        title=titles["finance__get_unpaid_invoices"],
        family="connector",
    )
    assert (done.kind, done.text) == ("read", "Read finance · get_unpaid_invoices")


def test_a_connector_tool_is_titled_by_the_name_people_read() -> None:
    titles = connector_titles(["ophelie__whoami", "finance__pay"], {"ophelie": "Keystone"})
    assert titles == {"ophelie__whoami": "Keystone · whoami", "finance__pay": "finance · pay"}


async def test_each_message_says_when_it_was_written(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    ledger: Any,
) -> None:
    conversation = await _conversation(client, admin, upstream)
    sent = await client.post(f"{ME}/{conversation}/messages", json={"input": "Who is late?"})
    assert sent.status_code == 200, sent.text
    read = (await client.get(f"{ME}/{conversation}")).json()
    asking, answer = read["messages"]
    assert asking["at"] and answer["at"], "both carry the journal's time"
    assert asking["at"] <= answer["at"], "the question was written before its answer was complete"


async def test_a_message_the_journal_cannot_date_has_no_time(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    ledger: Any,
) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    conversation = await _conversation(client, admin, upstream)
    sent = await client.post(f"{ME}/{conversation}/messages", json={"input": "Who is late?"})
    assert sent.status_code == 200, sent.text
    async with session_scope(orgs="*") as session:
        await session.execute(delete(AgentSessionEvent).where(AgentSessionEvent.session_id == conversation))
    read = (await client.get(f"{ME}/{conversation}")).json()
    assert [m["at"] for m in read["messages"]] == [None, None], "a legacy conversation reads, with no time"
