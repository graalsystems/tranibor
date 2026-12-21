# SPDX-License-Identifier: Apache-2.0
"""S104-04: the constants `tranibor_core.code_launch` copies (the CLI cannot import the runner) equal the
runner's."""

from __future__ import annotations

from tranibor_contracts.stage import ModelRef
from tranibor_core import code_launch
from tranibor_core.code_launch import CodeLaunchInput, plan_launch
from tranibor_runner.backends.base import Backend
from tranibor_runner.backends.claude_code import CLAUDE_CODE_QUIET_ENV, ClaudeCodeBackend
from tranibor_runner.backends.others import opencode_model_key


def _model(name: str = "claude-sonnet-5-5", provider: str | None = None) -> ModelRef:
    return ModelRef(litellm_model=name, base_url="https://door.example.test", provider_model=provider)


def test_quiet_env_equals_the_runners() -> None:
    assert dict(code_launch.CLAUDE_QUIET_ENV) == CLAUDE_CODE_QUIET_ENV


def test_pins_equal_model_env_pins() -> None:
    env = ClaudeCodeBackend().model_env(_model(), "key")
    pinned = {name for name, value in env.items() if value == "claude-sonnet-5-5"} - {"ANTHROPIC_MODEL"}
    assert pinned == set(code_launch.CLAUDE_MODEL_PINS)


def test_gateway_variables_equal_anthropic_env() -> None:
    assert set(Backend.anthropic_env(_model(), "key")) == set(code_launch.CLAUDE_GATEWAY_VARIABLES)


def test_the_plan_env_carries_the_runners_model_variables() -> None:
    plan = plan_launch(
        CodeLaunchInput(
            tool="claude-code",
            credential="gateway",
            session_dir="/s",
            mcp_url="https://m",
            mcp_token="t",  # gitleaks:allow
            model="claude-sonnet-5-5",
            model_door_url="https://door.example.test",
            model_key="key",  # gitleaks:allow
        )
    )
    runner = ClaudeCodeBackend().model_env(_model(), "key")
    for name, value in runner.items():
        if name in code_launch.CLAUDE_MODEL_PINS or name in code_launch.CLAUDE_QUIET_ENV:
            assert plan.env[name] == value


def test_opencode_model_key_equals_the_runners() -> None:
    for name, provider in [
        ("platform/standard", "claude-sonnet-5-5"),
        ("platform/standard", "qwen3"),
        ("claude-sonnet-5-5", None),
        ("qwen3", None),
    ]:
        assert code_launch.opencode_model_key(name, provider) == opencode_model_key(_model(name, provider))


def test_opencode_key_variable_is_the_runners_openai_key() -> None:
    assert code_launch.OPENCODE_KEY_VARIABLE in Backend.openai_env(_model(), "key")
