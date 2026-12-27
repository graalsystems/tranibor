# SPDX-License-Identifier: Apache-2.0
"""The API process: one listener, or two when `TRANIBOR_INTERNAL_PORT` is set (ADR 0319).

`python -m tranibor_api.serve` is the image's command. Both listeners serve the one application, in one
process and one event loop: the lifespan (migrations check, background loops) runs once, on the public
listener, and the internal one only accepts connections. `listener_split.py` decides what each port serves.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import socket
from collections.abc import Iterator
from types import FrameType

import uvicorn
from fastapi import FastAPI
from sse_starlette.sse import AppStatus

from .config import Settings, get_settings
from .services import turn_drain


class _Follower(uvicorn.Server):
    """The internal listener: it follows the public one, which owns the process's signals and lifespan."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


class _Draining(uvicorn.Server):
    """A server that, told to stop, lets the running discussion turns end before it closes anything: the
    listeners stay open (their followers keep reading, a runner keeps posting), no new turn is taken."""

    async def run_drained(self, sockets: list[socket.socket] | None = None) -> None:
        # The event streams end with the drain, not with the signal: a turn is followed to its end.
        AppStatus.disable_automatic_graceful_drain()  # type: ignore[no-untyped-call]
        try:
            await self.serve(sockets)
        finally:
            AppStatus.enable_automatic_graceful_drain_mode()  # type: ignore[no-untyped-call]
            AppStatus.should_exit = False
            turn_drain.reset()

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        if await turn_drain.drain(get_settings().turn_drain_s, forced=lambda: self.force_exit):
            await asyncio.sleep(0.5)  # the streams send the last event of the turns just cancelled
        AppStatus.should_exit = True
        self.close_others()
        await super().shutdown(sockets)

    def close_others(self) -> None:
        """What closes with this server, once its turns are drained."""


class _Leader(_Draining):
    def __init__(self, config: uvicorn.Config, follower: _Follower) -> None:
        super().__init__(config)
        self.follower = follower

    def close_others(self) -> None:
        self.follower.should_exit = True

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        super().handle_exit(sig, frame)
        if sig == signal.SIGINT and self.force_exit:
            self.follower.force_exit = True


def listeners(app: FastAPI, settings: Settings) -> tuple[_Leader, _Follower]:
    """The public listener and the internal one, for one application."""
    host = "0.0.0.0"  # noqa: S104 - container
    idle = settings.http_keep_alive_s
    internal = uvicorn.Config(
        app,
        host=host,
        port=settings.internal_port,
        log_config=None,
        lifespan="off",
        timeout_keep_alive=idle,
    )
    public = uvicorn.Config(app, host=host, port=settings.port, log_config=None, timeout_keep_alive=idle)
    follower = _Follower(internal)
    return _Leader(public, follower), follower


def alone(settings: Settings) -> uvicorn.Config:
    """The one listener of an installation without `TRANIBOR_INTERNAL_PORT`."""
    return uvicorn.Config(
        "tranibor_api.main:app",
        host="0.0.0.0",  # noqa: S104 - container
        port=settings.port,
        log_config=None,
        timeout_keep_alive=settings.http_keep_alive_s,
    )


async def serve_both(
    app: FastAPI,
    settings: Settings,
    sockets: tuple[socket.socket, socket.socket] | None = None,
) -> None:
    """Serve `app` on both ports; `sockets` (public, internal) are listeners already bound, for a test."""
    leader, follower = listeners(app, settings)
    follower_task = asyncio.create_task(follower.serve(None if sockets is None else [sockets[1]]))
    try:
        await leader.run_drained(None if sockets is None else [sockets[0]])
    finally:
        follower.should_exit = True
        await follower_task


def main() -> None:
    settings = get_settings()
    if not settings.internal_port:
        config = alone(settings)
        asyncio.run(_Draining(config).run_drained(), loop_factory=config.get_loop_factory())
        return
    from .main import app

    asyncio.run(serve_both(app, settings))


if __name__ == "__main__":
    main()
