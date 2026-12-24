# SPDX-License-Identifier: Apache-2.0
"""What bounds a conversation's turns (S63-04b, ADR 0134): real streaming, `max_turns`, `retention_until`,
compression, cancelling a turn, and two turns of one conversation at once.

Same model as `test_conversations.py`: a `FakeModelServer` (now streaming) behind a transport that books each
request on the `FakeGateway` key it carries. The slow tests wrap that transport so that a model call waits.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_core import utcnow

from .conftest import login, without_postgres
from .kits.conversations import ME, _events, _open, _record, _say
from .kits.slow_model import Slow, _slow  # noqa: F401
from .test_agent_sessions import Upstream, _agent, _key_rows, _ledger, upstream  # noqa: F401


def _sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


# ───────────────────────── streaming ─────────────────────────


async def test_a_turn_streams_one_delta_per_chunk_the_model_sent(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    upstream.model.say_chunks("Order ", "42 ", "shipped.")
    conversation = await _open("northwind", admin)
    streamed = await client.post(f"{ME}/{conversation}/messages", json={"input": "Where?", "stream": True})
    assert streamed.status_code == 200, streamed.text
    events = _sse(streamed.text)
    deltas = [data["delta"] for name, data in events if name == "response.output_text.delta"]
    assert deltas == ["Order ", "42 ", "shipped."], "one delta per chunk, in order"
    assert events[0][0] == "response.created" and events[-1][0] == "response.completed"
    assert events[-1][1]["output_text"] == "Order 42 shipped."
    (_, body) = upstream.model.requests[-1]
    assert body["stream"] is True, "the gateway was asked to stream"
    read = (await client.get(f"{ME}/{conversation}")).json()
    said = read["messages"][-1]
    usage = said.pop("usage")  # S63-87: what the turn cost, read from its `turn.usage` row
    at = said.pop("at")  # S63-101: when the answer was complete, from the journal
    assert isinstance(at, str) and at, at
    assert said == {
        "role": "assistant",
        "content": "Order 42 shipped.",
        "steps": [],
        "sources": [],
        "response": 1,
        "reach": None,
        "decisions": [],
        "artifacts": [],  # S95-03, ADR 0295 §5
        "images": [],
        "mentions": [],  # S63-170, ADR 0361
        "report": None,
        "phrase": None,  # S63-110
        "interfaces": [],  # S107-01, ADR 0353
    }
    assert usage is not None and usage["tool_calls"] == 0 and usage["cost_usd"] > 0, usage
    assert len(upstream.gateway.revoked) == 1 and upstream.gateway.keys == {}, "the turn's key ended"
    assert all(r.spend_usd > 0 for r in await _key_rows()), "the streamed usage was booked"


async def test_a_streamed_turn_keeps_its_tool_calls_journaled(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """The tool call is assembled from streamed fragments and goes through the loop, which journals it."""
    await _agent(client)
    upstream.model.call("lookup", {"order": 42}).say_chunks("Not ", "available.")
    conversation = await _open("northwind", admin)
    streamed = await client.post(f"{ME}/{conversation}/messages", json={"input": "Where?", "stream": True})
    events = _sse(streamed.text)
    assert [d["delta"] for n, d in events if n == "response.output_text.delta"] == ["Not ", "available."]
    assert "prompt.tool_refused" in await _events(conversation), "the call was seen whole by the loop"
    (_, second) = upstream.model.requests[-1]
    tool = [m for m in second["messages"] if m["role"] == "tool"]
    assert tool and "lookup" in tool[0]["content"]
    calling = next(m for m in second["messages"] if m.get("tool_calls"))
    assert calling["tool_calls"][0]["function"]["arguments"] == json.dumps({"order": 42})


async def test_a_streamed_call_cut_at_the_output_limit_is_not_run(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """The stream's own `finish_reason` reaches the loop (found in production on 2026-12-21: it read `stop`
    for every streamed answer, so a call cut in the middle of its arguments was handed to its tool)."""
    await _agent(client)
    upstream.model.call("lookup", '{"order": 4', cut=True).say_chunks("Shorter.")
    conversation = await _open("northwind", admin)
    streamed = await client.post(f"{ME}/{conversation}/messages", json={"input": "Where?", "stream": True})
    events = _sse(streamed.text)
    assert events[-1][0] == "response.completed" and events[-1][1]["output_text"] == "Shorter."
    journal = await _events(conversation)
    assert "prompt.output_cut" in journal and "prompt.tool_refused" not in journal, journal
    (_, second) = upstream.model.requests[-1]
    told = [m for m in second["messages"] if m["role"] == "tool"]
    assert told and "NOT called" in told[0]["content"], told


async def test_a_turn_that_asked_for_no_stream_still_streams_to_the_model(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """S63-158: every model call streams, so the 300 s wait counts between chunks, not over the whole answer
    (a non-streamed 32 000-token answer takes 250 to 320 s). The caller still gets one JSON answer, with its
    usage and the stream's own `finish_reason` (a cut call is still not run)."""
    await _agent(client)
    upstream.model.call("lookup", '{"order": 4', cut=True).say_chunks("Short", "er.")
    conversation = await _open("northwind", admin)
    answered = await client.post(f"{ME}/{conversation}/messages", json={"input": "Where?", "stream": False})
    assert answered.status_code == 200, answered.text
    assert answered.json()["output_text"] == "Shorter."
    assert [body.get("stream") for _, body in upstream.model.requests] == [True, True]
    assert all(body["stream_options"] == {"include_usage": True} for _, body in upstream.model.requests)
    assert "prompt.output_cut" in await _events(conversation)
    assert all(r.spend_usd > 0 for r in await _key_rows()), "the streamed usage was booked"


async def test_a_streamed_turn_cut_twice_fails_and_names_why(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """Two answers in a row cut at the output limit end the turn `failed` with `output_cut`, never an empty
    `completed` the console shows as nothing at all."""
    await _agent(client)
    upstream.model.call("lookup", '{"order": 4', cut=True).cut().say("never asked")
    conversation = await _open("northwind", admin)
    streamed = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "Where?", "stream": True, "detach": True}
    )
    events = _sse(streamed.text)
    assert events[-1][0] == "response.failed", events[-1]
    assert events[-1][1]["error"]["code"] == "output_cut", events[-1][1]
    assert len(upstream.model.requests) == 2, "the turn stopped at the second cut"
    assert (await _events(conversation)).count("prompt.output_cut") == 2


async def _usage_rows(conversation_id: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.payload)
            .where(AgentSessionEvent.session_id == conversation_id, AgentSessionEvent.type == "turn.usage")
            .order_by(AgentSessionEvent.seq)
        )
        return [dict(row) for row in rows.scalars()]


async def test_a_turn_that_ended_without_a_result_says_so_and_is_still_counted(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """S63-161: the turn cut twice at the output limit produced nothing, and cost what the provider billed:
    its `turn.usage` says `without_result`, and the conversation's spend and the ledger still count it. A
    turn with an answer does not say it."""
    await _agent(client)
    upstream.model.call("lookup", '{"order": 4', cut=True).cut().say("never asked")
    conversation = await _open("northwind", admin)
    failed = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "Where?", "stream": True, "detach": True}
    )
    (usage,) = await _usage_rows(conversation)
    name, event = _sse(failed.text)[-1]
    assert name == "response.failed" and event["error"]["code"] == "output_cut", event
    told = event["turn_usage"]  # the failure reaches the console WITH what it cost
    assert told["without_result"] is True and told["cost_usd"] == usage["cost_usd"] > 0, told
    assert usage["without_result"] is True, usage
    assert usage["cost_usd"] and usage["cost_usd"] > 0, usage
    assert (await _record(conversation)).cost_usd == pytest.approx(usage["cost_usd"]), "still counted"
    assert [e for e in await _ledger() if e.kind != "tool"], "and still on the ledger"

    upstream.model.say("Shipped.")
    answered = await client.post(f"{ME}/{conversation}/messages", json={"input": "Again?", "stream": True})
    assert _sse(answered.text)[-1][0] == "response.completed"
    first, second = await _usage_rows(conversation)
    assert first["without_result"] is True and second["without_result"] is False, (first, second)
    assert (await _record(conversation)).cost_usd == pytest.approx(first["cost_usd"] + second["cost_usd"])


async def test_a_streamed_turn_the_cap_refuses_is_409_before_the_stream(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin, max_turns=1)
    upstream.model.say("Ok.")
    assert (await _say(client, conversation, "One")).status_code == 200
    refused = await client.post(f"{ME}/{conversation}/messages", json={"input": "Two", "stream": True})
    assert refused.status_code == 409 and "turn" in refused.text.lower()
    # S63-47: the refusal names itself, so the console can say what to do in the person's language.
    assert refused.json()["code"] == "turn_limit_reached"


# ───────────────────────── max_turns, retention ─────────────────────────


async def test_the_turn_past_max_turns_is_refused_before_the_model(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    upstream.model.say("One.").say("Two.").say("Three.")
    conversation = await _open("northwind", admin, max_turns=2)
    assert (await _say(client, conversation, "a")).status_code == 200
    assert (await _say(client, conversation, "b")).status_code == 200
    calls, keys = len(upstream.model.requests), len(await _key_rows())
    refused = await _say(client, conversation, "c")
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "turn_limit_reached"
    assert len(upstream.model.requests) == calls and len(await _key_rows()) == keys, "no key, no call"
    assert (await _record(conversation)).turns == 2


async def test_retention_until_moves_forward_at_each_turn(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    upstream.model.say("One.").say("Two.")
    custom = await _open("northwind", admin, retention_days=10)
    default = await _open("northwind", admin)
    opened = (await _record(custom)).retention_until
    assert opened is not None, "set at the opening, so a conversation with no turn is purged too (S63-16)"
    await asyncio.sleep(0.05)
    await _say(client, custom, "a")
    first = (await _record(custom)).retention_until
    assert first is not None and first > opened
    assert (
        timedelta(days=9, hours=23)
        < first.replace(tzinfo=None) - utcnow().replace(tzinfo=None)
        < timedelta(days=10, hours=1)
    )
    await asyncio.sleep(0.05)
    await _say(client, custom, "b")
    second = (await _record(custom)).retention_until
    assert second is not None and second > first
    upstream.model.say("Three.")
    await _say(client, default, "a")
    kept = (await _record(default)).retention_until
    assert kept is not None
    assert (
        timedelta(days=29, hours=23)
        < kept.replace(tzinfo=None) - utcnow().replace(tzinfo=None)
        < timedelta(days=30, hours=1)
    )


# ───────────────────────── compression ─────────────────────────


async def test_a_long_history_is_summarised_and_the_model_gets_the_summary(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import conversation_turns

    monkeypatch.setattr(conversation_turns, "COMPRESS_AFTER_TOKENS", 300)
    await _agent(client)
    conversation = await _open("northwind", admin)
    for number in range(6):
        upstream.model.say(f"Answer {number} " + "y" * 200)
        sent = await _say(client, conversation, f"Question {number} " + "x" * 200)
        assert sent.status_code == 200, sent.text
    (_, body) = upstream.model.requests[-1]
    texts = [str(m["content"]) for m in body["messages"]]
    assert not any("Question 0" in t and not t.startswith("Summary") for t in texts), "old turns not resent"
    summary = [m for m in body["messages"] if m["role"] == "system" and m["content"].startswith("Summary")]
    assert len(summary) == 1 and "Question 0" in summary[0]["content"], "the model gets the summary"
    assert "Question 5" in texts[-1], "the latest turn is verbatim"
    assert [m["role"] for m in body["messages"]][:2] == ["system", "system"]
    assert "conversation.compressed" in await _events(conversation)
    read = (await client.get(f"{ME}/{conversation}")).json()
    said = [m["content"][:10] for m in read["messages"] if m["role"] == "user"]
    assert said == [f"Question {n}" for n in range(6)], "the person still reads the whole conversation"


async def test_compression_is_a_noop_under_the_threshold_and_keeps_the_latest_turns() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import KEEP_TURNS, compress_history

    record = AgentSessionRecord()
    record.messages = [{"role": "system", "content": "Be brief."}]
    assert not await compress_history(record, "hello")
    huge = "z" * 40_000
    for n in range(KEEP_TURNS):
        record.messages += [{"role": "user", "content": f"{huge}{n}"}, {"role": "assistant", "content": "ok"}]
    assert not await compress_history(record, "hi"), "the latest turns are never summarised"


def _history(turns: int, *, tool_chars: int = 0, text_chars: int = 40) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": "Be brief."}]
    for n in range(turns):
        messages.append({"role": "user", "content": f"Question {n} " + "q" * text_chars})
        if tool_chars:
            call = {
                "id": f"c{n}",
                "type": "function",
                "function": {"name": "read", "arguments": f'{{"id": "REC-{n}"}}'},
            }
            messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
            messages.append({"role": "tool", "tool_call_id": f"c{n}", "content": "r" * tool_chars})
        messages.append({"role": "assistant", "content": f"Answer {n} " + "a" * text_chars})
    return messages


async def test_old_tool_results_become_receipts_before_any_turn_is_dropped() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import KEEP_TURNS, compress_history

    record = AgentSessionRecord()
    record.messages = _history(8, tool_chars=4000)
    full = list(record.messages)
    done = await compress_history(record, "next")
    assert done.turns_summarised == 0, "the receipts were enough: no turn is dropped"
    assert done.receipts == 8 - KEEP_TURNS, "only turns older than the last four are receipted"
    tools = [m for m in record.messages if m["role"] == "tool"]
    assert [m["content"].startswith("[receipt: read(") for m in tools] == [True] * 4 + [False] * 4
    assert "REC-0" in tools[0]["content"] and "4000 characters" in tools[0]["content"]
    assert [m for m in record.messages if m["role"] != "tool"] == [m for m in full if m["role"] != "tool"]
    assert not record.archived_messages
    again = await compress_history(record, "next")
    assert not again, "a receipt is not receipted again"


async def test_the_last_four_turns_stay_verbatim_when_older_turns_are_dropped() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import KEEP_TURNS, compress_history

    record = AgentSessionRecord()
    record.messages = _history(9, text_chars=400)
    full = list(record.messages)
    done = await compress_history(record, "next", threshold=200)
    assert KEEP_TURNS == 4 and done.turns_summarised == 5
    assert record.messages[-2 * KEEP_TURNS :] == full[-2 * KEEP_TURNS :], "verbatim, to the byte"
    assert len(record.archived_messages) == 10, "the dropped turns are kept for display"


async def test_the_threshold_follows_the_window_with_a_floor() -> None:
    from tranibor_api.services.conversation_turns import (
        COMPRESS_AFTER_TOKENS,
        COMPRESS_CEILING_TOKENS,
        compression_threshold,
    )

    assert compression_threshold(None) == COMPRESS_AFTER_TOKENS == 6000
    assert compression_threshold(4000) == 6000, "a small window never lowers the floor"
    assert compression_threshold(50_000) == 25_000, "the share still rules a small window"
    assert compression_threshold(200_000) == COMPRESS_CEILING_TOKENS == 48_000


async def test_a_one_million_window_does_not_unbound_the_history() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import (
        COMPRESS_CEILING_TOKENS,
        COMPRESS_TARGET_SHARE,
        compress_history,
        compression_threshold,
        estimate_tokens,
    )

    threshold = compression_threshold(1_000_000)
    assert threshold == COMPRESS_CEILING_TOKENS, "was 500 000: compression never ran in production"
    record = AgentSessionRecord()
    record.messages = _history(30, text_chars=4000)
    assert estimate_tokens(record.messages) > threshold
    done = await compress_history(record, "next", threshold=threshold)
    assert done.turns_summarised > 0
    assert estimate_tokens(record.messages) <= threshold * COMPRESS_TARGET_SHARE, "down to the target"


async def test_after_a_compression_the_next_turns_do_not_compress_again() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import compress_history, compression_threshold

    threshold = compression_threshold(1_000_000)
    written: list[str] = []

    async def writer(earlier: str, transcript: str) -> str | None:
        written.append(transcript)
        return "A summary."

    record = AgentSessionRecord()
    record.messages = _history(30, text_chars=4000)
    first = await compress_history(record, "next", threshold=threshold, writer=writer)
    assert first.turns_summarised > 0 and len(written) == 1
    head = list(record.messages[:2])
    for n in range(2):
        record.messages += [
            {"role": "user", "content": f"More {n} " + "q" * 4000},
            {"role": "assistant", "content": f"Reply {n} " + "a" * 4000},
        ]
        again = await compress_history(record, "next", threshold=threshold, writer=writer)
        assert not again, "under the threshold: nothing is touched"
    assert len(written) == 1, "one summary, not one per turn"
    assert record.messages[:2] == head, "the cached prefix did not move"


async def test_the_summary_is_written_from_whole_messages() -> None:
    """A figure given in the middle of a long message reaches the model that summarises."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import compress_history

    said: list[str] = []

    async def writer(earlier: str, transcript: str) -> str | None:
        said.append(transcript)
        return "A summary."

    record = AgentSessionRecord()
    record.messages = _history(9, text_chars=400)
    record.messages[1]["content"] = "context " * 100 + "the budget is 4217 euros " + "context " * 100
    await compress_history(record, "next", threshold=200, writer=writer)
    assert "the budget is 4217 euros" in said[0]
    assert "characters left out" not in said[0], "nothing is cut while it all fits"


async def test_what_the_summary_is_written_from_is_bounded_and_the_long_messages_lose_their_middle() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import TRANSCRIPT_CHARS, compress_history

    said: list[str] = []

    async def writer(earlier: str, transcript: str) -> str | None:
        said.append(transcript)
        return "A summary."

    record = AgentSessionRecord()
    record.messages = _history(12, text_chars=40_000)
    record.messages[1]["content"] = "OPENING " + "q" * 40_000 + " CLOSING"
    record.messages[2]["content"] = "A short decision: ship on Friday."
    await compress_history(record, "next", threshold=200, writer=writer)
    assert len(said[0]) <= TRANSCRIPT_CHARS + 2_000, "the labels and markers, no more"
    assert "OPENING" in said[0] and "CLOSING" in said[0]
    assert "A short decision: ship on Friday." in said[0], "a short message stays whole"
    assert "characters left out" in said[0]


def _make_history(turns: int, script_chars: int) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": "Be brief."}]
    for n in range(turns):
        arguments = json.dumps({"title": f"Make {n}", "script": "print(1)\n" * (script_chars // 9)})
        call = {"id": f"m{n}", "type": "function", "function": {"name": "run_task", "arguments": arguments}}
        messages += [
            {"role": "user", "content": f"Question {n}"},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": f"m{n}", "content": "ok"},
            {"role": "assistant", "content": f"Answer {n}"},
        ]
    return messages


async def test_an_old_script_argument_becomes_a_receipt_the_latest_turns_keep_theirs() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_turns import KEEP_TURNS, compress_history

    record = AgentSessionRecord()
    record.messages = _make_history(8, script_chars=6000)
    full = list(record.messages)
    done = await compress_history(record, "next", threshold=9000)
    assert done.turns_summarised == 0 and done.receipts == 8 - KEEP_TURNS
    calls = [c for m in record.messages for c in (m.get("tool_calls") or [])]
    ids = [c["id"] for c in calls]
    older = [c for c in calls if c["id"] in ids[: len(ids) - KEEP_TURNS]]
    assert older, "the old turns that were not summarised away"
    for call in older:
        arguments = json.loads(call["function"]["arguments"])
        assert arguments["title"].startswith("Make"), "short strings stay"
        assert arguments["script"].startswith("[receipt: script of ")
        assert "kept with the artifact it made" in arguments["script"]
        assert call["function"]["name"] == "run_task"
    assert record.messages[-4 * KEEP_TURNS :] == full[-4 * KEEP_TURNS :], "the last turns are verbatim"
    for position, message in enumerate(record.messages):
        if message.get("role") == "tool":
            before = record.messages[position - 1]
            assert message["tool_call_id"] == before["tool_calls"][0]["id"], "a result follows its call"
    again = await compress_history(record, "next", threshold=9000)
    assert again.receipts == 0, "a receipt is not receipted again"


async def _window(model: str, tokens: int) -> None:
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(org_id=org.id, model_name=model, gateway_facts={"max_input_tokens": tokens})
        )


async def _seed_long_reads(conversation: str, turns: int) -> None:
    """Puts `turns` finished turns, each with a ~12k-character tool read, in front of the conversation."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.messages = [*(record.messages or []), *_history(turns, tool_chars=12_000)[1:]]


@pytest.mark.parametrize("window", [200_000, None])
async def test_a_large_window_keeps_a_long_tool_read_in_the_history(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    window: int | None,
) -> None:
    """Seven turns with a 12k-character read are over the 6k-token floor (3k tokens each) but under half
    of a 200k window: with the row nothing is dropped; the control, with no catalogue row, is compressed."""
    await _agent(client)
    conversation = await _open("northwind", admin)
    if window is not None:
        await _window((await _record(conversation)).model, window)
    await _seed_long_reads(conversation, 7)
    upstream.model.say("ok")
    assert (await _say(client, conversation, "One more question")).status_code == 200
    (_, body) = upstream.model.requests[-1]
    texts = [str(m["content"]) for m in body["messages"]]
    summaries = [t for t in texts if t.startswith("Summary")]
    events = await _events(conversation)
    summary_calls = [
        b for _, b in upstream.model.side_requests if b["metadata"]["purpose"] == "conversation_summary"
    ]
    if window is not None:
        assert any("Question 0 " in t for t in texts), "the oldest turn is still sent"
        assert [m for m in body["messages"] if m["role"] == "tool"] == [
            m for m in body["messages"] if m["role"] == "tool" and m["content"] == "r" * 12_000
        ], "no read was receipted"
        assert not summaries and "conversation.compressed" not in events and not summary_calls
    else:
        assert summaries and "conversation.compressed" in events, "without the window the floor compresses"
        assert not [m for m in body["messages"] if m["role"] == "user" and "Question 0 " in m["content"]]


async def test_the_summary_is_written_by_the_model_on_the_turns_key(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import conversation_turns

    monkeypatch.setattr(conversation_turns, "COMPRESS_AFTER_TOKENS", 300)
    await _agent(client)
    conversation = await _open("northwind", admin)
    for number in range(7):
        upstream.model.say(f"Answer {number} " + "y" * 200)
        if number == 6:
            upstream.model.say_for("conversation_summary", "The person asked six questions about orders.")
        assert (await _say(client, conversation, f"Question {number} " + "x" * 200)).status_code == 200
    asked = [
        (h, b) for h, b in upstream.model.side_requests if b["metadata"]["purpose"] == "conversation_summary"
    ]
    (headers, side) = asked[-1]
    assert side["metadata"] == {"purpose": "conversation_summary"}
    assert "Question 0" in side["messages"][1]["content"], (
        "the dropped turns are what it is asked to summarise"
    )
    turn_key = upstream.model.requests[-1][0]["authorization"]
    assert headers["authorization"] == turn_key, "on the turn's own key"
    (_, body) = upstream.model.requests[-1]
    summary = [m for m in body["messages"] if m["role"] == "system" and m["content"].startswith("Summary")]
    assert len(summary) == 1 and "(model-written)" in summary[0]["content"]
    assert "six questions about orders" in summary[0]["content"]
    assert "Question 6" in str(body["messages"][-1]["content"])


@pytest.mark.parametrize("failure", ["refused", "empty"])
async def test_a_summary_the_model_cannot_write_falls_back_to_the_cut(
    failure: str,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import conversation_turns

    monkeypatch.setattr(conversation_turns, "COMPRESS_AFTER_TOKENS", 300)
    await _agent(client)
    conversation = await _open("northwind", admin)
    for number in range(7):
        upstream.model.say(f"Answer {number} " + "y" * 200)
        if number == 6:
            if failure == "refused":
                upstream.model.say_for("conversation_summary", "no budget", status=400)
            else:
                upstream.model.say_for("conversation_summary", "  ")
        sent = await _say(client, conversation, f"Question {number} " + "x" * 200)
        assert sent.status_code == 200 and sent.json()["status"] == "completed", "the turn is not failed"
    assert any(b["metadata"]["purpose"] == "conversation_summary" for _, b in upstream.model.side_requests)
    (_, body) = upstream.model.requests[-1]
    summary = [m for m in body["messages"] if m["role"] == "system" and m["content"].startswith("Summary")]
    assert len(summary) == 1 and "cut, not model-written" in summary[0]["content"]
    assert "Question 0" in summary[0]["content"]


# ───────────────────────── cancel ─────────────────────────


async def test_cancel_stops_a_slow_turn_and_books_its_spend(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    # The first call asks for a tool the agent was not offered (journaled), the second hangs.
    upstream.model.call("lookup", {"order": 42}).say("never read")
    transport = _slow(upstream, after=1)
    conversation = await _open("northwind", admin)
    turn = asyncio.ensure_future(_say(client, conversation, "Where is order 42?"))
    await asyncio.wait_for(transport.waiting.wait(), 10)
    cancelled = await client.post(f"{ME}/{conversation}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    answer = await asyncio.wait_for(turn, 10)
    assert answer.status_code == 200
    assert answer.json()["status"] == "failed" and answer.json()["error"]["code"] == "cancelled"
    assert upstream.gateway.keys == {} and len(upstream.gateway.revoked) == 1, "the key is revoked"
    rows = await _key_rows()
    assert len(rows) == 1 and rows[0].revoked and rows[0].spend_usd > 0
    lines = [entry for entry in await _ledger() if entry.session_id == conversation]
    assert len(lines) == 1 and lines[0].cost_usd == pytest.approx(rows[0].spend_usd)
    events = await _events(conversation)
    assert "prompt.tool_refused" in events and "turn.cancelled" in events and "turn.ended" in events
    record = await _record(conversation)
    assert record.cost_usd > 0 and record.turn_lease_until is None
    # The half answer is not kept; the person's message is, with the platform's note of the stop.
    assert [m["role"] for m in (await client.get(f"{ME}/{conversation}")).json()["messages"]] == [
        "user",
        "note",
    ]
    # Nothing runs any more: cancelling again is a conflict, and the conversation takes its next turn.
    assert (await client.post(f"{ME}/{conversation}/cancel")).status_code == 409
    from tranibor_api.services.agent_sessions import set_model_transport

    set_model_transport(httpx.MockTransport(upstream.handle))
    upstream.model.say("Back.")
    assert (await _say(client, conversation, "Again")).json()["output_text"] == "Back."


async def _journal_step(conversation: str, label: str) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agent_sessions import journal

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        await journal(session, record, "turn.step", {"id": "step_1", "kind": "read", "label": label})


async def test_a_cancelled_turn_keeps_the_question_its_note_steps_and_title_and_try_again_replaces_it(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """Found in production on 2026-12-21: a turn cancelled while it read (the person opened another
    discussion) left the discussion empty and untitled, without the question it was asked. The question
    stays, a note says the turn stopped before its answer, the steps it made are shown on that note, the
    discussion takes its title from the question, and Try again (`replace_last`) replaces the stopped turn,
    note and all."""
    await _agent(client)
    upstream.model.call("lookup", {"order": 42}).say("never read")
    transport = _slow(upstream, after=1)
    conversation = await _open("northwind", admin)
    turn = asyncio.ensure_future(
        client.post(f"{ME}/{conversation}/messages", json={"input": "Where is order 42?", "stream": True})
    )
    await asyncio.wait_for(transport.waiting.wait(), 10)
    assert (await client.post(f"{ME}/{conversation}/cancel")).status_code == 200
    await asyncio.wait_for(turn, 10)
    # What the turn read before the stop, as the observer journals it (`turn.step`): the agent here is
    # offered no tool, so the row is written as a call it made would have written it.
    await _journal_step(conversation, "Read REC-12")
    read = (await client.get(f"{ME}/{conversation}")).json()
    question, note = read["messages"]
    assert (question["role"], question["content"]) == ("user", "Where is order 42?")
    assert question["at"], "the question is dated by its turn, as an answered one is"
    assert note["role"] == "note" and note["content"] == "Turn 1 was stopped before its answer."
    assert note["phrase"] == {"key": "note.stopped", "params": {"turn": "1"}}
    assert [step["label"] for step in note["steps"]] == ["Read REC-12"], "what the turn did before the stop"
    assert note["usage"] is not None and note["usage"]["cost_usd"] > 0, "what the stopped turn cost"
    assert read["title"] == "Where is order 42?", "titled from the question, as a finished turn is"
    from tranibor_api.services.agent_sessions import set_model_transport

    set_model_transport(httpx.MockTransport(upstream.handle))
    upstream.model.say("In the warehouse.")
    again = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "Where is order 42?", "replace_last": True}
    )
    assert again.status_code == 200 and again.json()["output_text"] == "In the warehouse.", again.text
    said = (await client.get(f"{ME}/{conversation}")).json()["messages"]
    assert [(m["role"], m["content"]) for m in said] == [
        ("user", "Where is order 42?"),
        ("assistant", "In the warehouse."),
    ], "Try again replaced the stopped turn and its note"
    (_, body) = upstream.model.requests[-1]
    assert [m["content"] for m in body["messages"] if m["role"] == "user"][-1:] == ["Where is order 42?"]
    assert not any("was stopped" in str(m.get("content")) for m in body["messages"])


async def test_a_stopped_turn_tells_the_next_turn_its_question_went_unanswered(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """The next message (not Try again) is sent after the stopped question and its note: the model reads
    what was asked and that it was never answered."""
    await _agent(client)
    upstream.model.say("never read")
    transport = _slow(upstream, after=0)
    conversation = await _open("northwind", admin)
    turn = asyncio.ensure_future(_say(client, conversation, "First question"))
    await asyncio.wait_for(transport.waiting.wait(), 10)
    assert (await client.post(f"{ME}/{conversation}/cancel")).status_code == 200
    await asyncio.wait_for(turn, 10)
    from tranibor_api.services.agent_sessions import set_model_transport

    set_model_transport(httpx.MockTransport(upstream.handle))
    upstream.model.say("Both answered.")
    assert (await _say(client, conversation, "Second question")).json()["output_text"] == "Both answered."
    (_, body) = upstream.model.requests[-1]
    sent = [
        (m["role"], m["content"])
        for m in body["messages"]
        if m["role"] != "system" or "stopped" in m["content"]
    ]
    assert sent[-3:] == [
        ("user", "First question"),
        ("system", "Note: Turn 1 was stopped before its answer."),
        ("user", "Second question"),
    ], sent


async def test_a_turn_the_activity_says_can_stop_is_stopped_by_the_route_its_contract_names(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    """#1942: `ActivityEntry.can_stop` on a `turn` is answered by `POST /me/conversations/{id}/cancel`,
    the entry's id being the conversation's; the contract says so, and that route stops it."""
    import tranibor_contracts as contracts

    openapi = contracts.load_openapi()
    can_stop = openapi["components"]["schemas"]["ActivityEntry"]["properties"]["can_stop"]["description"]
    assert "`POST /me/conversations/{id}/cancel`" in can_stop and "cancelMyConversationTurn" in can_stop
    route = openapi["paths"]["/me/conversations/{conversation_id}/cancel"]["post"]
    assert route["operationId"] == "cancelMyConversationTurn"

    await _agent(client)
    upstream.model.call("lookup", {"order": 42}).say("never read")
    transport = _slow(upstream, after=1)
    conversation = await _open("northwind", admin)
    turn = asyncio.ensure_future(_say(client, conversation, "Where is order 42?"))
    await asyncio.wait_for(transport.waiting.wait(), 10)
    for _ in range(100):  # the activity reads a turn as running by its committed lease
        if (await _record(conversation)).turn_lease_until is not None:
            break
        await asyncio.sleep(0.05)

    activity = "/api/v1/orgs/northwind/activity"
    listed = (await client.get(activity, params={"kind": "turn"})).json()
    (entry,) = [e for e in listed["in_flight"] if e["kind"] == "turn"]
    assert (entry["id"], entry["status"], entry["can_stop"]) == (conversation, "running", True)

    cancelled = await client.post(f"{ME}/{entry['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    answer = await asyncio.wait_for(turn, 10)
    assert answer.json()["status"] == "failed" and answer.json()["error"]["code"] == "cancelled"
    after = (await client.get(activity, params={"kind": "turn"})).json()
    assert [e["id"] for e in after["in_flight"]] == []
    (ended,) = [e for e in after["finished"] if e["id"] == conversation]
    assert (ended["status"], ended["can_stop"]) == ("cancelled", False)


async def test_cancel_is_the_openers_alone(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    assert (await client.post(f"{ME}/nope/cancel")).status_code == 404


# ───────────────────────── concurrency ─────────────────────────


@without_postgres
async def test_two_concurrent_turns_never_take_the_same_number(
    pg_app: Any,
    upstream: Upstream,  # noqa: F811
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Organization(slug="a", name="A"))
    transport = _slow(upstream, after=0, delay=1.5)
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "dev@a.test")
        await login(client, "admin@a.test")
        created = await client.post(
            "/api/v1/orgs/a/agents",
            json={
                "slug": "helper",
                "display_name": "helper",
                "spec": {"instructions": "Be brief.", "runtime": {"kind": "prompt"}},
            },
        )
        assert created.status_code == 201, created.text
        await login(client, "dev@a.test")
        upstream.model.say("First.").say("Second.")
        conversation = await _open("a", "dev@a.test")
        both = await asyncio.gather(_say(client, conversation, "x"), _say(client, conversation, "y"))
        assert sorted(r.status_code for r in both) == [200, 409], [r.text for r in both]
        assert transport.calls == 1, "the refused turn never reached the model"
        record = await _record(conversation)
        assert record.turns == 1 and record.turn_lease_until is None
        from sqlalchemy import select
        from tranibor_api.db.models import GatewayKeyRow

        async with session_scope(orgs="*") as session:
            runs = list((await session.execute(select(GatewayKeyRow.run_id))).scalars())
        assert runs == [f"turn:{conversation}:1"]
        # The lease is gone with the turn: the next one takes number 2.
        transport.after = 10
        assert (await _say(client, conversation, "z")).status_code == 200
        assert (await _record(conversation)).turns == 2
