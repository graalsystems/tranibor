"""goose reaches the model gateway, not api.openai.com (S67-12, #2674).

Dev 0.30.3: goose 1.9.0 was given `OPENAI_BASE_URL` and called `api.openai.com` (refused by the
egress proxy). Its openai provider reads `OPENAI_HOST` and `OPENAI_BASE_PATH`; `OPENAI_BASE_URL` is
ignored. The first tests pin what the backend sets, the last starts the REAL goose over ACP against a
fake OpenAI-compatible server (skipped without the binary: `TRANIBOR_GOOSE`, or `goose` on the PATH,
which the runner image has).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from tranibor_runner.acp.client import AcpClient, started_session
from tranibor_runner.backends import get_backend
from tranibor_runner.workspace import workspace_env

from .fake_openai_server import FakeOpenAIServer
from .test_units import _minimal_stage_input

BINARY = os.environ.get("TRANIBOR_GOOSE") or shutil.which("goose")


@pytest.mark.parametrize(
    ("base_url", "host", "path"),
    [
        ("http://litellm:4000", "http://litellm:4000", "v1/chat/completions"),
        ("http://litellm:4000/", "http://litellm:4000", "v1/chat/completions"),
        ("http://127.0.0.1:4001/v1", "http://127.0.0.1:4001", "v1/chat/completions"),
        ("https://gw.example.com/llm/v1/", "https://gw.example.com", "llm/v1/chat/completions"),
        ("https://gw.example.com/llm", "https://gw.example.com", "llm/v1/chat/completions"),
    ],
)
def test_goose_is_given_the_gateway_as_host_and_base_path(
    tmp_path: Path, base_url: str, host: str, path: str
) -> None:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model.base_url = base_url
    env = get_backend("goose").model_env(stage_input.model, "sk-run")
    assert env["OPENAI_HOST"] == host
    assert env["OPENAI_BASE_PATH"] == path
    assert env["OPENAI_API_KEY"] == "sk-run"
    assert env["GOOSE_PROVIDER"] == "openai"
    assert env["GOOSE_MODEL"] == "platform/standard"


def test_without_a_run_key_goose_keeps_the_pods_own_endpoint(tmp_path: Path) -> None:
    """No gateway: the pod's credentials serve, so no host is forced (same rule as `openai_env`)."""
    stage_input = _minimal_stage_input(tmp_path)
    env = get_backend("goose").model_env(stage_input.model, None)
    assert "OPENAI_HOST" not in env
    assert "OPENAI_BASE_PATH" not in env


@pytest.mark.skipif(BINARY is None, reason="goose is not installed (the runner image has it)")
async def test_the_real_goose_sends_its_prompt_to_the_gateway(tmp_path: Path) -> None:
    server = FakeOpenAIServer()
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model.base_url = server.url  # the platform names the gateway by its root
    # No platform tool here: goose 1.9.0 waits for every configured MCP server at start (and forever for
    # one that does not answer), and nothing listens on the fixture's URL (#2753).
    stage_input.tools.mcp = {}
    backend = get_backend("goose")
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
        # A call that misses the fake server fails here instead of reaching api.openai.com.
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1",
    }
    client = AcpClient([BINARY, "acp"], cwd=str(workspace), env=env)

    async def open_session(agent: AcpClient) -> None:
        await agent.new_session(str(workspace), [])

    try:
        async with started_session(client, open_session):
            outcome = await client.prompt("say pong", timeout=60)
    finally:
        server.stop()
    assert outcome.stop_reason == "end_turn"
    assert "pong" in " ".join(client.outcome.said)
    calls = [r for r in server.requests if r["method"] == "POST"]
    assert [c["path"] for c in calls] == ["/v1/chat/completions"]
    assert calls[0]["auth"] == "Bearer sk-test"
    assert calls[0]["body"]["model"] == "platform/standard"
