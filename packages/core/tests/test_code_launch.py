# SPDX-License-Identifier: Apache-2.0
"""S104-04: a code session's launch is planned in one pure module (ADR 0344 §3, §4, §7)."""

from __future__ import annotations

import json

import pytest
from tranibor_core.code_launch import (
    CLAUDE_MODEL_PINS,
    FIRST_PROMPT,
    CodeLaunchError,
    CodeLaunchInput,
    plan_launch,
)

# gitleaks:allow
KEY = "sk-code-session-key-1234"
# gitleaks:allow
TOKEN = "mcp-token-abcdef-5678"
DIR = "/home/user/.cache/tranibor/code/s1"


def _input(**changes: object) -> CodeLaunchInput:
    base: dict[str, object] = {
        "tool": "claude-code",
        "credential": "gateway",
        "session_dir": DIR,
        "mcp_url": "https://api.example.test/mcp",
        "mcp_token": TOKEN,
        "model": "claude-sonnet-5-5",
        "model_door_url": "https://door.example.test",
        "model_key": KEY,
    }
    return CodeLaunchInput(**{**base, **changes})  # type: ignore[arg-type]


def test_claude_code_gateway_plan() -> None:
    plan = plan_launch(_input())
    assert plan.command == [
        "claude", "--mcp-config", f"{DIR}/mcp.json", "--settings", f"{DIR}/settings.json", FIRST_PROMPT,
    ]  # fmt: skip
    assert plan.env["ANTHROPIC_BASE_URL"] == "https://door.example.test"
    assert plan.env["ANTHROPIC_AUTH_TOKEN"] == KEY
    for name in CLAUDE_MODEL_PINS:
        assert plan.env[name] == "claude-sonnet-5-5"
    assert "CLAUDE_CODE_MAX_OUTPUT_TOKENS" not in plan.env
    assert plan.env["DISABLE_TELEMETRY"] == "1"
    assert "ANTHROPIC_API_KEY" in plan.unset
    mcp = json.loads(plan.files[f"{DIR}/mcp.json"])["mcpServers"]["tranibor"]
    assert mcp["url"] == "https://api.example.test/mcp"
    assert mcp["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    assert json.loads(plan.files[f"{DIR}/settings.json"]) == {"model": "claude-sonnet-5-5"}
    assert all(path.startswith(DIR + "/") for path in plan.files)


def test_claude_code_subscription_plan_sets_no_model_variable_and_unsets_all() -> None:
    plan = plan_launch(_input(credential="subscription", model=None, model_door_url=None, model_key=None))
    assert not set(plan.env) & {
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_API_KEY",
        *CLAUDE_MODEL_PINS,
    }
    assert {"ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", *CLAUDE_MODEL_PINS} <= set(
        plan.unset
    )
    assert f"{DIR}/mcp.json" in plan.files  # the MCP configuration is the same
    assert json.loads(plan.files[f"{DIR}/settings.json"]) == {}


def test_opencode_gateway_plan() -> None:
    plan = plan_launch(_input(tool="opencode", model="platform/standard", provider_model="claude-sonnet-5-5"))
    assert plan.command[0] == "opencode"
    assert plan.env["OPENCODE_CONFIG"] == f"{DIR}/opencode.json"
    assert plan.env["OPENAI_API_KEY"] == KEY
    config = json.loads(plan.files[f"{DIR}/opencode.json"])
    provider = config["provider"]["tranibor"]
    assert provider["options"]["baseURL"] == "https://door.example.test/v1"
    assert provider["options"]["apiKey"] == "{env:OPENAI_API_KEY}"
    # The S4-14 lesson: a neutral alias is keyed so that it carries `anthropic`; the request keeps its id.
    assert config["model"] == "tranibor/anthropic/platform/standard"
    assert provider["models"]["anthropic/platform/standard"]["id"] == "platform/standard"
    assert config["mcp"]["tranibor"] == {
        "type": "remote",
        "url": "https://api.example.test/mcp",
        "enabled": True,
        "headers": {"Authorization": f"Bearer {TOKEN}"},
    }


def test_opencode_leaves_a_non_claude_model_alone() -> None:
    plan = plan_launch(_input(tool="opencode", model="qwen3-30b", provider_model="qwen3-30b"))
    assert json.loads(plan.files[f"{DIR}/opencode.json"])["model"] == "tranibor/qwen3-30b"


@pytest.mark.parametrize("tool", ["claude-code", "opencode"])
def test_the_key_and_the_token_never_appear_in_the_command(tool: str) -> None:
    plan = plan_launch(_input(tool=tool))
    assert KEY not in " ".join(plan.command)
    assert TOKEN not in " ".join(plan.command)
    assert KEY not in "".join(plan.files.values())
    assert KEY not in repr(plan) and KEY not in repr(_input(tool=tool))
    assert TOKEN not in repr(plan) and TOKEN not in repr(_input(tool=tool))


def test_unset_holds_the_provider_variables() -> None:
    assert "ANTHROPIC_API_KEY" in plan_launch(_input()).unset
    assert {"OPENAI_BASE_URL", "ANTHROPIC_AUTH_TOKEN"} <= set(plan_launch(_input(tool="opencode")).unset)


def test_the_first_prompt_is_fixed_and_names_the_context_file() -> None:
    assert ".tranibor/code-session.md" in FIRST_PROMPT
    assert plan_launch(_input(model="evil; rm -rf /")).command[-1] == FIRST_PROMPT


def test_opencode_with_a_subscription_is_refused() -> None:
    with pytest.raises(CodeLaunchError, match="only claude-code"):
        plan_launch(_input(tool="opencode", credential="subscription"))


@pytest.mark.parametrize("missing", ["model", "model_door_url", "model_key"])
def test_a_gateway_session_needs_its_model_door_and_key(missing: str) -> None:
    with pytest.raises(CodeLaunchError):
        plan_launch(_input(**{missing: None}))


def test_a_relative_session_directory_is_refused() -> None:
    with pytest.raises(CodeLaunchError, match="absolute"):
        plan_launch(_input(session_dir="relative/dir"))
