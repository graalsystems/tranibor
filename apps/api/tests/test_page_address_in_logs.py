# SPDX-License-Identifier: Apache-2.0
"""A page's address opens it, so nothing this process writes holds one (S95-14, ADR 0301 finding 8): the
server's access line, the API's `request` line behind a proxy that rewrites `Host`, the metrics."""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import uvicorn
from httpx import AsyncClient
from tranibor_api.config import reset_settings_cache
from tranibor_api.content.address import (
    SERVER_LOGGERS,
    PageAddressFilter,
    keep_addresses_out_of_server_logs,
    redact,
)
from tranibor_api.logging import configure_logging
from tranibor_api.metrics import http_requests
from uvicorn.config import LOGGING_CONFIG
from uvicorn.logging import AccessFormatter

TOKEN = "SECRETTOKEN.c2lnbmVk-_abc"  # gitleaks:allow
CONTENT = "pages.example.net"


class Lines(logging.Handler):
    """What each server logger hands to its handlers, as uvicorn's own formatters write it."""

    def __init__(self) -> None:
        super().__init__(level=1)
        self.access = AccessFormatter(LOGGING_CONFIG["formatters"]["access"]["fmt"], use_colors=False)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        writer: Any = self.access if record.name == "uvicorn.access" else self
        self.lines.append(writer.format(record))


@pytest.fixture
def unfiltered() -> Iterator[None]:
    """The server's loggers as a fresh process has them, and as they were afterwards."""
    loggers = [logging.getLogger(name) for name in SERVER_LOGGERS]
    kept = [(logger, list(logger.filters), logger.level, logger.propagate) for logger in loggers]
    for logger in loggers:
        logger.filters.clear()
    yield
    for logger, filters, level, propagate in kept:
        logger.filters[:] = filters
        logger.setLevel(level)
        logger.propagate = propagate


@pytest.mark.parametrize("module", ["tranibor_api.main", "tranibor_api.outposts.alone"])
def test_building_either_application_filters_the_servers_loggers(
    unfiltered: None, monkeypatch: pytest.MonkeyPatch, module: str
) -> None:
    """Where the application is built, and not in a command: the image's, an override's, `--reload`'s."""
    application = importlib.import_module(module)
    if module.endswith("alone"):
        # What its door needs to open is another test's (`test_outpost_door_alone.py`).
        monkeypatch.setenv("TRANIBOR_OUTPOSTS", "true")
        for check in ("check_the_door", "check_the_runs_lane", "load_extensions"):
            monkeypatch.setattr(application, check, lambda *_: None)
        reset_settings_cache()
    application.create_app()
    application.create_app()
    for name in SERVER_LOGGERS:
        found = [f for f in logging.getLogger(name).filters if isinstance(f, PageAddressFilter)]
        assert len(found) == 1, name
    reset_settings_cache()


@pytest.mark.parametrize("level", ["info", "trace"])
async def test_the_server_writes_no_address(
    app: Any, unfiltered: None, monkeypatch: pytest.MonkeyPatch, level: str
) -> None:
    """A real server with its own log on, whatever the host, over HTTP and for a WebSocket."""
    monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", f"https://{CONTENT}")
    reset_settings_cache()
    keep_addresses_out_of_server_logs()
    # After the filter, as a server that configures its log late would: `dictConfig` leaves it in place.
    config = uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="off", log_level=level)
    written = Lines()
    for name in SERVER_LOGGERS:
        logging.getLogger(name).addHandler(written)
    server = uvicorn.Server(config)
    serving = asyncio.create_task(server.serve())
    try:
        while not server.started:
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        # What is checked is the log, not how fast a loaded runner answers: httpx's 5 s timed out once in CI.
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=60) as http:
            for host in (CONTENT, "api.example.com"):
                for path in (f"/s/{TOKEN}", f"/p/{TOKEN}?x=1", f"/%73/{TOKEN}", f"/p%2F{TOKEN}"):
                    await http.get(path, headers={"Host": host, "Sec-Fetch-Dest": "iframe"})
            await http.get("/healthz?seen=1", headers={"Host": "api.example.com"})
            upgrade = {
                "Host": CONTENT,
                "Connection": "Upgrade",
                "Upgrade": "websocket",
                "Sec-WebSocket-Version": "13",
                "Sec-WebSocket-Key": "AAAAAAAAAAAAAAAAAAAAAA==",
            }
            assert (await http.get(f"/s/{TOKEN}", headers=upgrade)).status_code == 403
    finally:
        server.should_exit = True
        await serving
        for name in SERVER_LOGGERS:
            logging.getLogger(name).removeHandler(written)
        reset_settings_cache()
    text = "\n".join(written.lines)
    assert "SECRETTOKEN" not in text
    assert '"GET /s/{token} HTTP/1.1" 404' in text and '"GET /healthz?seen=1 HTTP/1.1" 200' in text
    assert '"WebSocket /s/{token}" 403' in text
    assert ("Started scope=" in text) is (level == "trace")


async def test_the_request_line_and_the_metrics_hold_no_address_whatever_the_host(
    client: AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    """A proxy that rewrites `Host` makes it an ordinary 404 of the API, logged and counted as one."""
    configure_logging("INFO", json_logs=True)
    for part in ("s", "p"):
        assert (await client.get(f"/{part}/{TOKEN}", headers={"Host": "api.example.com"})).status_code == 404
    printed = capsys.readouterr().out
    lines = [json.loads(line) for line in printed.splitlines() if line.startswith("{")]
    assert [line["path"] for line in lines if line["event"] == "request"] == ["/s/{token}", "/p/{token}"]
    assert "SECRETTOKEN" not in printed
    routes = {sample.labels["route"] for metric in http_requests.collect() for sample in metric.samples}
    assert {"/s/{token}", "/p/{token}"} <= routes and not [r for r in routes if "SECRETTOKEN" in r]


LONG = "x" * 40


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (f"/s/{TOKEN}", "/s/{token}"),
        (f"//p/{TOKEN}/more?x=1", "//p/{token}"),
        (f"GET https://{CONTENT}/p/{TOKEN} failed", f"GET https://{CONTENT}/p/{{token}} failed"),
        (f"{{'path': '/s/{TOKEN}', 'method': 'GET'}}", "{'path': '/s/{token}', 'method': 'GET'}"),
        (f"b'/%73/{TOKEN}'", "b'/%73/{token}'"),
        (f"/p%2f{TOKEN}", "/p%2f{token}"),
        (f"/prefix/s/{LONG}", "/prefix/s/{token}"),
        ("/s/", "/s/"),
        ("/api/v1/projects/p/work-items", "/api/v1/projects/p/work-items"),
        ("/api/v1/projects/s/runs/0192b1c2-7d1e-7c33-9a51-0123456789ab",) * 2,
        ("/libs/mermaid-11.4.0.min.js",) * 2,
    ],
)
def test_what_is_cut_and_what_is_not(text: str, shown: str) -> None:
    assert redact(text) == shown
