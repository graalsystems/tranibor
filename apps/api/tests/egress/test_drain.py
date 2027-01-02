"""The egress proxy told to stop (ADR TRANIBOR-24): open connections finish inside a bound, new ones are
refused, what is left at the bound is closed so the client sees it, and the journal keeps every byte."""

from __future__ import annotations

import asyncio
import contextlib
import time

import structlog
from tranibor_api.egress.sources import FakeRunNetworkSource
from tranibor_api.schemas.network import RunNetwork

from .helpers import Rig, basic, connect_request, headers_of, rig

TOKEN = "run-token-for-tests"  # not a credential: it is only compared with itself by a fake


def _auth(run_id: str = "run-1") -> str:
    return basic(run_id, TOKEN)


async def _open_tunnel(
    r: Rig, host: str = "allowed.test"
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    reader, writer, status, _ = await connect_request(r.port, f"{host}:{r.upstream.port}", auth=_auth())
    assert status.startswith("HTTP/1.1 200")
    return reader, writer


async def _echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, data: bytes) -> bytes:
    writer.write(data)
    await writer.drain()
    return await asyncio.wait_for(reader.readexactly(len(data)), 5)


async def _read_to_end(reader: asyncio.StreamReader, within: float) -> None:
    """The client's view of the end of a tunnel: EOF or a reset."""
    with contextlib.suppress(ConnectionError):
        await asyncio.wait_for(reader.read(), within)


async def _status_of_raw(port: int, text: str) -> tuple[str, dict[str, str]]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(text.encode())
    await writer.drain()
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    writer.close()
    return head.split(b"\r\n", 1)[0].decode(), headers_of(head)


def _journal(r: Rig) -> dict[str, dict[str, object]]:
    """The last row posted per host."""
    return {d["host"]: d for _, batch in r.sink.posts for d in batch}


async def _stop(r: Rig, drain_seconds: float) -> asyncio.Task[None]:
    task = asyncio.create_task(r.proxy.shutdown(drain_seconds))
    await asyncio.sleep(0.1)
    return task


async def test_a_tunnel_in_progress_finishes_after_the_stop_and_the_stop_waits_only_for_it() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test"])
        reader, writer = await _open_tunnel(r)
        assert await _echo(reader, writer, b"before the stop") == b"before the stop"

        stop = await _stop(r, 5)

        assert not stop.done(), "the stop waits for the open tunnel"
        assert await _echo(reader, writer, b"after the stop") == b"after the stop"
        closed_at = time.monotonic()
        writer.write_eof()
        await _read_to_end(reader, 1)
        writer.close()
        await asyncio.wait_for(stop, 1)
        assert time.monotonic() - closed_at < 1, "the stop ended with the tunnel, not at the 5 s bound"


async def test_a_new_connection_is_refused_with_a_503_while_the_proxy_drains() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test", "other.test"])
        reader, writer = await _open_tunnel(r)
        await _echo(reader, writer, b"warm")  # the network is now cached for this run
        calls, accepted = r.source.calls, r.upstream.accepted
        stop = await _stop(r, 5)

        _, refused, status, blob = await connect_request(
            r.port, f"other.test:{r.upstream.port}", auth=_auth()
        )

        assert status.startswith("HTTP/1.1 503")
        headers = headers_of(blob)
        assert headers["connection"] == "close"
        assert headers["retry-after"] == "1"
        assert r.source.calls == calls, "the API is not asked about a connection refused while draining"
        assert r.upstream.accepted == accepted, "no upstream connection is made for it"
        refused.close()
        writer.write_eof()
        await _read_to_end(reader, 1)
        writer.close()
        await asyncio.wait_for(stop, 2)
        await r.reporter.flush()
        assert "other.test" not in _journal(r), "a refusal while draining is not a policy decision"


async def test_draining_is_checked_before_credentials_and_rights() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test"])
        reader, writer = await _open_tunnel(r)
        stop = await _stop(r, 5)
        port = f"{r.upstream.port}"

        plain, _ = await _status_of_raw(
            r.port,
            f"GET http://allowed.test:{port}/ HTTP/1.1\r\nHost: allowed.test\r\n"
            f"Proxy-Authorization: {_auth()}\r\n\r\n",
        )
        no_credentials, _ = await _status_of_raw(
            r.port, f"CONNECT allowed.test:{port} HTTP/1.1\r\nHost: allowed.test\r\n\r\n"
        )
        denied, _ = await _status_of_raw(
            r.port,
            f"CONNECT denied.test:{port} HTTP/1.1\r\nHost: denied.test\r\n"
            f"Proxy-Authorization: {_auth()}\r\n\r\n",
        )

        assert plain.startswith("HTTP/1.1 503")
        assert no_credentials.startswith("HTTP/1.1 503")
        assert denied.startswith("HTTP/1.1 503")
        writer.write_eof()
        await _read_to_end(reader, 1)
        writer.close()
        await asyncio.wait_for(stop, 2)


async def test_a_tunnel_past_the_bound_is_closed_and_the_client_sees_it_before_the_stop_returns() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test"])
        reader, writer = await _open_tunnel(r)
        loop = asyncio.get_running_loop()
        ended: list[float] = []

        async def client() -> None:
            await _read_to_end(reader, 5)
            ended.append(loop.time())

        watcher = asyncio.create_task(client())
        with structlog.testing.capture_logs() as logs:
            started = loop.time()
            await r.proxy.shutdown(0.3)
            returned = loop.time()
        await asyncio.wait_for(watcher, 1)

        assert ended and ended[0] - started < 0.3 + 1, "the client saw the end within a second of the bound"
        assert ended[0] <= returned + 0.25
        await asyncio.sleep(0.1)
        assert r.upstream.open == 0, "the upstream socket is closed"
        drained = [e for e in logs if e["event"] == "egress drained"]
        assert len(drained) == 1
        assert drained[0]["closed"] == 1 and drained[0]["finished"] == 0 and drained[0]["refused"] == 0
        writer.close()


async def test_the_journal_holds_the_bytes_of_a_tunnel_that_ended_and_of_one_that_was_cut() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test", "other.test"])
        kept_reader, kept = await _open_tunnel(r, "allowed.test")
        cut_reader, cut = await _open_tunnel(r, "other.test")
        await _echo(kept_reader, kept, b"1234567")
        await _echo(cut_reader, cut, b"123")
        stop = asyncio.create_task(r.proxy.shutdown(0.5))
        await asyncio.sleep(0.1)

        kept.write_eof()
        await _read_to_end(kept_reader, 1)
        kept.close()
        await asyncio.wait_for(stop, 3)
        await r.reporter.flush()

        rows = _journal(r)
        assert (rows["allowed.test"]["bytes_up"], rows["allowed.test"]["bytes_down"]) == (7, 7)
        assert (rows["other.test"]["bytes_up"], rows["other.test"]["bytes_down"]) == (3, 3)
        assert rows["allowed.test"]["count"] == 1 and rows["other.test"]["count"] == 1
        assert len(r.sink.posts) == 1, "everything reached the API in the one flush"
        cut.close()


async def test_the_drain_line_counts_the_tunnel_that_finished_and_the_one_that_was_closed() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test", "other.test"])
        kept_reader, kept = await _open_tunnel(r, "allowed.test")
        _, cut = await _open_tunnel(r, "other.test")
        with structlog.testing.capture_logs() as logs:
            stop = asyncio.create_task(r.proxy.shutdown(0.5))
            await asyncio.sleep(0.1)
            kept.write_eof()
            await _read_to_end(kept_reader, 1)
            kept.close()
            await asyncio.wait_for(stop, 3)

        drained = [e for e in logs if e["event"] == "egress drained"]
        assert len(drained) == 1
        assert drained[0]["closed"] == 1 and drained[0]["finished"] == 1
        cut.close()


async def test_a_stop_with_nothing_open_returns_at_once() -> None:
    async with rig() as r:
        started = time.monotonic()
        await r.proxy.shutdown(30)
        assert time.monotonic() - started < 1


async def test_a_zero_bound_closes_the_tunnel_at_once_as_before() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test"])
        reader, writer = await _open_tunnel(r)
        started = time.monotonic()

        await r.proxy.shutdown(0)
        await _read_to_end(reader, 1)

        assert time.monotonic() - started < 1
        writer.close()


class _BlockedSource(FakeRunNetworkSource):
    def __init__(self, inner: FakeRunNetworkSource) -> None:
        super().__init__(inner.networks)
        self.asked = asyncio.Event()
        self.release = asyncio.Event()

    async def get(self, run_id: str, token: str) -> RunNetwork:
        self.asked.set()
        await self.release.wait()
        return await super().get(run_id, token)


async def test_a_connection_already_past_the_gate_is_waited_for_and_then_served() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test"])
        blocked = _BlockedSource(r.source)
        r.proxy.source = blocked
        pending = asyncio.create_task(
            connect_request(r.port, f"allowed.test:{r.upstream.port}", auth=_auth())
        )
        await asyncio.wait_for(blocked.asked.wait(), 2)

        stop = await _stop(r, 5)

        assert not stop.done(), "the stop waits for a connection that was admitted before the signal"
        blocked.release.set()
        reader, writer, status, _ = await asyncio.wait_for(pending, 2)
        assert status.startswith("HTTP/1.1 200"), "it is served as before the signal"
        assert await _echo(reader, writer, b"served") == b"served"
        writer.write_eof()
        await _read_to_end(reader, 1)
        writer.close()
        await asyncio.wait_for(stop, 2)


async def test_a_tunnel_ending_just_as_the_bound_fires_costs_no_error_and_one_journal_row() -> None:
    for bound in (0.01, 0.02, 0.03, 0.05):
        async with rig() as r:
            r.source.put(TOKEN, run_id="run-1", allow=["allowed.test"])
            reader, writer = await _open_tunnel(r)
            await _echo(reader, writer, b"x")
            stop = asyncio.create_task(r.proxy.shutdown(bound))
            await asyncio.sleep(bound)
            writer.write_eof()
            await asyncio.wait_for(stop, 2)
            await _read_to_end(reader, 1)
            writer.close()
            await r.reporter.flush()
            rows = [d for _, batch in r.sink.posts for d in batch if d["host"] == "allowed.test"]
            assert len(rows) == 1 and rows[0]["count"] == 1 and rows[0]["bytes_up"] == 1


async def test_a_mute_connection_opened_in_the_drain_does_not_hold_the_stop_past_the_last_tunnel() -> None:
    async with rig() as r:
        r.source.put(TOKEN, run_id="run-1", allow=["allowed.test"])
        reader, writer = await _open_tunnel(r)
        stop = await _stop(r, 10)
        _, mute = await asyncio.open_connection("127.0.0.1", r.port)
        await asyncio.sleep(0.1)

        closed_at = time.monotonic()
        writer.write_eof()
        await _read_to_end(reader, 1)
        writer.close()
        await asyncio.wait_for(stop, 2)
        mute.close()
        assert time.monotonic() - closed_at < 2, "the stop ended with the last tunnel, not at the 10 s bound"
