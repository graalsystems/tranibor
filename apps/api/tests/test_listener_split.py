"""The run's API is served on a port of its own, and the public port never serves it (ADR 0319, #1061).

Under the chart's default `trustedProxyCidrs`, runner pods are trusted proxies: one that called
`POST /api/v1/webhooks/github` with `X-Forwarded-For: <GitHub's address>` spent GitHub's budget. With
`TRANIBOR_INTERNAL_PORT` the runners' port serves `/api/v1/internal` and nothing else, so that call is
refused before the limiter counts it, and the public port refuses `/api/v1/internal`.
"""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Iterator

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from tranibor_api.config import Settings, reset_settings_cache
from tranibor_api.listener_split import install_listener_split
from tranibor_api.serve import serve_both

PUBLIC = 8000
INTERNAL = 8001
PRIVATE_RANGES = '["10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","fc00::/7"]'
RUNNER = ("10.42.0.7", 40000)
GITHUB = "140.82.115.10"
WEBHOOK = "/api/v1/webhooks/jira"
RUNS_API = "/api/v1/internal/runs/00000000-0000-0000-0000-000000000001/input"
NOT_FOUND = {"detail": "Not Found"}


@pytest.fixture
def deployment(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    monkeypatch.setenv("TRANIBOR_RATE_LIMIT_PER_MINUTE", "2")
    monkeypatch.setenv("TRANIBOR_TRUSTED_PROXY_CIDRS", PRIVATE_RANGES)
    monkeypatch.setenv("TRANIBOR_INTERNAL_PORT", str(INTERNAL))
    monkeypatch.delenv("TRANIBOR_INTERNAL_ALSO_ON_PUBLIC_PORT", raising=False)
    reset_settings_cache()
    yield monkeypatch
    reset_settings_cache()


def _on(app: FastAPI, port: int) -> AsyncClient:
    """A client that reaches `app` on local port `port`, from a runner pod's address."""
    return AsyncClient(transport=ASGITransport(app=app, client=RUNNER), base_url=f"http://api:{port}")


def _app() -> FastAPI:
    from tranibor_api.main import create_app

    return create_app()


async def test_a_runner_cannot_spend_a_providers_webhook_budget(deployment: pytest.MonkeyPatch) -> None:
    app = _app()
    forged = {"X-Forwarded-For": GITHUB}
    async with _on(app, INTERNAL) as internal:
        for _ in range(5):
            refused = await internal.post(WEBHOOK, json={}, headers=forged)
            assert (refused.status_code, refused.json()) == (404, NOT_FOUND)
    # GitHub's real delivery, through the ingress and the gateway, still has its whole budget.
    async with _on(app, PUBLIC) as public:
        for _ in range(2):
            delivered = await public.post(WEBHOOK, json={}, headers=forged)
            assert delivered.status_code != 429, "the runner's calls were counted against GitHub's address"
        assert (await public.post(WEBHOOK, json={}, headers=forged)).status_code == 429


async def test_the_runs_api_is_served_on_the_internal_port_and_refused_on_the_public_one(
    deployment: pytest.MonkeyPatch,
) -> None:
    app = _app()
    async with _on(app, PUBLIC) as public:
        refused = await public.get(RUNS_API)
        assert (refused.status_code, refused.json()) == (404, NOT_FOUND)
    async with _on(app, INTERNAL) as internal:
        answered = await internal.get(RUNS_API)
        assert answered.status_code in {401, 403}, "it reached the run's API, which wants a run token"
        assert answered.json() != NOT_FOUND


async def test_the_internal_port_serves_nothing_else(deployment: pytest.MonkeyPatch) -> None:
    app = _app()
    async with _on(app, INTERNAL) as internal:
        for path in ("/api/v1/auth/session", "/api/v1/projects", "/healthz", "/docs"):
            response = await internal.get(path)
            assert (response.status_code, response.json()) == (404, NOT_FOUND), path
    async with _on(app, PUBLIC) as public:
        assert (await public.get("/healthz")).status_code == 200


async def test_the_transition_keeps_serving_runs_that_call_the_former_port(
    deployment: pytest.MonkeyPatch,
) -> None:
    deployment.setenv("TRANIBOR_INTERNAL_ALSO_ON_PUBLIC_PORT", "true")
    reset_settings_cache()
    app = _app()
    async with _on(app, PUBLIC) as public:
        assert (await public.get(RUNS_API)).status_code in {401, 403}


async def test_without_an_internal_port_one_listener_serves_everything(
    deployment: pytest.MonkeyPatch,
) -> None:
    deployment.delenv("TRANIBOR_INTERNAL_PORT")
    reset_settings_cache()
    app = _app()
    for port in (PUBLIC, INTERNAL):
        async with _on(app, port) as client:
            assert (await client.get(RUNS_API)).status_code in {401, 403}
            assert (await client.get("/healthz")).status_code == 200


def test_the_two_ports_must_differ() -> None:
    with pytest.raises(ValueError, match="INTERNAL_PORT"):
        Settings(port=8000, internal_port=8000)


def _bound() -> socket.socket:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


async def test_one_process_serves_both_ports_and_each_port_its_own_door(
    deployment: pytest.MonkeyPatch,
) -> None:
    """Two real listeners, on ports the kernel chose, for one application."""
    public, internal = _bound(), _bound()
    deployment.setenv("TRANIBOR_PORT", str(public.getsockname()[1]))
    deployment.setenv("TRANIBOR_INTERNAL_PORT", str(internal.getsockname()[1]))
    reset_settings_cache()
    app = FastAPI()
    install_listener_split(app)
    calls: list[str] = []

    @app.get("/api/v1/internal/ping")
    async def internal_ping() -> dict[str, str]:
        calls.append("internal")
        return {"door": "internal"}

    @app.get("/api/v1/public/ping")
    async def public_ping() -> dict[str, str]:
        calls.append("public")
        return {"door": "public"}

    from tranibor_api.config import get_settings

    task = asyncio.create_task(serve_both(app, get_settings(), (public, internal)))
    try:
        async with httpx.AsyncClient() as client:
            base = {
                "public": f"http://127.0.0.1:{public.getsockname()[1]}",
                "internal": f"http://127.0.0.1:{internal.getsockname()[1]}",
            }
            for _ in range(100):
                try:
                    await client.get(base["public"] + "/nothing")
                    await client.get(base["internal"] + "/nothing")
                    break
                except httpx.TransportError:
                    await asyncio.sleep(0.05)
            assert (await client.get(base["internal"] + "/api/v1/internal/ping")).json() == {
                "door": "internal"
            }
            assert (await client.get(base["public"] + "/api/v1/public/ping")).json() == {"door": "public"}
            assert (await client.get(base["public"] + "/api/v1/internal/ping")).json() == NOT_FOUND
            assert (await client.get(base["internal"] + "/api/v1/public/ping")).json() == NOT_FOUND
        assert calls == ["internal", "public"]
    finally:
        # what a SIGTERM does to the leader: both listeners stop, and the process ends
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        public.close()
        internal.close()


async def _outlives(port: int, idle_s: float) -> bool:
    """Whether a connection answers a second request after `idle_s` seconds without one."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    request = b"GET /nothing HTTP/1.1\r\nHost: api\r\n\r\n"
    try:
        for pause in (0.0, idle_s):
            await asyncio.sleep(pause)
            writer.write(request)
            head = await reader.readuntil(b"\r\n\r\n")
            await reader.readexactly(int(head.lower().split(b"content-length: ")[1].split(b"\r\n")[0]))
        return True
    except (asyncio.IncompleteReadError, ConnectionError):
        return False
    finally:
        writer.close()


@pytest.mark.parametrize(("keep_alive_s", "outlives"), [("1", False), ("30", True)])
async def test_an_idle_connection_stays_open_as_long_as_the_setting_says(
    deployment: pytest.MonkeyPatch, keep_alive_s: str, outlives: bool
) -> None:
    """#3915: a proxy that keeps its connections longer than the API loses the request it sends on one the API
    is closing. Both listeners hold an idle connection for the setting, and no longer."""
    from tranibor_api.config import get_settings

    public, internal = _bound(), _bound()
    ports = [sock.getsockname()[1] for sock in (public, internal)]
    deployment.setenv("TRANIBOR_PORT", str(ports[0]))
    deployment.setenv("TRANIBOR_INTERNAL_PORT", str(ports[1]))
    deployment.setenv("TRANIBOR_HTTP_KEEP_ALIVE_S", keep_alive_s)
    reset_settings_cache()
    for sock in (public, internal):
        sock.listen()  # a client may connect before the server accepts: it waits instead of being refused
    task = asyncio.create_task(serve_both(FastAPI(), get_settings(), (public, internal)))
    try:
        async with asyncio.timeout(30):
            assert await asyncio.gather(*(_outlives(port, 2.5) for port in ports)) == [outlives, outlives]
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        public.close()
        internal.close()


def test_every_way_to_start_the_api_outlasts_the_documented_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    """uvicorn's own default is 5 seconds: a server started without the setting falls back to it."""
    import uvicorn
    from tranibor_api import main, serve
    from tranibor_api.config import get_settings
    from tranibor_api.outposts import alone

    monkeypatch.delenv("TRANIBOR_HTTP_KEEP_ALIVE_S", raising=False)
    monkeypatch.delenv("TRANIBOR_INTERNAL_PORT", raising=False)
    reset_settings_cache()
    kept: list[int] = []
    monkeypatch.setattr(uvicorn, "run", lambda *_, **options: kept.append(options["timeout_keep_alive"]))
    main.main()
    alone.main()
    settings = get_settings()
    kept.append(serve.alone(settings).timeout_keep_alive)
    kept += [server.config.timeout_keep_alive for server in serve.listeners(FastAPI(), settings)]
    assert len(kept) == 5 and min(kept) > 600, kept
