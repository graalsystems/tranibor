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

from .config import Settings, get_settings


class _Follower(uvicorn.Server):
    """The internal listener: it follows the public one, which owns the process's signals and lifespan."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


class _Leader(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, follower: _Follower) -> None:
        super().__init__(config)
        self.follower = follower

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        super().handle_exit(sig, frame)
        self.follower.should_exit = True
        if sig == signal.SIGINT and self.force_exit:
            self.follower.force_exit = True


def listeners(app: FastAPI, settings: Settings) -> tuple[_Leader, _Follower]:
    """The public listener and the internal one, for one application."""
    host = "0.0.0.0"  # noqa: S104 - container
    follower = _Follower(
        uvicorn.Config(app, host=host, port=settings.internal_port, log_config=None, lifespan="off")
    )
    leader = _Leader(uvicorn.Config(app, host=host, port=settings.port, log_config=None), follower)
    return leader, follower


async def serve_both(
    app: FastAPI,
    settings: Settings,
    sockets: tuple[socket.socket, socket.socket] | None = None,
) -> None:
    """Serve `app` on both ports; `sockets` (public, internal) are listeners already bound, for a test."""
    leader, follower = listeners(app, settings)
    follower_task = asyncio.create_task(follower.serve(None if sockets is None else [sockets[1]]))
    try:
        await leader.serve(None if sockets is None else [sockets[0]])
    finally:
        follower.should_exit = True
        await follower_task


def main() -> None:
    settings = get_settings()
    if not settings.internal_port:
        uvicorn.run("tranibor_api.main:app", host="0.0.0.0", port=settings.port, log_config=None)  # noqa: S104
        return
    from .main import app

    asyncio.run(serve_both(app, settings))


if __name__ == "__main__":
    main()
