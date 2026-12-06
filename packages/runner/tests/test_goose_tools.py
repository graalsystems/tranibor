"""goose has tools: the `developer` builtin and the platform's MCP servers (S67-12, #2753).

Dev 0.30.7: a goose run answered "I have no tools available in this session" and ended without its
`result.json`. Measured with the REAL goose 1.9.0 over ACP: it enables the extensions of
`$HOME/.config/goose/config.yaml` at start and ignores the `mcpServers` of `session/new`; with no
`extensions:` block the model is offered no `developer` tool either. The config the runner wrote also
sat in the workspace, which is not goose's `$HOME`. The first tests pin what the backend writes; the
last two start the real binary (skipped without it: `TRANIBOR_GOOSE`, or `goose` on the PATH, which the
runner image has) against a fake OpenAI-compatible server that asks for the platform tool.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_contracts.stage import McpServerRef
from tranibor_runner.acp.client import AcpClient, started_session
from tranibor_runner.backends import get_backend
from tranibor_runner.mcp_probe import without_unanswering_servers
from tranibor_runner.workspace import workspace_env

from .fake_mcp_server import FakeMcpHttpServer
from .fake_openai_server import FakeOpenAIServer
from .test_mcp_probe import SilentServer
from .test_units import _minimal_stage_input

BINARY = os.environ.get("TRANIBOR_GOOSE") or shutil.which("goose")
CONFIG = ".config/goose/config.yaml"


def _config(tmp_path: Path, mcp: dict[str, McpServerRef]) -> dict[str, Any]:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.tools.mcp = mcp
    plan = get_backend("goose").launch_plan(stage_input, tmp_path)
    assert CONFIG not in plan.files, "goose never reads a config in the workspace: its HOME is elsewhere"
    parsed = yaml.safe_load(plan.home_files[CONFIG])
    assert isinstance(parsed, dict)
    return parsed


def test_the_config_goes_to_goose_s_home_with_the_model_and_the_developer_extension(tmp_path: Path) -> None:
    config = _config(tmp_path, {})
    assert config["GOOSE_PROVIDER"] == "openai"
    assert config["GOOSE_MODEL"] == "platform/standard"
    assert config["GOOSE_MODE"] == "auto"
    assert config["extensions"]["developer"] == {
        "enabled": True,
        "type": "builtin",
        "name": "developer",
        "timeout": 300,
    }


def test_an_http_platform_server_becomes_a_streamable_http_extension_with_its_headers(
    tmp_path: Path,
) -> None:
    extensions = _config(
        tmp_path,
        {"memory": McpServerRef(url="http://memory:8432/mcp", env={"Authorization": "Bearer x"})},
    )["extensions"]
    assert extensions["memory"] == {
        "enabled": True,
        "type": "streamable_http",
        "name": "memory",
        "uri": "http://memory:8432/mcp",
        "headers": {"Authorization": "Bearer x"},
        "timeout": 300,
    }
    assert "developer" in extensions


def test_a_stdio_platform_server_becomes_a_stdio_extension(tmp_path: Path) -> None:
    extensions = _config(
        tmp_path, {"tools": McpServerRef(command=["/bin/tools", "--serve", "a b"], env={"K": "v: 1"})}
    )["extensions"]
    assert extensions["tools"] == {
        "enabled": True,
        "type": "stdio",
        "name": "tools",
        "cmd": "/bin/tools",
        "args": ["--serve", "a b"],
        "envs": {"K": "v: 1"},
        "timeout": 300,
    }


async def _turn_calling_the_platform_tool(
    tmp_path: Path, mcp: dict[str, McpServerRef]
) -> tuple[FakeOpenAIServer, AcpClient]:
    server = FakeOpenAIServer(tool_call=("validate_result", {}))
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model.base_url = server.url
    stage_input.tools.mcp = mcp
    backend = get_backend("goose")
    # What the runner does before the launch plan: a server that does not answer is left out (#2757).
    stage_input, _ = await without_unanswering_servers(stage_input, timeout=3)
    plan = backend.launch_plan(stage_input, tmp_path)
    workspace, home = tmp_path / "ws", tmp_path / "home"
    workspace.mkdir()
    home.mkdir()
    plan.materialize(workspace)
    plan.materialize_home(home)
    assert BINARY is not None
    env = {
        **plan.env,
        **backend.model_env(stage_input.model, stage_input.gateway_key),
        **workspace_env(stage_input),
        "HOME": str(home),
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1",
    }
    client = AcpClient([BINARY, "acp"], cwd=str(workspace), env=env)

    async def open_session(agent: AcpClient) -> None:
        # What the runner does: the servers go in `session/new` too, though goose 1.9.0 ignores them.
        await agent.new_session(str(workspace), backend.mcp_servers(stage_input))

    try:
        async with started_session(client, open_session):
            outcome = await client.prompt("validate the result", timeout=90)
    finally:
        server.stop()
    assert outcome.stop_reason == "end_turn"
    return server, client


def _offered(server: FakeOpenAIServer) -> list[str]:
    first = next(r for r in server.requests if r["method"] == "POST")
    return [t["function"]["name"] for t in first["body"]["tools"]]


@pytest.mark.skipif(BINARY is None, reason="goose is not installed (the runner image has it)")
async def test_the_real_goose_calls_an_http_platform_tool_and_is_offered_the_developer_tools(
    tmp_path: Path,
) -> None:
    mcp = FakeMcpHttpServer()
    try:
        server, client = await _turn_calling_the_platform_tool(
            tmp_path, {"platform": McpServerRef(url=mcp.url, env={"Authorization": "Bearer t"})}
        )
    finally:
        mcp.stop()
    offered = _offered(server)
    assert "platform__validate_result" in offered
    assert {"developer__shell", "developer__text_editor"} <= set(offered)
    assert [c["name"] for c in mcp.calls] == ["validate_result"]
    assert {r["auth"] for r in mcp.requests} == {"Bearer t"}
    assert client.outcome.tool_calls >= 1  # the runner sees `tool_call` updates
    assert "pong" in " ".join(client.outcome.said)


@pytest.mark.skipif(BINARY is None, reason="goose is not installed (the runner image has it)")
async def test_the_real_goose_calls_a_stdio_platform_tool(tmp_path: Path) -> None:
    log = tmp_path / "mcp-calls.log"
    fake = Path(__file__).with_name("fake_mcp_server.py")
    server, client = await _turn_calling_the_platform_tool(
        tmp_path, {"platform": McpServerRef(command=[sys.executable, str(fake), str(log)])}
    )
    assert "platform__validate_result" in _offered(server)
    assert '"validate_result"' in log.read_text()
    assert client.outcome.tool_calls >= 1


@pytest.mark.skipif(BINARY is None, reason="goose is not installed (the runner image has it)")
@pytest.mark.parametrize("dead", ["silent", "refused"])
async def test_the_real_goose_starts_and_calls_the_live_tool_with_one_dead_extension(
    tmp_path: Path, dead: str
) -> None:
    mcp = FakeMcpHttpServer()
    silent = SilentServer()
    refused = "http://127.0.0.1:9/mcp"
    try:
        server, client = await _turn_calling_the_platform_tool(
            tmp_path,
            {
                "dead": McpServerRef(url=silent.url if dead == "silent" else refused),
                "platform": McpServerRef(url=mcp.url),
            },
        )
    finally:
        mcp.stop()
        silent.stop()
    assert "platform__validate_result" in _offered(server)
    assert [c["name"] for c in mcp.calls] == ["validate_result"]
    assert client.outcome.tool_calls >= 1
