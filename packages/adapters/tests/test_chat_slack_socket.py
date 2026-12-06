# SPDX-License-Identifier: Apache-2.0
"""Slack's Socket Mode loop (S89-65, ADR 0271 §6): acknowledgement first, the address vetted, a backoff that a
`hello` resets, and no token anywhere but in the call that opens the connection."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from tranibor_adapters.chat import slack_socket as sock
from tranibor_adapters.errors import ConfigurationError
from tranibor_contracts import ChatEvent

INSTANCE = "https://slack.com/T0NORTH"
TOKEN = "xapp-1-A0-1-topsecret"  # not a credential


def event_envelope(envelope_id: str = "e1", team: str = "T0NORTH") -> str:
    return json.dumps(
        {
            "envelope_id": envelope_id,
            "type": "events_api",
            "payload": {
                "team_id": team,
                "type": "event_callback",
                "event_id": "Ev1",
                "event": {"type": "app_mention", "user": "U1", "text": "hi", "channel": "C1"},
            },
        }
    )


class Wire:
    def __init__(self, log: list[str], *incoming: str) -> None:
        self.log, self.incoming, self.sent = log, list(incoming), []

    async def recv(self) -> str:
        if not self.incoming:
            raise sock.SocketClosedError("closed")
        return self.incoming.pop(0)

    async def send(self, data: str) -> None:
        self.sent.append(data)
        self.log.append("ack")


class Sink:
    def __init__(self, log: list[str]) -> None:
        self.log, self.events, self.refusals, self.ignores = log, [], [], 0

    async def event(self, event: ChatEvent) -> None:
        self.log.append("event")
        self.events.append(event)

    async def ignored(self) -> None:
        self.ignores += 1

    async def refused(self, reason: str) -> None:
        self.refusals.append(reason)


async def drive(
    wires: list[Wire], sink: Sink, *, opener: Any = None, sleeps: list[float] | None = None, ticks: int = 40
) -> None:
    queue = list(wires)

    @asynccontextmanager
    async def connect(address: str) -> AsyncIterator[Wire]:
        if not queue:
            raise OSError("down")
        yield queue.pop(0)

    async def open_one(token: str) -> str:
        return "wss://wss-primary.slack.com/link"

    async def sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)
        await asyncio.sleep(0)

    task = asyncio.create_task(
        sock.serve(
            app_token=TOKEN,
            connector="slack-main",
            instance=INSTANCE,
            sink=sink,
            connect=connect,
            opener=opener or open_one,
            sleep=sleep,
            rng=lambda: 0.0,
        )
    )
    for _ in range(ticks):
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_the_acknowledgement_is_sent_before_the_event_is_handed_over() -> None:
    log: list[str] = []
    wire = Wire(log, '{"type":"hello"}', event_envelope())
    sink = Sink(log)
    await drive([wire], sink)
    assert wire.sent == ['{"envelope_id": "e1"}']
    assert log[:2] == ["ack", "event"]
    assert sink.events[0].event_id == "Ev1" and TOKEN not in sink.events[0].model_dump_json()


async def test_an_envelope_whose_acknowledgement_cannot_be_sent_is_not_processed() -> None:
    log: list[str] = []

    class Broken(Wire):
        async def send(self, data: str) -> None:
            raise sock.SocketClosedError("gone")

    sink = Sink(log)
    await drive([Broken(log, event_envelope())], sink)
    assert sink.events == []  # Slack redelivers what it was not told we got


async def test_a_sink_that_fails_does_not_end_the_connection() -> None:
    log: list[str] = []

    class Failing(Sink):
        async def event(self, event: ChatEvent) -> None:
            raise RuntimeError("database down")

    wire = Wire(log, event_envelope("a"), event_envelope("b"))
    await drive([wire], Failing(log))
    assert [json.loads(s)["envelope_id"] for s in wire.sent] == ["a", "b"]


async def test_other_workspace_refused_buttons_and_commands_do_not_route() -> None:
    log: list[str] = []
    button = json.dumps(
        {
            "envelope_id": "b",
            "type": "interactive",
            "payload": {"type": "block_actions", "team": {"id": "T0NORTH"}},
        }
    )
    command = json.dumps({"envelope_id": "c", "type": "slash_commands", "payload": {}})
    wire = Wire(log, event_envelope("x", team="T0ELSE"), button, command, "not json", "[]")
    sink = Sink(log)
    await drive([wire], sink)
    assert sink.events == [] and sink.refusals == ["foreign_instance"] and sink.ignores == 1
    assert [json.loads(s)["envelope_id"] for s in wire.sent] == ["x", "b"]


async def test_a_disconnect_reconnects_and_a_failure_backs_off_until_a_hello() -> None:
    log: list[str] = []
    sleeps: list[float] = []
    hello = '{"type":"hello"}'
    # An envelope after the disconnect frame on the same connection is not read: Slack is moving us elsewhere.
    wires = [
        Wire(log),
        Wire(log),
        Wire(log, hello, '{"type":"disconnect"}', event_envelope("late")),
        Wire(log, event_envelope()),
    ]
    sink = Sink(log)
    await drive(wires, sink, sleeps=sleeps)
    assert len(sink.events) == 1  # the connection after the disconnect still delivers
    assert [json.loads(s)["envelope_id"] for w in wires for s in w.sent] == ["e1"]  # "late" was never read
    # two connections without a hello: 1 s then 2 s (jitter pinned at its minimum: half), then a hello resets
    # to the floor of a connection that worked (never zero).
    assert sleeps[:4] == [0.5, 1.0, sock.RECONNECT_FLOOR_S, 0.5]
    assert max(sleeps) <= sock.BACKOFF_CAP_S


async def test_the_delay_is_bounded_and_does_not_overflow() -> None:
    assert sock.RECONNECT_FLOOR_S <= sock.delay_after(0) <= sock.RECONNECT_FLOOR_S + sock.RECONNECT_SPREAD_S
    assert sock.delay_after(0, lambda: 0.0) > 0.0
    assert sock.delay_after(10_000, lambda: 1.0) == sock.BACKOFF_CAP_S


async def test_a_connection_that_says_hello_and_ends_at_once_is_not_reopened_in_a_tight_loop() -> None:
    log: list[str] = []
    sleeps: list[float] = []
    hello = '{"type":"hello"}'
    wires = [Wire(log, hello, '{"type":"disconnect"}') for _ in range(6)]
    await drive(wires, Sink(log), sleeps=sleeps, ticks=80)
    assert len(sleeps) >= 6 and all(pause >= sock.RECONNECT_FLOOR_S for pause in sleeps[:6]), sleeps


async def test_a_permanent_auth_error_waits_ten_minutes_and_retry_after_is_honoured() -> None:
    log: list[str] = []
    for code, retry_after, at_least in (("invalid_auth", 0.0, 600.0), ("ratelimited", 30.0, 30.0)):
        sleeps: list[float] = []

        async def refusing(token: str, code: str = code, retry_after: float = retry_after) -> str:
            raise sock.SocketUnavailableError(code, retry_after=retry_after)

        await drive([], Sink(log), opener=refusing, sleeps=sleeps, ticks=10)
        assert sleeps and all(pause >= at_least for pause in sleeps), (code, sleeps)
    # a transient code with no Retry-After waits only the backoff
    sleeps = []

    async def transient(token: str) -> str:
        raise sock.SocketUnavailableError("internal_error")

    await drive([], Sink(log), opener=transient, sleeps=sleeps, ticks=10)
    assert sleeps and max(sleeps) < 600.0


async def test_the_loop_refuses_an_instance_that_is_not_a_workspace() -> None:
    sink = Sink([])

    @asynccontextmanager
    async def never(address: str) -> AsyncIterator[Wire]:
        raise AssertionError("no connection for a connector bound to no workspace")
        yield Wire([])

    async def open_one(token: str) -> str:
        raise AssertionError("no address asked for it either")

    with pytest.raises(ConfigurationError):
        await sock.serve(
            app_token=TOKEN, connector="c", instance="https://example.com/T1", sink=sink, connect=never,
            opener=open_one,
        )  # fmt: skip


async def test_slacks_retry_attempt_reaches_the_normaliser(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []
    real = sock.slack.normalise

    def spy(payload: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["retry_num"])
        return real(payload, **kwargs)

    monkeypatch.setattr(sock.slack, "normalise", spy)
    log: list[str] = []
    retried = json.loads(event_envelope("r"))
    retried["retry_attempt"] = 2
    bad = json.loads(event_envelope("b"))
    bad["retry_attempt"] = True  # a bool is not a count
    await drive([Wire(log, json.dumps(retried), json.dumps(bad), event_envelope("n"))], Sink(log))
    assert seen == [2, 0, 0]


@pytest.mark.parametrize(
    "address",
    [
        "ws://wss-primary.slack.com/link",
        "https://slack.com/x",
        "wss://evil.example/link",
        "wss://slack.com.evil.example/link",
        "wss://user:pw@wss-primary.slack.com/link",
        "wss://wss-primary.slack.com:8443/link",
        "wss://notslack.com/link",
    ],
)
def test_a_connection_is_made_only_to_a_wss_address_of_slack(address: str) -> None:
    with pytest.raises(sock.SocketUnavailableError):
        sock.check_address(address)
    assert sock.check_address("wss://wss-primary.slack.com/link?ticket=t")


def _client(answer: httpx.Response, seen: list[httpx.Request]) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


async def test_the_address_is_asked_with_the_app_token_and_errors_carry_only_a_code() -> None:
    seen: list[httpx.Request] = []
    ok = httpx.Response(200, json={"ok": True, "url": "wss://wss-primary.slack.com/link"})
    assert await sock.open_address(TOKEN, client=_client(ok, seen)) == "wss://wss-primary.slack.com/link"
    assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert seen[0].url.host == "slack.com"
    bad = httpx.Response(200, json={"ok": False, "error": "invalid_auth", "detail": TOKEN})
    with pytest.raises(sock.SocketUnavailableError) as refused:
        await sock.open_address(TOKEN, client=_client(bad, []))
    assert (
        refused.value.code == "invalid_auth" and refused.value.permanent and TOKEN not in str(refused.value)
    )
    limited = httpx.Response(429, headers={"Retry-After": "30"}, json={"ok": False})
    with pytest.raises(sock.SocketUnavailableError) as slow:
        await sock.open_address(TOKEN, client=_client(limited, []))
    assert slow.value.code == "ratelimited" and slow.value.retry_after == 30.0
    evil = httpx.Response(200, json={"ok": True, "url": "wss://evil.example/x"})
    with pytest.raises(sock.SocketUnavailableError):
        await sock.open_address(TOKEN, client=_client(evil, []))
