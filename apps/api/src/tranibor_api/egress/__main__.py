# SPDX-License-Identifier: Apache-2.0
"""`python -m tranibor_api.egress`: start the proxy and its health port."""

from __future__ import annotations

import asyncio
import contextlib
import signal
from typing import Protocol

import structlog

from .config import EgressSettings
from .proxy import EgressProxy, serve_health
from .report import HttpDecisionSink, Reporter
from .sources import HttpRunNetworkSource

log = structlog.get_logger("choregos.egress")


class _Closable(Protocol):
    async def aclose(self) -> None: ...


async def stop(
    proxy: EgressProxy,
    health: asyncio.AbstractServer,
    flusher: asyncio.Task[None],
    reporter: Reporter,
    source: _Closable,
    sink: _Closable,
    drain_seconds: float,
) -> None:
    """The stop sequence: readiness flips, open connections drain while the flusher keeps posting
    their decisions, then one last flush carries the byte totals, then the clients are closed."""
    proxy.draining = True
    await proxy.shutdown(drain_seconds)
    flusher.cancel()
    await asyncio.gather(flusher, return_exceptions=True)
    health.close()
    await reporter.flush()
    await source.aclose()
    await sink.aclose()


async def main() -> None:
    settings = EgressSettings()
    source = HttpRunNetworkSource(settings.api_url, cache_seconds=settings.cache_seconds)
    sink = HttpDecisionSink(settings.api_url, report_key=settings.report_key)
    reporter = Reporter(sink)
    proxy = EgressProxy(settings, source, reporter)
    port = await proxy.start()
    health = await serve_health(settings.health_port, ready=lambda: not proxy.draining)
    log.info("tranibor-egress started", port=port, health_port=settings.health_port, ports=settings.ports)

    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stopped.set)

    async def flusher() -> None:
        while True:
            await asyncio.sleep(settings.flush_seconds)
            await reporter.flush()
            proxy.limiter.forget_idle()

    task = asyncio.create_task(flusher())
    await stopped.wait()
    await stop(proxy, health, task, reporter, source, sink, settings.drain_seconds)


if __name__ == "__main__":
    asyncio.run(main())
