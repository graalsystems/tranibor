# SPDX-License-Identifier: Apache-2.0
"""Retry and Edit last (S63-54): `ConversationMessageCreate.replace_last` cuts the conversation back to its
last message of the person before the turn, and `GET` says while a turn holds the conversation.

The journal and the ledger keep the replaced turn; what the person reads does not.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.db.models import AgentSessionEvent, AgentSessionRecord
from tranibor_api.db.session import session_scope
from tranibor_core import utcnow

from .kits.conversation_bases import _bases
from .kits.conversations import ME, _open
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")


async def _said(client: AsyncClient, conversation: str) -> list[tuple[str, str]]:
    read = (await client.get(f"{ME}/{conversation}")).json()
    return [(m["role"], m["content"]) for m in read["messages"]]


async def test_edit_last_replaces_the_last_exchange_and_keeps_the_rest(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    upstream.model.say("First answer.").say("Old answer.").say("New answer.")
    assert (await client.post(f"{ME}/{conversation}/messages", json={"input": "one"})).status_code == 200
    assert (await client.post(f"{ME}/{conversation}/messages", json={"input": "two"})).status_code == 200
    edited = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "two, better put", "replace_last": True}
    )
    assert edited.status_code == 200, edited.text
    assert await _said(client, conversation) == [
        ("user", "one"),
        ("assistant", "First answer."),
        ("user", "two, better put"),
        ("assistant", "New answer."),
    ]
    # The model saw the history without the replaced exchange.
    (_, last) = upstream.model.requests[-1]
    texts = [str(m.get("content")) for m in last["messages"]]
    assert "two" not in texts and "Old answer." not in texts and "two, better put" in texts


async def test_without_replace_last_the_exchange_is_kept(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    upstream.model.say("A.").say("B.")
    await client.post(f"{ME}/{conversation}/messages", json={"input": "one"})
    await client.post(f"{ME}/{conversation}/messages", json={"input": "one"})
    assert [r for r, _ in await _said(client, conversation)] == ["user", "assistant"] * 2


async def test_the_journal_and_the_count_of_turns_keep_the_replaced_turn(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    upstream.model.say("Old.").say("New.")
    await client.post(f"{ME}/{conversation}/messages", json={"input": "q"})
    await client.post(f"{ME}/{conversation}/messages", json={"input": "q", "replace_last": True})
    async with session_scope(orgs="*") as session:
        started = (
            await session.execute(
                select(AgentSessionEvent.type).where(
                    AgentSessionEvent.session_id == conversation, AgentSessionEvent.type == "turn.started"
                )
            )
        ).all()
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
    assert len(started) == 2, "the first turn stays in the journal"
    assert record.turns == 2, "and in the count: it happened and was paid for"


async def test_replace_last_on_a_conversation_with_nothing_to_replace_is_refused(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    refused = await client.post(f"{ME}/{conversation}/messages", json={"input": "q", "replace_last": True})
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "nothing_to_replace", "S63-110: a stable code, for the console's message"


async def test_a_message_to_a_closed_conversation_is_refused_with_a_stable_code(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    """S63-110: the 409 of a closed or expired discussion named no code, so the console said the generic."""
    await _agent(client)
    conversation = await _open("northwind", admin)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.status = "closed"
        record.reason = "expired"
    refused = await client.post(f"{ME}/{conversation}/messages", json={"input": "q"})
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "conversation_closed"


async def test_replace_last_is_refused_while_a_turn_holds_the_conversation(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    upstream.model.say("A.")
    await client.post(f"{ME}/{conversation}/messages", json={"input": "q"})
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.turn_lease_until = utcnow() + timedelta(minutes=5)
    refused = await client.post(f"{ME}/{conversation}/messages", json={"input": "q", "replace_last": True})
    assert refused.status_code == 409, refused.text
    assert [r for r, _ in await _said(client, conversation)] == ["user", "assistant"], "nothing was cut"


@pytest.mark.parametrize("mode", [{"detach": True}, {"stream": False}])
async def test_a_replace_that_is_refused_after_the_request_keeps_the_old_exchange(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
    mode: dict[str, bool],
) -> None:
    """S63-95: the cut used to be committed before the turn was admitted; a turn refused later (here, the
    conversation's budget is spent) then left the person without their last exchange."""
    await _agent(client)
    conversation = await _open("northwind", admin)
    upstream.model.say("Old answer.")
    assert (await client.post(f"{ME}/{conversation}/messages", json={"input": "two"})).status_code == 200
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.cost_usd = record.max_usd if record.max_usd is not None else 1_000_000.0
        record.max_usd = record.cost_usd
    body: dict[str, Any] = {"input": "two, better put", "replace_last": True, "stream": False, **mode}
    refused = await client.post(f"{ME}/{conversation}/messages", json=body)
    assert refused.status_code == 409, refused.text
    assert await _said(client, conversation) == [("user", "two"), ("assistant", "Old answer.")]


async def test_get_says_until_when_a_turn_holds_the_conversation(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    assert (await client.get(f"{ME}/{conversation}")).json()["turn_lease_until"] is None
    until = utcnow() + timedelta(minutes=5)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.turn_lease_until = until
    read: dict[str, Any] = (await client.get(f"{ME}/{conversation}")).json()
    assert read["turn_lease_until"] is not None
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.turn_lease_until = utcnow() - timedelta(minutes=1)
    assert (await client.get(f"{ME}/{conversation}")).json()["turn_lease_until"] is None, (
        "a past lease is none"
    )


async def test_the_steps_of_the_answers_that_follow_a_replaced_turn_are_still_attached(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """The journal keeps the replaced turn's steps; matching answers to turns must skip it, not stop at it."""
    ids = await _bases()
    await _agent(client)
    search = {"query": "refund delay after return"}
    upstream.model.call("knowledge_search", search).say("Old [1].")
    upstream.model.call("knowledge_search", search).say("New [1].")
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    await client.post(f"{ME}/{conversation}/messages", json={"input": "refund?"})
    await client.post(f"{ME}/{conversation}/messages", json={"input": "refund?", "replace_last": True})
    answer = next(
        m for m in (await client.get(f"{ME}/{conversation}")).json()["messages"] if m["role"] == "assistant"
    )
    assert answer["content"] == "New [1]."
    assert [s["state"] for s in answer["steps"]] == ["done"] and [s["n"] for s in answer["sources"]] == [1]


async def test_an_answer_carries_the_number_feedback_takes_even_after_a_replacement(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    upstream.model.say("A.").say("B old.").say("B new.")
    await client.post(f"{ME}/{conversation}/messages", json={"input": "one"})
    await client.post(f"{ME}/{conversation}/messages", json={"input": "two"})
    await client.post(f"{ME}/{conversation}/messages", json={"input": "two", "replace_last": True})
    read = (await client.get(f"{ME}/{conversation}")).json()
    answers = [(m["content"], m["response"]) for m in read["messages"] if m["role"] == "assistant"]
    assert answers == [("A.", 1), ("B new.", 3)]
    rated = await client.post(
        f"{ME}/{conversation}/feedback", json={"rating": "up", "response": 3, "comment": "good"}
    )
    assert rated.status_code == 200, rated.text
    assert (rated.json()["rating"], rated.json()["response"]) == ("up", 3)
    unknown = await client.post(f"{ME}/{conversation}/feedback", json={"rating": "up", "response": 4})
    assert unknown.status_code == 422, "only the answers that exist can be rated"
