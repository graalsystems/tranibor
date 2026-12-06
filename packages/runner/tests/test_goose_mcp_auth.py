"""goose and an MCP server that wants a credential (#2821, S67-12).

goose 1.9.0's MCP client (rmcp 0.6.2) takes an HTTP 401 for "authorization required" and starts an
interactive OAuth flow ("Open the following URL to authorize memory: ..."): `initialize` is never
answered and the run fails after 60 s. Measured with the REAL binary against a server that answers 401
without `Authorization: Bearer ...`: it stalls with no header configured. With the header it calls the
tool, directly or through the runner's MCP relay (which adds the header itself). So the probe that runs
before the config is written treats a 401/403 with the step's own headers as "unusable" and leaves the
server out, saying `unauthorized`; the run then starts without it instead of stalling.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from tranibor_contracts.stage import McpServerRef
from tranibor_runner.backends import get_backend
from tranibor_runner.guardrails import GuardRails
from tranibor_runner.loopback.mcp import McpProxy
from tranibor_runner.mcp_probe import without_unanswering_servers
from tranibor_runner.runner import Runner

from .fake_mcp_server import FakeMcpHttpServer
from .test_goose_tools import BINARY, _offered, _turn_calling_the_platform_tool
from .test_mcp_probe import _Journal
from .test_units import _minimal_stage_input

SECRET = "Bearer s3cret"


async def _noop(_type: str, _payload: dict[str, Any]) -> None:
    return None


@contextlib.asynccontextmanager
async def _relay(tmp_path: Path, upstream: McpServerRef) -> AsyncIterator[str]:
    """The runner's MCP relay (what `agent_view` points an agent at) in front of `upstream`."""
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.tools.mcp = {"memory": upstream}
    guards = GuardRails(stage_input.permissions, list(stage_input.allowed_paths), workspace="/w")
    proxy = McpProxy(stage_input, _noop, guards, verbatim=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(proxy.app(), host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    )
    server.capture_signals = contextlib.nullcontext  # type: ignore[method-assign,assignment]
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}/mcp/memory"
    finally:
        server.should_exit = True
        await task
        await proxy.aclose()


async def test_a_server_that_refuses_the_steps_credential_is_left_out_as_unauthorized(
    tmp_path: Path,
) -> None:
    upstream = FakeMcpHttpServer(bearer=SECRET.removeprefix("Bearer "))
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {
            "granted": McpServerRef(url=upstream.url, env={"Authorization": SECRET}),
            "no_header": McpServerRef(url=upstream.url),
            "wrong": McpServerRef(url=upstream.url, env={"Authorization": "Bearer nope"}),
        }
        kept, dead = await without_unanswering_servers(stage_input, timeout=2)
    finally:
        upstream.stop()
    assert list(kept.tools.mcp) == ["granted"]
    assert sorted(dead) == ["no_header", "wrong"]
    assert all(why.startswith("unauthorized: HTTP 401") for why in dead.values())


async def test_the_journal_names_unauthorized_servers_apart_from_dead_ones(tmp_path: Path) -> None:
    upstream = FakeMcpHttpServer(bearer="x")
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {
            "memory": McpServerRef(url=upstream.url),
            "gone": McpServerRef(url="http://127.0.0.1:9/mcp"),
        }
        journal = _Journal()
        runner: Any = Runner.__new__(Runner)
        runner.launcher = None
        kept = await runner._withhold_unanswering(stage_input, get_backend("goose"), journal)
    finally:
        upstream.stop()
    assert kept.tools.mcp == {}
    by_reason = {p["reason"]: p for _, p in journal.events}
    assert by_reason["unauthorized"]["servers"] == ["memory"]
    assert by_reason["no_answer"]["servers"] == ["gone"]


@pytest.mark.skipif(BINARY is None, reason="goose is not installed (the runner image has it)")
async def test_the_real_goose_starts_and_calls_the_live_tool_when_a_server_wants_a_credential_it_has_not(
    tmp_path: Path,
) -> None:
    """Without the probe's verdict this stalls: `initialize` unanswered for 60 s, the OAuth URL in stderr."""
    protected = FakeMcpHttpServer(bearer="s3cret")
    live = FakeMcpHttpServer()
    try:
        server, client = await _turn_calling_the_platform_tool(
            tmp_path,
            {"memory": McpServerRef(url=protected.url), "platform": McpServerRef(url=live.url)},
        )
    finally:
        protected.stop()
        live.stop()
    assert "platform__validate_result" in _offered(server)
    assert [c["name"] for c in live.calls] == ["validate_result"]
    assert protected.calls == []
    assert client.outcome.tool_calls >= 1


@pytest.mark.skipif(BINARY is None, reason="goose is not installed (the runner image has it)")
async def test_the_real_goose_calls_a_credentialed_tool_through_the_relay_which_adds_the_header(
    tmp_path: Path,
) -> None:
    protected = FakeMcpHttpServer(bearer="s3cret")
    try:
        async with _relay(tmp_path, McpServerRef(url=protected.url, env={"Authorization": SECRET})) as url:
            server, client = await _turn_calling_the_platform_tool(
                tmp_path, {"memory": McpServerRef(url=url)}
            )
    finally:
        protected.stop()
    assert "memory__validate_result" in _offered(server)
    assert [c["name"] for c in protected.calls] == ["validate_result"]
    assert {r["auth"] for r in protected.requests} == {SECRET}, "no request reached the server bare"
    assert client.outcome.tool_calls >= 1


ECPHORIA_LIKE = {"answers_notifications": True}


@pytest.mark.skipif(BINARY is None, reason="goose is not installed (the runner image has it)")
async def test_the_real_goose_calls_the_memory_tool_through_the_relay_though_the_server_answers_notifications(
    tmp_path: Path,
) -> None:
    """#2838: the memory server as the orchestrator builds it (bearer, tenant header, scope, tool list)
    that answers `notifications/initialized` with a 200 JSON body, as Ecphoria's `/mcp` does. Straight to
    goose that stalls `initialize` 60 s in an OAuth flow ("Dynamic registration failed"); the relay
    answers the notification 202 itself."""
    protected = FakeMcpHttpServer(bearer="s3cret", **ECPHORIA_LIKE)
    upstream = McpServerRef(
        url=protected.url,
        env={"Authorization": SECRET, "X-Ecphoria-Tenant": "acme"},
        scope_arguments={"tenant_id": "acme"},
        allowed_tools=["validate_result"],
    )
    try:
        async with _relay(tmp_path, upstream) as url:
            server, client = await _turn_calling_the_platform_tool(
                tmp_path, {"memory": McpServerRef(url=url)}
            )
    finally:
        protected.stop()
    assert "memory__validate_result" in _offered(server)
    assert [c["name"] for c in protected.calls] == ["validate_result"]
    assert client.outcome.tool_calls >= 1


async def test_the_relay_answers_a_notification_202_with_no_body(tmp_path: Path) -> None:
    protected = FakeMcpHttpServer(bearer="s3cret", **ECPHORIA_LIKE)
    try:
        async with (
            _relay(tmp_path, McpServerRef(url=protected.url, env={"Authorization": SECRET})) as url,
            httpx.AsyncClient() as http,
        ):
            note = await http.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
            call = await http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    finally:
        protected.stop()
    assert (note.status_code, note.content) == (202, b"")
    assert call.status_code == 200 and call.json()["result"]["tools"], "a request is still answered"


async def test_a_notification_the_server_refuses_is_not_turned_into_a_202(tmp_path: Path) -> None:
    protected = FakeMcpHttpServer(bearer="s3cret")
    try:
        async with (
            _relay(tmp_path, McpServerRef(url=protected.url)) as url,  # no credential
            httpx.AsyncClient() as http,
        ):
            note = await http.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    finally:
        protected.stop()
    assert note.status_code == 401


async def test_the_probe_withholds_a_server_goose_cannot_finish_the_handshake_with(tmp_path: Path) -> None:
    """Straight to goose (no relay) a notification answered with a body is the OAuth stall; through the
    relay (`relayed`) it is not, the relay answers 202."""
    upstream = FakeMcpHttpServer(**ECPHORIA_LIKE)
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {"memory": McpServerRef(url=upstream.url)}
        kept, dead = await without_unanswering_servers(stage_input, timeout=2)
        kept_relayed, dead_relayed = await without_unanswering_servers(
            stage_input, timeout=2, relayed=frozenset({"memory"})
        )
    finally:
        upstream.stop()
    assert kept.tools.mcp == {} and dead["memory"].startswith("handshake: HTTP 200")
    assert list(kept_relayed.tools.mcp) == ["memory"] and dead_relayed == {}


async def test_the_journal_says_handshake_for_it(tmp_path: Path) -> None:
    upstream = FakeMcpHttpServer(**ECPHORIA_LIKE)
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {"memory": McpServerRef(url=upstream.url)}
        journal = _Journal()
        runner: Any = Runner.__new__(Runner)
        runner.launcher = None
        kept = await runner._withhold_unanswering(stage_input, get_backend("goose"), journal)
    finally:
        upstream.stop()
    assert kept.tools.mcp == {}
    assert [(k, p["reason"], p["servers"]) for k, p in journal.events] == [
        ("agent.mcp_withheld", "handshake", ["memory"])
    ]


async def test_the_probe_runs_the_handshake_a_well_behaved_server_passes(tmp_path: Path) -> None:
    upstream = FakeMcpHttpServer(bearer="s3cret")
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {"ok": McpServerRef(url=upstream.url, env={"Authorization": SECRET})}
        kept, dead = await without_unanswering_servers(stage_input, timeout=2)
    finally:
        upstream.stop()
    assert list(kept.tools.mcp) == ["ok"] and dead == {}
    assert [r["method"] for r in upstream.requests] == ["initialize", "notifications/initialized"]


async def test_a_server_behind_the_relay_is_kept_in_a_container_and_withheld_without_one(
    tmp_path: Path,
) -> None:
    upstream = FakeMcpHttpServer(bearer="s3cret", **ECPHORIA_LIKE)
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {"memory": McpServerRef(url=upstream.url, env={"Authorization": SECRET})}
        runner: Any = Runner.__new__(Runner)
        runner.launcher = object()  # an agent in a container: `agent_view` points it at the relay
        in_container = await runner._withhold_unanswering(stage_input, get_backend("goose"), _Journal())
        runner.launcher = None  # the agent's own child talks to the server itself
        direct = await runner._withhold_unanswering(stage_input, get_backend("goose"), _Journal())
    finally:
        upstream.stop()
    assert list(in_container.tools.mcp) == ["memory"]
    assert direct.tools.mcp == {}
