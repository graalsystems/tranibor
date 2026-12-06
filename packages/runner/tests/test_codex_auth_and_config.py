"""What the codex backend writes, and the ACP `authenticate` step (S67-12, #2673).

Measured against the real codex-acp 0.16.0 (`test_codex_acp_real_binary.py`): a project's
`.codex/config.toml` is not read (the folder is untrusted over ACP), `OPENAI_BASE_URL` is ignored, and
`session/new` answers `Authentication required` until the client authenticates with an advertised method.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest
from tranibor_runner.acp.client import AcpClient, AgentProtocolError
from tranibor_runner.acp.protocol import Response
from tranibor_runner.backends import get_backend

from .test_units import _minimal_stage_input

CODEX_METHODS = [
    {"id": "chatgpt", "name": "Login with ChatGPT"},
    {"type": "env_var", "id": "codex-api-key", "vars": [{"name": "CODEX_API_KEY"}]},
    {"type": "env_var", "id": "openai-api-key", "vars": [{"name": "OPENAI_API_KEY"}]},
]


def test_codex_points_at_the_gateway_in_the_users_configuration(tmp_path: Path) -> None:
    stage_input = _minimal_stage_input(tmp_path)  # base_url = the gateway's root, no `/v1`
    plan = get_backend("codex").launch_plan(stage_input, tmp_path)
    assert ".codex/config.toml" not in plan.files  # an untrusted project's file is not read
    config = tomllib.loads(plan.home_files[".codex/config.toml"])
    assert config["model"] == "platform/standard"
    assert config["model_provider"] == "tranibor"
    assert config["model_providers"]["tranibor"] == {
        "name": "Tranibor gateway",
        "base_url": "http://litellm:4000/v1",
        "env_key": "OPENAI_API_KEY",
        "wire_api": "responses",
    }


def test_a_gateway_url_already_ending_in_v1_is_kept(tmp_path: Path) -> None:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model.base_url = "https://gw.example.com/v1/"
    config = tomllib.loads(
        get_backend("codex").launch_plan(stage_input, tmp_path).home_files[".codex/config.toml"]
    )
    assert config["model_providers"]["tranibor"]["base_url"] == "https://gw.example.com/v1"


def test_without_a_run_key_codex_keeps_its_own_provider(tmp_path: Path) -> None:
    """No gateway: the pod's credentials serve (`openai_env`), so no provider is declared."""
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.gateway_key = None
    config = tomllib.loads(
        get_backend("codex").launch_plan(stage_input, tmp_path).home_files[".codex/config.toml"]
    )
    assert "model_provider" not in config
    assert "model_providers" not in config


def _client(
    env: dict[str, str], replies: list[Response]
) -> tuple[AcpClient, list[tuple[str, dict[str, Any]]]]:
    client = AcpClient(["agent"], cwd=".", env=env)
    client.auth_methods = list(CODEX_METHODS)
    sent: list[tuple[str, dict[str, Any]]] = []

    async def request(method: str, params: dict[str, Any], *, timeout: float = 60.0) -> Response:
        sent.append((method, params))
        return replies.pop(0)

    client.request = request  # type: ignore[method-assign]
    return client, sent


AUTH_REQUIRED = {"code": -32000, "message": "Authentication required"}


async def test_session_new_refused_for_authentication_authenticates_with_the_method_whose_key_is_set() -> (
    None
):
    client, sent = _client(
        {"OPENAI_API_KEY": "sk-run"},
        [
            Response(id=1, error=AUTH_REQUIRED),
            Response(id=2, result={}),
            Response(id=3, result={"sessionId": "s1"}),
        ],
    )
    assert await client.new_session("/ws", []) == "s1"
    assert [m for m, _ in sent] == ["session/new", "authenticate", "session/new"]
    assert sent[1][1] == {"methodId": "openai-api-key"}


async def test_a_refusal_with_no_key_to_offer_stays_a_refusal() -> None:
    client, sent = _client({}, [Response(id=1, error=AUTH_REQUIRED)])
    with pytest.raises(AgentProtocolError, match="Authentication required"):
        await client.new_session("/ws", [])
    assert [m for m, _ in sent] == ["session/new"]


async def test_another_refusal_is_not_answered_with_authenticate() -> None:
    client, sent = _client(
        {"OPENAI_API_KEY": "sk-run"}, [Response(id=1, error={"code": -32602, "message": "Invalid params"})]
    )
    with pytest.raises(AgentProtocolError, match="Invalid params"):
        await client.new_session("/ws", [])
    assert [m for m, _ in sent] == ["session/new"]


async def test_a_refused_authenticate_is_reported_as_such() -> None:
    client, _ = _client(
        {"OPENAI_API_KEY": "sk-run"},
        [Response(id=1, error=AUTH_REQUIRED), Response(id=2, error={"code": -32603, "message": "boom"})],
    )
    with pytest.raises(AgentProtocolError, match=r"authenticate \(openai-api-key\) refused"):
        await client.new_session("/ws", [])
