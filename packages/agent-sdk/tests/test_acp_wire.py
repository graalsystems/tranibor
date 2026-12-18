"""What the SDK puts on the ACP wire: the names and the version a runner built on 0.x also reads."""

from __future__ import annotations

from pathlib import Path

import acp
from tranibor_agent_sdk.session import RunSession

from .fakes import FakeConn, make_session


def test_the_wire_protocol_version_stays_one() -> None:
    # ACP 1.x of the library speaks the same integer version as 0.12 did (ADR 0318): a runner that
    # negotiates `protocolVersion: 1` reaches an SDK agent built on either.
    assert acp.PROTOCOL_VERSION == 1


async def test_a_guarded_call_is_announced_and_reported_with_the_wire_names(tmp_path: Path) -> None:
    conn = FakeConn()
    session: RunSession = make_session(tmp_path, conn)

    async def action() -> str:
        return "ok"

    await session.guarded("read a file", "read", {"path": "a.txt"}, action)
    await session.say("hello")

    wire = [u.model_dump(by_alias=True, exclude_none=True) for u in conn.updates]
    assert wire[0] == {
        "sessionUpdate": "tool_call",
        "toolCallId": "sdk-1",
        "title": "read a file",
        "kind": "read",
        "status": "pending",
        "rawInput": {"path": "a.txt"},
    }
    assert [(w["sessionUpdate"], w.get("status")) for w in wire[1:-1]] == [
        ("tool_call_update", "in_progress"),
        ("tool_call_update", "completed"),
    ]
    assert wire[-1] == {
        "sessionUpdate": "agent_message_chunk",
        "content": {"type": "text", "text": "hello"},
    }
