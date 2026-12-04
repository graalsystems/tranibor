"""codex-acp, the real binary, reaches the gateway (S67-12, #2673).

Dev 0.30.3 refused `session/new` with `Authentication required`; the runner never called ACP
`authenticate`. Once past that, codex-acp 0.16.0 ignored `OPENAI_BASE_URL` and the workspace's
`[model] base_url` and called api.openai.com. These tests start the binary the way the runner does
(the backend's environment, the backend's files, the runner's own ACP client) against a fake
OpenAI-compatible server and read where the model call went. Skipped without the binary
(`TRANIBOR_CODEX_ACP`, or `codex-acp` on the PATH: the runner image has it).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from tranibor_runner.acp.client import AcpClient, AgentDidNotStartError, started_session
from tranibor_runner.backends import get_backend
from tranibor_runner.workspace import workspace_env

from .fake_openai_server import FakeOpenAIServer
from .test_units import _minimal_stage_input

BINARY = os.environ.get("TRANIBOR_CODEX_ACP") or shutil.which("codex-acp")

pytestmark = pytest.mark.skipif(BINARY is None, reason="codex-acp is not installed (the runner image has it)")


async def _open(
    tmp_path: Path,
    server: FakeOpenAIServer,
    *,
    gateway_key: str | None,
    prompt: bool,
    extra_env: dict[str, str],
) -> AcpClient:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.gateway_key = gateway_key
    stage_input.model.base_url = server.url  # the platform names the gateway by its root
    backend = get_backend("codex")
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
        **extra_env,
    }
    client = AcpClient([BINARY], cwd=str(workspace), env=env)

    async def open_session(agent: AcpClient) -> None:
        await agent.new_session(str(workspace), [])

    async with started_session(client, open_session):
        if prompt:
            outcome = await client.prompt("say pong", timeout=60)
            assert outcome.stop_reason == "end_turn"
    return client


async def test_the_real_codex_acp_answers_from_the_gateway(tmp_path: Path) -> None:
    server = FakeOpenAIServer()
    try:
        client = await _open(tmp_path, server, gateway_key="sk-test", prompt=True, extra_env={})
    finally:
        server.stop()
    assert "pong" in " ".join(client.outcome.said)
    calls = [r for r in server.requests if r["method"] == "POST"]
    assert [c["path"] for c in calls] == ["/v1/responses"]
    assert calls[0]["auth"] == "Bearer sk-test"
    assert calls[0]["body"]["model"] == "platform/standard"


async def test_the_real_codex_acp_needs_authenticate_for_a_key_of_the_pod(tmp_path: Path) -> None:
    """No gateway key: the agent brings its own (`OPENAI_API_KEY` of the pod). codex-acp 0.16.0 then
    advertises `authMethods` and answers `session/new` with `Authentication required` until the client
    picks one; the client picks `openai-api-key`, the method whose variable is set. No prompt is sent."""
    server = FakeOpenAIServer()
    try:
        client = await _open(
            tmp_path, server, gateway_key=None, prompt=False, extra_env={"OPENAI_API_KEY": "sk-pod"}
        )
    finally:
        server.stop()
    assert client.session_id
    assert {m["id"] for m in client.auth_methods} >= {"openai-api-key"}


async def test_without_authenticate_the_real_codex_acp_refuses_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The finding itself (#2673), kept as a guard that the binary still behaves so."""

    async def no_authenticate(self: AcpClient) -> bool:
        return False

    monkeypatch.setattr(AcpClient, "authenticate", no_authenticate)
    server = FakeOpenAIServer()
    try:
        with pytest.raises(AgentDidNotStartError, match="Authentication required"):
            await _open(
                tmp_path, server, gateway_key=None, prompt=False, extra_env={"OPENAI_API_KEY": "sk-pod"}
            )
    finally:
        server.stop()
    assert server.requests == []
