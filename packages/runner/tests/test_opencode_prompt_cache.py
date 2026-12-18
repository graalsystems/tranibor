"""Under opencode, a Claude model behind a neutral alias gets Anthropic's prompt cache.

opencode 1.18.31 places its `cache_control` marks only when the model's key or id contains `anthropic` or
`claude`. The gateway's alias `platform/standard` contains neither: a ticket of 11 runs read 4.7 million
input tokens on Claude Sonnet, none of them cached, for 10 $ (2026-12-16). Measured on the pinned binary
against a recording endpoint: 0 mark with the alias as the key, 3 with the key below, and the request's
`model` still the alias. The marks themselves are opencode's: these tests hold the configuration that
makes it place them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tranibor_runner.backends import get_backend
from tranibor_runner.backends.others import opencode_model_key

from .test_units import _minimal_stage_input


def _config(tmp_path: Path, alias: str, provider_model: str | None, **params: Any) -> dict[str, Any]:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model.litellm_model = alias
    stage_input.model.provider_model = provider_model
    stage_input.model.params = params
    written: dict[str, Any] = json.loads(
        get_backend("opencode").launch_plan(stage_input, tmp_path).files["opencode.json"]
    )
    return written


def _entry(config: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The one model the one provider declares: its key and its entry."""
    (provider,) = config["provider"].values()
    ((key, entry),) = provider["models"].items()
    return key, entry


def test_an_alias_of_a_claude_model_is_declared_under_a_key_that_says_the_family(tmp_path: Path) -> None:
    config = _config(tmp_path, "platform/standard", "anthropic/claude-sonnet-5-5")
    key, entry = _entry(config)

    assert "anthropic" in key, "else opencode marks nothing and every turn is billed in full"
    assert entry["id"] == "platform/standard", "the gateway is asked for its own alias, the only one it knows"
    (provider,) = config["provider"]
    assert config["model"] == f"{provider}/{key}", "the session runs the model that was declared"


def test_the_effort_stays_on_the_model_declared_under_that_key(tmp_path: Path) -> None:
    _, entry = _entry(_config(tmp_path, "platform/standard", "anthropic/claude-sonnet-5-5", effort="high"))
    assert entry["options"] == {"reasoningEffort": "high"}


@pytest.mark.parametrize(
    ("alias", "provider_model"),
    [
        ("platform/standard", "openai/gpt-5.5"),  # another provider: no mark it may refuse
        ("platform/standard", None),  # the gateway did not say: nothing is guessed
        ("platform/claude-sonnet", "anthropic/claude-sonnet-5-5"),  # the alias says it already
    ],
)
def test_any_other_model_keeps_its_own_name(tmp_path: Path, alias: str, provider_model: str | None) -> None:
    config = _config(tmp_path, alias, provider_model)
    key, entry = _entry(config)
    assert key == alias
    assert "id" not in entry


def test_the_key_never_hides_the_alias(tmp_path: Path) -> None:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model.litellm_model = "platform/strong"
    stage_input.model.provider_model = "bedrock/anthropic.claude-opus-5-5"
    assert opencode_model_key(stage_input.model).endswith("platform/strong")
