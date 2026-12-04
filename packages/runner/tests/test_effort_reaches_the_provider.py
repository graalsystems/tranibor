# SPDX-License-Identifier: Apache-2.0
"""The run's effort leaves the runner as the provider's parameter (ADR 0255), whichever way the agent calls.

A fake gateway records what it receives: the container asks for what it likes, the run's effort is what
arrives. Each coding agent's own configuration carries it too, outside a container.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from tranibor_contracts import AgentRef, HostedCall, ModelRef, StageInput
from tranibor_core.hosted import LOOPBACK_KEY
from tranibor_runner.backends import get_backend
from tranibor_runner.loopback.model import ModelProxy

from .test_units import _minimal_stage_input

IMAGE = "registry.example/acme/triage@sha256:" + "a" * 64
LOOPBACK = {"authorization": f"Bearer {LOOPBACK_KEY}"}


def _model(real: str, effort: str | None, api: str = "openai") -> ModelRef:
    params: dict[str, Any] = {"effort": effort} if effort else {}
    return ModelRef(
        litellm_model="platform/strong",
        provider_model=real,
        base_url="http://gateway:4000/v1",
        api_format=api,
        params=params,
    )


async def _call(
    base: StageInput, model: ModelRef, path: str, body: dict[str, Any]
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    seen: list[httpx.Request] = []
    recorded: list[tuple[str, dict[str, Any]]] = []

    def gateway(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "x"})

    async def record(type_: str, payload: dict[str, Any]) -> None:
        recorded.append((type_, payload))

    stage = base.model_copy(
        update={
            "agent": AgentRef(backend="hosted"),
            "model": model,
            "gateway_key": "run-key",
            "hosted": HostedCall(image=IMAGE, agent_slug="triage", agent_version=1),
        }
    )
    proxy = ModelProxy(stage, record, transport=httpx.MockTransport(gateway), measure=False)
    container = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=proxy.app()), base_url="http://127.0.0.1:4001"
    )
    answer = await container.post(path, json=body, headers=LOOPBACK)
    assert answer.status_code == 200, answer.text
    return json.loads(seen[0].content), recorded


@pytest.mark.asyncio
async def test_a_chat_completion_carries_reasoning_effort(tmp_path: Path) -> None:
    base = _minimal_stage_input(tmp_path)
    sent, recorded = await _call(
        base,
        _model("openai/gpt-5.1", "high"),
        "/v1/chat/completions",
        {"model": "whatever", "messages": [], "reasoning_effort": "low"},
    )
    assert sent["reasoning_effort"] == "high", "the container's own value is the run's to replace"
    assert (
        "hosted.model_call",
        {"turn": 1, "path": "chat/completions", "status": 200, "effort": "reasoning_effort=high"},
    ) in recorded


@pytest.mark.asyncio
async def test_a_messages_call_to_a_current_claude_carries_the_level(tmp_path: Path) -> None:
    sent, _ = await _call(
        _minimal_stage_input(tmp_path),
        _model("anthropic/claude-sonnet-5", "max", "anthropic"),
        "/v1/messages",
        {"model": "x", "max_tokens": 1000, "messages": []},
    )
    assert sent["output_config"] == {"effort": "max"}
    assert sent["thinking"] == {"type": "adaptive"}


@pytest.mark.asyncio
async def test_a_messages_call_to_an_older_claude_carries_a_budget(tmp_path: Path) -> None:
    sent, _ = await _call(
        _minimal_stage_input(tmp_path),
        _model("anthropic/claude-sonnet-4-5", "medium", "anthropic"),
        "/v1/messages",
        {"model": "x", "max_tokens": 8000, "messages": []},
    )
    assert sent["thinking"] == {"type": "enabled", "budget_tokens": 4096}


@pytest.mark.asyncio
async def test_a_responses_call_carries_the_reasoning_object(tmp_path: Path) -> None:
    sent, _ = await _call(
        _minimal_stage_input(tmp_path),
        _model("openai/gpt-5.2", "max"),
        "/v1/responses",
        {"model": "x", "input": "hi"},
    )
    assert sent["reasoning"] == {"effort": "xhigh"}


@pytest.mark.asyncio
async def test_a_gemini_call_carries_the_thinking_budget(tmp_path: Path) -> None:
    sent, _ = await _call(
        _minimal_stage_input(tmp_path),
        _model("gemini/gemini-2.5-pro", "low", "gemini"),
        "/v1beta/models/gemini-2.5-pro:generateContent",
        {"contents": []},
    )
    assert sent["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 1024}


@pytest.mark.asyncio
async def test_auto_leaves_the_call_exactly_as_the_container_made_it(tmp_path: Path) -> None:
    body = {"model": "x", "messages": [], "reasoning_effort": "low"}
    for effort in (None, "auto"):
        sent, recorded = await _call(
            _minimal_stage_input(tmp_path),
            _model("openai/gpt-5.1", effort),
            "/v1/chat/completions",
            dict(body),
        )
        assert sent["reasoning_effort"] == "low"
        assert all("effort" not in payload for _, payload in recorded)


# ───────────────────────── the coding agents' own configuration ─────────────────────────


def _stage(tmp_path: Path, model: ModelRef) -> StageInput:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model = model
    return stage_input


def test_claude_code_is_given_the_level_in_its_environment(tmp_path: Path) -> None:
    backend = get_backend("claude-code")
    model = _model("anthropic/claude-sonnet-5", "max", "anthropic")
    assert backend.model_env(model, "k")["CLAUDE_CODE_EFFORT_LEVEL"] == "max"
    assert "CLAUDE_CODE_EFFORT_LEVEL" not in backend.model_env(
        _model("anthropic/claude-sonnet-5", None, "anthropic"), "k"
    )
    assert "CLAUDE_CODE_EFFORT_LEVEL" not in backend.model_env(
        _model("anthropic/claude-sonnet-5", "auto", "anthropic"), "k"
    )


def test_codex_is_given_the_level_before_its_first_table(tmp_path: Path) -> None:
    plan = get_backend("codex").launch_plan(_stage(tmp_path, _model("openai/gpt-5.2", "max")), tmp_path)
    config = plan.home_files[".codex/config.toml"]
    assert config.startswith('model_reasoning_effort = "xhigh"\n')
    assert config.index("model_reasoning_effort") < config.index("[model_providers.")
    plain = get_backend("codex").launch_plan(_stage(tmp_path, _model("openai/gpt-5.2", None)), tmp_path)
    assert "model_reasoning_effort" not in plain.home_files[".codex/config.toml"]


def _the_one_provider(config: str) -> dict[str, Any]:
    """The only provider the file declares, whatever its key is called."""
    (provider,) = json.loads(config)["provider"].values()
    return provider


def test_opencode_is_given_the_level_as_a_model_option(tmp_path: Path) -> None:
    plan = get_backend("opencode").launch_plan(_stage(tmp_path, _model("openai/gpt-5.1", "medium")), tmp_path)
    models = _the_one_provider(plan.files["opencode.json"])["models"]
    assert models["platform/strong"]["options"] == {"reasoningEffort": "medium"}
    plain = get_backend("opencode").launch_plan(_stage(tmp_path, _model("openai/gpt-5.1", None)), tmp_path)
    assert "options" not in _the_one_provider(plain.files["opencode.json"])["models"]["platform/strong"]


@pytest.mark.parametrize("name", ["gemini-cli", "goose", "copilot-cli"])
def test_a_backend_that_cannot_carry_an_effort_says_so(name: str) -> None:
    assert get_backend(name).native_effort is False


@pytest.mark.parametrize("name", ["claude-code", "codex", "opencode"])
def test_a_backend_that_carries_it_says_so(name: str) -> None:
    assert get_backend(name).native_effort is True
