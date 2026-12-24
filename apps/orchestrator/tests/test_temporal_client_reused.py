"""The orchestrator's starts and signals share one Temporal connection: the catch-up asks for a start per
open work item, every minute."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest


async def test_one_connection_for_every_call_and_a_failed_one_is_not_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_core import temporal_connection
    from tranibor_orchestrator import train_client

    opened: list[object] = []
    refuse = [True]

    async def connect(address: str, namespace: str, **_: Any) -> object:
        await asyncio.sleep(0)
        if refuse.pop() if refuse else False:
            raise ConnectionError("no server")
        opened.append(object())
        return opened[-1]

    monkeypatch.setattr(temporal_connection, "connect_temporal", connect)
    with pytest.raises(ConnectionError):
        await train_client._connect()

    together = await asyncio.gather(*(train_client._connect() for _ in range(5)))
    later = await train_client._connect()

    assert len(opened) == 1
    assert {id(c) for c in [*together, later]} == {id(opened[0])}
