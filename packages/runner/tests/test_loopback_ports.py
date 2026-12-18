"""The test helper that draws a runner's three loopback ports never draws one port twice, nor the
port of the run's tools server.

A hosted step binds three loopback proxies (model, MCP, CONNECT), after the runner has bound its
tools server on `runner_settings.tools_url`, a port drawn by the fixture. The tests used
to draw their ports with three `free_port()` calls; each closed its socket before the next call, so
the kernel could hand the same port back, or the tools server's, and the step failed on 'address in
use' before it started, which a test then read as a missing event.

The real kernel only does so now and then, so sampling it guards nothing: `FakeKernel` reuses a
closed port every time it can, and the helper must still draw three distinct, acceptable ports.

A port drawn and released could also be taken by any other process before the runner bound it
(#1102, #3182): the ports the helpers hand out stay reserved until the test ends (`conftest._reserve`).
"""

from __future__ import annotations

import socket

import pytest

from . import conftest
from .conftest import free_port, loopback_ports

FIRST = 40000


class FakeKernel:
    """The loopback as a kernel is free to run it: binding port 0 hands out the lowest port no open
    socket holds, so a port comes back as soon as its socket is closed."""

    def __init__(self) -> None:
        self.held: set[int] = set()
        self.bound = 0

    def socket(self) -> FakeSocket:
        return FakeSocket(self)


class FakeSocket:
    def __init__(self, kernel: FakeKernel) -> None:
        self.kernel = kernel
        self.port: int | None = None

    def bind(self, address: tuple[str, int]) -> None:
        assert address == ("127.0.0.1", 0), "the helpers ask for any free loopback port"
        assert self.port is None
        # A helper that closed a socket and drew again would get the same port forever: fail, never hang.
        assert self.kernel.bound < 100, "the helper drew 100 ports without settling: it loops"
        port = FIRST
        while port in self.kernel.held:
            port += 1
        self.kernel.held.add(port)
        self.kernel.bound += 1
        self.port = port

    def setsockopt(self, *_: object) -> None:
        pass

    def getsockname(self) -> tuple[str, int]:
        assert self.port is not None
        return ("127.0.0.1", self.port)

    def close(self) -> None:
        if self.port is not None:
            self.kernel.held.discard(self.port)
            self.port = None

    def __enter__(self) -> FakeSocket:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


@pytest.fixture
def kernel(monkeypatch: pytest.MonkeyPatch) -> FakeKernel:
    """`conftest`'s helpers open their sockets on `FakeKernel`; nothing else does."""
    fake = FakeKernel()
    monkeypatch.setattr(conftest, "socket", fake)
    return fake


def test_the_three_ports_are_distinct_when_the_kernel_reuses_a_closed_port(kernel: FakeKernel) -> None:
    ports = loopback_ports()

    assert len(set(ports)) == 3
    assert kernel.held == set(ports), "the three stay reserved for the runner, every other socket is closed"
    conftest.release_ports()
    assert kernel.held == set(), "and given back when the test ends"


def test_the_tools_servers_port_is_never_drawn(kernel: FakeKernel) -> None:
    tools = free_port()  # as `runner_settings` draws it
    ports = loopback_ports(avoid=[tools])

    assert tools not in ports
    assert len(set(ports)) == 3
    assert kernel.held == {tools, *ports}


def test_no_avoided_port_is_drawn_and_each_costs_one_socket_at_most(kernel: FakeKernel) -> None:
    avoid = {FIRST, FIRST + 1, FIRST + 3}
    ports = loopback_ports(avoid=avoid)

    assert not avoid & set(ports)
    assert len(set(ports)) == 3
    assert kernel.bound <= len(avoid) + 3
    assert kernel.held == set(ports), "the avoided ports' sockets are closed"


def test_on_the_real_kernel_the_ports_are_distinct_reserved_and_not_the_tools_servers() -> None:
    for _ in range(200):
        tools = free_port()
        ports = loopback_ports(avoid=[tools])
        assert len(set(ports)) == 3
        assert tools not in ports
        for port in (tools, *ports):
            # Reserved: another process that names the port is refused it...
            with socket.socket() as stranger, pytest.raises(OSError, match="in use"):
                stranger.bind(("127.0.0.1", port))
            # ...while the test's own server, setting `SO_REUSEADDR` as uvicorn and asyncio do, listens there.
            with socket.socket() as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind(("127.0.0.1", port))
                server.listen()
        conftest.release_ports()


def test_a_port_reserved_by_another_test_is_never_handed_out() -> None:
    """What the reservation is for (#1102): while a test holds its ports, the kernel gives none of them to
    whoever asks it for a port, as a parallel suite or a service of the machine would."""
    held = {free_port() for _ in range(20)}
    for _ in range(500):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            assert other.getsockname()[1] not in held
