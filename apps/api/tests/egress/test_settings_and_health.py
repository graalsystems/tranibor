"""The proxy's settings and its health port (ADR TRANIBOR-24)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import ValidationError
from tranibor_api.egress.__main__ import stop
from tranibor_api.egress.config import EgressSettings
from tranibor_api.egress.proxy import serve_health
from tranibor_api.egress.report import FakeDecisionSink

from .helpers import basic, connect_request, rig


@pytest.mark.parametrize(("env", "expected"), [(None, 0), ("120", 120), ("0", 0)])
def test_the_drain_bound_defaults_to_closing_at_once(
    monkeypatch: pytest.MonkeyPatch, env: str | None, expected: float
) -> None:
    monkeypatch.delenv("TRANIBOR_EGRESS_DRAIN_SECONDS", raising=False)
    if env is not None:
        monkeypatch.setenv("TRANIBOR_EGRESS_DRAIN_SECONDS", env)

    assert EgressSettings(_env_file=None).drain_seconds == expected  # type: ignore[call-arg]


def test_a_negative_drain_bound_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_EGRESS_DRAIN_SECONDS", "-1")

    with pytest.raises(ValidationError):
        EgressSettings(_env_file=None)  # type: ignore[call-arg]


async def _get(port: int, path: str | None) -> str:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    request = "GET HTTP/1.1\r\n\r\n" if path is None else f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n"
    writer.write(request.encode())
    await writer.drain()
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    writer.close()
    return head.split(b"\r\n", 1)[0].decode()


async def test_readyz_turns_503_when_the_proxy_stops_and_healthz_stays_200() -> None:
    ready = True
    server = await serve_health(0, "127.0.0.1", ready=lambda: ready)
    port = int(server.sockets[0].getsockname()[1])
    try:
        assert (await _get(port, "/readyz")).startswith("HTTP/1.1 200")
        assert (await _get(port, "/healthz")).startswith("HTTP/1.1 200")

        ready = False

        assert (await _get(port, "/readyz")).startswith("HTTP/1.1 503")
        assert (await _get(port, "/readyz?probe=1")).startswith("HTTP/1.1 503")
        assert (await _get(port, "/healthz")).startswith("HTTP/1.1 200"), (
            "liveness does not restart a draining pod"
        )
        assert (await _get(port, "/")).startswith("HTTP/1.1 200")
        assert (await _get(port, None)).startswith("HTTP/1.1 200"), "a path-less request is still answered"
    finally:
        server.close()


class _Closing:
    def __init__(self, name: str, events: list[str]) -> None:
        self.name, self.events = name, events

    async def aclose(self) -> None:
        self.events.append(f"{self.name} closed")


class _Sink(FakeDecisionSink):
    def __init__(self, events: list[str]) -> None:
        super().__init__()
        self.events = events

    async def post(self, run_id: str, token: str, decisions: list[dict[str, Any]]) -> None:
        await super().post(run_id, token, decisions)
        self.events.append("flush")

    async def aclose(self) -> None:
        self.events.append("sink closed")


async def test_the_stop_drains_with_the_flusher_alive_then_flushes_once_then_closes_source_and_sink() -> None:
    events: list[str] = []
    async with rig() as r:
        sink = _Sink(events)
        r.reporter.sink = sink
        r.source.put("t" * 12, run_id="run-1", allow=["allowed.test"])
        reader, writer, status, _ = await connect_request(
            r.port, f"allowed.test:{r.upstream.port}", auth=basic("run-1", "t" * 12)
        )
        assert status.startswith("HTTP/1.1 200")
        writer.write(b"abc")
        await writer.drain()
        await asyncio.wait_for(reader.readexactly(3), 5)

        async def flusher() -> None:
            while True:
                await asyncio.sleep(0.05)
                await r.reporter.flush()

        flush_task = asyncio.create_task(flusher())
        health = await serve_health(0, "127.0.0.1", ready=lambda: not r.proxy.draining)
        health_port = int(health.sockets[0].getsockname()[1])
        stopping = asyncio.create_task(
            stop(r.proxy, health, flush_task, r.reporter, _Closing("source", events), sink, 5)
        )
        await asyncio.sleep(0.3)

        assert (await _get(health_port, "/readyz")).startswith("HTTP/1.1 503"), "readiness flips first"
        assert not flush_task.done(), "the flusher keeps running while connections drain"
        assert "flush" in events, "the decisions of a long tunnel reach the API during the drain"
        before_end = events.count("flush")

        writer.write_eof()
        await asyncio.wait_for(reader.read(), 2)
        writer.close()
        await asyncio.wait_for(stopping, 2)

        assert flush_task.done()
        assert events[-2:] == ["source closed", "sink closed"]
        assert events.count("flush") == before_end + 1, "one more flush after the last connection"
        last = sink.posts[-1][1]
        assert last[0]["bytes_up"] == 3 and last[0]["bytes_down"] == 3
