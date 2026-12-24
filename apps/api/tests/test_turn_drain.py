# SPDX-License-Identifier: Apache-2.0
"""A process told to stop lets the running discussion turns end, takes no new one, and leaves a turn it
could not wait for in a state the person can take up again."""

from __future__ import annotations

import asyncio
import socket
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from httpx import AsyncClient
from tranibor_api.serve import _Draining
from tranibor_api.services import conversation_turns, turn_drain

from .kits.conversations import ME, _events, _open, _record, _say
from .kits.slow_model import _slow
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401


@pytest.fixture(autouse=True)
def _serving() -> Any:
    yield
    turn_drain.reset()


async def test_the_drain_waits_for_a_turn_that_ends_in_time() -> None:
    done = asyncio.get_running_loop().create_future()

    async def turn() -> None:
        await done

    task = asyncio.create_task(turn())
    conversation_turns.register_turn("c-ends", task)
    draining = asyncio.create_task(turn_drain.drain(10))
    await asyncio.sleep(0.3)
    assert not draining.done() and not task.done(), "the turn is left to run"
    done.set_result(None)
    assert await asyncio.wait_for(draining, 5) == 0, "nothing was cancelled"
    conversation_turns.forget_turn("c-ends", task)


async def test_a_server_told_to_stop_answers_until_its_turns_ended() -> None:
    app = FastAPI()

    @app.get("/alive")
    async def alive() -> dict[str, bool]:
        return {"draining": turn_drain.draining()}

    bound = socket.socket()
    bound.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{bound.getsockname()[1]}/alive"
    server = _Draining(uvicorn.Config(app, log_config=None, lifespan="off"))
    serving = asyncio.create_task(server.run_drained([bound]))
    release = asyncio.Event()
    turn = asyncio.create_task(release.wait())
    conversation_turns.register_turn("c-served", turn)
    try:
        async with httpx.AsyncClient(timeout=5) as http:
            while not server.started:
                await asyncio.sleep(0.05)
            server.should_exit = True
            await asyncio.sleep(0.8)
            assert not serving.done()
            assert (await http.get(url)).json() == {"draining": True}
        release.set()
        await asyncio.wait_for(serving, 10)
    finally:
        conversation_turns.forget_turn("c-served", turn)


async def test_a_turn_the_drain_cannot_wait_for_is_stopped_cleanly_and_no_new_one_is_taken(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    upstream.model.say("never read")
    transport = _slow(upstream, after=0)
    conversation = await _open("northwind", admin)
    turn = asyncio.ensure_future(_say(client, conversation, "Where is order 42?"))
    await asyncio.wait_for(transport.waiting.wait(), 10)

    assert await turn_drain.drain(0.1) == 1

    answered = await asyncio.wait_for(turn, 10)
    assert answered.json()["status"] == "failed"
    assert "restarted" in answered.json()["error"]["message"]
    record = await _record(conversation)
    assert record.turn_lease_until is None, "the discussion is not left locked"
    assert [m["role"] for m in record.messages][-2:] == ["user", "system"], "the question is kept"
    assert "turn.cancelled" in await _events(conversation)

    refused = await client.post(f"{ME}/{conversation}/messages", json={"input": "again"})
    assert refused.status_code == 503 and refused.json()["code"] == "api_restarting"
    assert (await client.get("/readyz")).status_code == 503
    turn_drain.reset()
    upstream.transport = None
