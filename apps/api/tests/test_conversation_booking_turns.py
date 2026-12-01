# SPDX-License-Identifier: Apache-2.0
"""Memory, launch and task calls booked through a REAL turn (S63-41).

`test_conversation_booking.py` proves `book_call` and `call_extra`; these tests prove the wiring: the scripted
model calls the tool in a turn of `POST .../messages`, so each fails when the wrapper around
`ConversationExtras.call` in `respond` is removed. A refused call is a 422 on the `tool.called` event.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.assistant_launches import (
    AUDIENCE,
    LAUNCH,
    bind_launch,
    install,
    installation_id,
    publish_review,
    set_groups,
)
from .kits.assistant_memory import _agent as _memory_agent
from .kits.assistant_memory import _assistant
from .kits.assistant_memory import _open as _open_memory
from .kits.assistant_memory import offline as memory_offline  # noqa: F401
from .kits.assistant_tasks import (  # noqa: F401
    ME,
    _ready,
    _subscriber,
    markets,
    offline,
)
from .kits.conversation_bases import _lines
from .kits.conversations import _open, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")


TOOL = f"launch__{LAUNCH}"
ARGUMENTS = {
    "title": "Review of the growth portfolio",
    "inputs": {"portfolio": "growth", "review_date": "2026-12-01"},
}


async def _bound(client: AsyncClient, project: dict[str, Any], offline_root: Path) -> None:
    await install(client, offline_root)
    await publish_review(client, project["id"])
    assert (await bind_launch(client)).status_code == 200
    await _agent(client)


async def _conversation() -> str:
    await set_groups("admin@northwind.dev", [AUDIENCE])
    return await _open("northwind", "admin@northwind.dev", installation_id=await installation_id())


async def _propose(client: AsyncClient, upstream: Upstream, conversation: str, arguments: Any) -> None:
    upstream.model.call(TOOL, arguments).say("I proposed the review; please confirm it.")
    answer = await _say(client, conversation, "Ask the review team to look at my growth portfolio.")
    assert answer.status_code == 200, answer.text


def _own(seen: dict[str, Any]) -> list[tuple[Any, ...]]:
    """The ledger lines of the conversation's own tools (the model's calls are on the ledger too)."""
    return [row[:3] for row in seen["ledger"] if row[1] == "conversation"]


async def test_a_memory_call_of_a_real_turn_is_booked(
    client: AsyncClient, admin: str, upstream: Upstream, memory_offline: Path
) -> None:
    await _memory_agent(client)
    conversation = await _open_memory(await _assistant(client))
    upstream.model.call("memory_search", {"space": "preferred_sources", "query": "x"}).call(
        "memory_search", {"space": "no_such_space", "query": "x"}
    ).say("Done.")
    said = await client.post(f"/api/v1/me/conversations/{conversation}/messages", json={"input": "Hi"})
    assert said.status_code == 200, said.text
    seen = await _lines(conversation)
    assert _own(seen) == [("tool", "conversation", "memory_search")] * 2
    assert [e[1:] for e in seen["events"] if e[0] == "tranibor.tool.called"] == [
        ("memory_search", 200),
        ("memory_search", 422),
    ], "the second call named a space that does not exist: the event says it failed"
    assert [r[2:] for r in seen["reads"]] == [
        ("memory_space", "preferred_sources"),
        ("memory_space", "no_such_space"),
    ], "one line per call, the space it named, never the query"
    assert seen["tool_calls"] == 2


async def test_a_launch_proposed_in_a_real_turn_is_booked_with_its_own_reads_line(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _bound(client, project, offline)
    conversation = await _conversation()
    await _propose(client, upstream, conversation, ARGUMENTS)
    seen = await _lines(conversation)
    assert _own(seen) == [("tool", "conversation", TOOL)]
    assert [e[1:] for e in seen["events"] if e[0] == "tranibor.tool.called"] == [(TOOL, 200)]
    assert [r[0] for r in seen["reads"]] == [LAUNCH], (
        "the launch's own line, not a second one from the booking"
    )
    assert seen["tool_calls"] == 1
    assert ARGUMENTS["title"] not in str(seen["reads"])


async def test_a_launch_refused_in_a_real_turn_is_a_422_on_the_event(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _bound(client, project, offline)
    conversation = await _conversation()
    await _propose(client, upstream, conversation, {"title": "", "inputs": {}})
    seen = await _lines(conversation)
    assert [e[1:] for e in seen["events"] if e[0] == "tranibor.tool.called"] == [(TOOL, 422)]


async def test_a_task_started_in_a_real_turn_is_booked_and_a_refusal_is_a_422(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, upstream: Upstream
) -> None:
    await _ready(client)
    mine = await _subscriber(client, app, "mine@northwind.dev")
    opened = await mine.post(f"{ME}/assistants/northwind/investment-assistant/conversations", json={})
    assert opened.status_code == 201, opened.text
    conversation = opened.json()["id"]
    upstream.model.call("run_task", {"task": "morning_brief"}).call(
        "run_task", {"task": "threshold_alert"}
    ).say("Done.")
    said = await mine.post(f"{ME}/conversations/{conversation}/messages", json={"input": "Brief me."})
    assert said.status_code == 200, said.text
    seen = await _lines(conversation)
    assert _own(seen) == [("tool", "conversation", "run_task")] * 2
    assert [e[1:] for e in seen["events"] if e[0] == "tranibor.tool.called"] == [
        ("run_task", 200),
        ("run_task", 422),
    ], "`threshold_alert` is a poll, not on demand: 'task not started' is a failed call"
    assert next(r[:4] for r in seen["reads"]) == ("task", "run_task", "task", "morning_brief")
    assert seen["tool_calls"] == 2
