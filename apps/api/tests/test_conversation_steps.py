# SPDX-License-Identifier: Apache-2.0
"""What a conversation shows of its work (S63-52): steps, numbered sources, proposals, reach.

Opt-in by `events` on the message (the stream stays as it was without it), journaled as labels and never
as content, read back on `GET /me/conversations/{id}`, numbered per turn so `[n]` in the answer means one
thing.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.services.conversation_steps import label_of

from .kits.conversation_knowledge import _bases, _tool_results
from .kits.conversations import ME, _open
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")


def _events(text: str) -> list[tuple[str, str, dict[str, Any]]]:
    """`(id, event, data)` of a server-sent stream, in order."""
    found: list[tuple[str, str, dict[str, Any]]] = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in fields:
            found.append((fields.get("id", ""), fields["event"], json.loads(fields.get("data", "{}"))))
    return found


SEARCH = {"query": "refund delay after return"}


async def _turn(client: AsyncClient, conversation: str, **body: Any) -> Any:
    return await client.post(f"{ME}/{conversation}/messages", json={"input": "How long is a refund?", **body})


async def _asked(client: AsyncClient, admin: str, upstream: Upstream, searches: int = 1) -> str:  # noqa: F811
    ids = await _bases()
    await _agent(client)
    step = upstream.model
    for _ in range(searches):
        step = step.call("knowledge_search", SEARCH)
    step.say_chunks("Refunds take ", "14 days [1].")
    return await _open("northwind", admin, installation_id=ids["installation"])


async def test_without_events_the_stream_has_no_new_event(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    conversation = await _asked(client, admin, upstream)
    names = [e[1] for e in _events((await _turn(client, conversation, stream=True)).text)]
    assert names[0] == "response.created" and names[-1] == "response.completed"
    assert set(names) <= {"response.created", "response.output_text.delta", "response.completed"}, names


async def test_with_events_a_step_is_started_then_done_before_the_answer(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    conversation = await _asked(client, admin, upstream)
    asked = {"stream": True, "events": ["steps", "sources"]}
    seen = _events((await _turn(client, conversation, **asked)).text)
    names = [e[1] for e in seen]
    steps = [e[2] for e in seen if e[1] == "step"]
    assert [s["state"] for s in steps] == ["started", "done"]
    assert steps[0]["id"] == steps[1]["id"] and steps[0]["kind"] == "knowledge"
    assert steps[0]["label"].startswith("Searching") and steps[1]["label"].startswith("Searched")
    sources = [e[2] for e in seen if e[1] == "source"]
    assert [(s["n"], s["kind"]) for s in sources] == [(1, "document")]
    assert sources[0]["title"] and sources[0]["url"] and sources[0]["read_at"]
    assert names.index("step") < names.index("source") < names.index("response.completed")
    assert "proposal" not in names, "proposals were not asked for"
    final = seen[-1][2]
    assert final["sources"][0]["n"] == 1 and final["reach"]["bases"] == 1


async def test_a_source_is_numbered_once_per_turn_and_the_result_carries_its_number(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    conversation = await _asked(client, admin, upstream, searches=2)
    answer = await _turn(client, conversation)
    assert answer.status_code == 200, answer.text
    first, second = _tool_results(upstream)[:2]
    assert "[1] " in first and "[1] " in second, "the same passage keeps its number within the turn"
    assert [s["n"] for s in answer.json()["sources"]] == [1]
    (_, opening) = upstream.model.requests[0]
    assert "square brackets" in opening["messages"][0]["content"]


async def test_the_journal_keeps_labels_and_never_content(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    conversation = await _asked(client, admin, upstream)
    assert (await _turn(client, conversation)).status_code == 200
    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(AgentSessionEvent.type, AgentSessionEvent.payload).where(
                    AgentSessionEvent.session_id == conversation,
                    AgentSessionEvent.type.like("turn.%"),
                )
            )
        ).all()
    kept = {t for t, _ in rows}
    assert {"turn.step", "turn.source", "turn.reach"} <= kept, kept
    dump = json.dumps([p for _, p in rows])
    assert "refunded within 14 days" not in dump, "what a document says is never journaled"


async def test_the_conversation_returns_the_steps_and_sources_of_each_answer(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    conversation = await _asked(client, admin, upstream)
    assert (await _turn(client, conversation)).status_code == 200
    read = (await client.get(f"{ME}/{conversation}")).json()
    answer = next(m for m in read["messages"] if m["role"] == "assistant")
    assert [s["state"] for s in answer["steps"]] == ["done"]
    assert [s["n"] for s in answer["sources"]] == [1]
    asking = next(m for m in read["messages"] if m["role"] == "user")
    assert asking["steps"] == [] and asking["sources"] == []


async def test_a_proposal_is_announced_when_asked_for() -> None:
    from tranibor_api.services.conversation_steps import TurnObserver

    sent: list[tuple[str, str]] = []

    async def emit(name: str, data: str) -> None:
        sent.append((name, data))

    class Record:
        id = "s"
        kind = "conversation"

    observer = TurnObserver(Record(), None, emit=emit, wants=frozenset({"proposal"}))  # type: ignore[arg-type]
    observer.proposed("act_1", "Order two laptops")
    observer._journal = _nothing  # type: ignore[method-assign]
    await observer._flush()
    assert [n for n, _ in sent] == ["proposal"]
    assert json.loads(sent[0][1]) == {"action_id": "act_1", "summary": "Order two laptops"}


async def _nothing(*_: Any, **__: Any) -> None:
    return None


def test_labels_say_what_is_happening_then_what_happened() -> None:
    doing = label_of("get_work_item", {"work_item": "REC-12"})
    done = label_of("get_work_item", {"work_item": "REC-12"}, "ok")
    assert (doing.kind, doing.text, done.text) == ("read", "Reading REC-12", "Read REC-12")
    web = label_of("web_fetch", {"url": "https://example.org/a/b"}, "x")
    assert (web.kind, web.text, web.url) == ("web", "Read example.org", "https://example.org/a/b")
    base = label_of("knowledge_search", {"base": "coach"}, None, bases={"coach": "Coach policies"})
    assert base.text == "Searching Coach policies"
    assert label_of("mystery", {}, None, title="Do it").text == "Do it"
