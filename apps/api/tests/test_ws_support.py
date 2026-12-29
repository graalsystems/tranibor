# SPDX-License-Identifier: Apache-2.0
"""The socket client of the tests says where the application stands when its bound runs out.

A bound that ran out named no cause: a slow runner and a handler that waits for something read the same.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from . import ws_support
from .ws_support import AsgiWebSocket

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


async def _waits_for_something_else(scope: dict[str, Any], receive: Receive, send: Send) -> None:
    await receive()
    await send({"type": "websocket.accept"})
    await asyncio.Event().wait()  # never set: the handler neither answers nor ends


@pytest.fixture(autouse=True)
def short_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ws_support, "TIMEOUT_S", 0.2)


async def test_a_silent_server_is_reported_with_where_its_handler_stands() -> None:
    socket = await AsgiWebSocket(_waits_for_something_else, "ws://test/socket").__aenter__()
    with pytest.raises(TimeoutError, match="the server sent nothing") as silent:
        await socket.receive_json()
    assert "_waits_for_something_else" in str(silent.value)
    assert "asyncio.Event().wait()" in str(silent.value)
    with pytest.raises(TimeoutError):
        await socket.hang_up()


async def test_a_handler_that_does_not_end_is_reported_with_where_it_stands_then_stopped() -> None:
    socket = await AsgiWebSocket(_waits_for_something_else, "ws://test/socket").__aenter__()
    with pytest.raises(TimeoutError, match="had not ended") as stuck:
        await socket.hang_up()
    assert "asyncio.Event().wait()" in str(stuck.value)
    assert socket._task is not None
    await asyncio.wait({socket._task}, timeout=1)
    assert socket._task.cancelled(), "the handler was left running after the test"


async def test_what_the_application_raised_still_reaches_the_test() -> None:
    async def breaks(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        await receive()
        await send({"type": "websocket.accept"})
        await receive()
        raise RuntimeError("the handler broke")

    socket = await AsgiWebSocket(breaks, "ws://test/socket").__aenter__()
    with pytest.raises(RuntimeError, match="the handler broke"):
        await socket.hang_up()
