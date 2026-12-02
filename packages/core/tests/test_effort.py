# SPDX-License-Identifier: Apache-2.0
"""A reasoning effort becomes each provider's parameter, and a model that cannot reason says so (ADR 0255)."""

from __future__ import annotations

import pytest
from tranibor_core.domain import GatewayModel
from tranibor_core.effort import (
    BUDGET_FACTORS,
    NOTE_NO_REASONING,
    apply_to_body,
    family,
    inherit,
    resolve,
)
from tranibor_core.models import ModelResolver


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("openai/gpt-5.1", "openai"),
        ("anthropic/claude-sonnet-5", "anthropic"),
        ("claude-3-5-sonnet-20241022", "anthropic"),
        ("gemini/gemini-2.5-pro", "gemini"),
        ("openrouter/deepseek/deepseek-r1", "openrouter"),
        ("mistral/large", "other"),
    ],
)
def test_the_family_is_read_from_the_models_name(model: str, expected: str) -> None:
    assert family(model) == expected


def test_auto_and_an_unknown_value_send_nothing() -> None:
    for effort in ("auto", None, "huge"):
        body: dict = {"model": "m"}
        assert apply_to_body(body, effort, "openai/gpt-5.1", "chat") is None
        assert body == {"model": "m"}


@pytest.mark.parametrize(
    ("model", "effort", "sent", "key", "value"),
    [
        ("openai/gpt-5.1", "low", "reasoning_effort=low", "reasoning_effort", "low"),
        ("openai/gpt-5.1", "max", "reasoning_effort=high", "reasoning_effort", "high"),
        ("openai/gpt-5.2", "max", "reasoning_effort=xhigh", "reasoning_effort", "xhigh"),
        ("anthropic/claude-sonnet-5", "max", "reasoning_effort=high", "reasoning_effort", "high"),
        ("gemini/gemini-2.5-pro", "medium", "reasoning_effort=medium", "reasoning_effort", "medium"),
        ("openrouter/x/y", "max", "reasoning.effort=high", "reasoning", {"effort": "high"}),
    ],
)
def test_chat_completions_carry_the_levels_the_provider_accepts(
    model: str, effort: str, sent: str, key: str, value: object
) -> None:
    body: dict = {"model": "m", "messages": []}
    assert apply_to_body(body, effort, model, "chat") == sent
    assert body[key] == value


def test_the_responses_api_keeps_the_callers_other_reasoning_options() -> None:
    body: dict = {"reasoning": {"summary": "auto", "effort": "low"}}
    assert apply_to_body(body, "high", "openai/gpt-5.1", "responses") == "reasoning.effort=high"
    assert body["reasoning"] == {"summary": "auto", "effort": "high"}


@pytest.mark.parametrize(
    "model", ["anthropic/claude-sonnet-4-6", "claude-opus-4-7", "anthropic/claude-sonnet-5"]
)
def test_a_current_claude_takes_a_level_with_adaptive_thinking(model: str) -> None:
    body: dict = {"max_tokens": 4000, "temperature": 0.2}
    assert apply_to_body(body, "max", model, "messages") == "output_config.effort=max"
    assert body["output_config"] == {"effort": "max"}
    assert body["thinking"] == {"type": "adaptive"}
    assert body["temperature"] == 0.2


@pytest.mark.parametrize(
    "model", ["anthropic/claude-sonnet-4-5", "claude-haiku-4-5-20251001", "claude-3-5-sonnet-20241022"]
)
def test_an_older_claude_takes_a_budget_below_max_tokens(model: str) -> None:
    body: dict = {"max_tokens": 20_000, "temperature": 0.2, "top_p": 0.9}
    assert apply_to_body(body, "high", model, "messages") == "thinking.budget_tokens=16384"
    assert body["thinking"] == {"type": "enabled", "budget_tokens": 16_384}
    assert "temperature" not in body and "top_p" not in body, "Anthropic refuses sampling while it thinks"
    assert "output_config" not in body

    small: dict = {"max_tokens": 5_000}
    assert apply_to_body(small, "max", model, "messages") == "thinking.budget_tokens=4999"

    tiny: dict = {"max_tokens": 1_024}
    assert apply_to_body(tiny, "low", model, "messages") is None, (
        "no room for a budget: the call is left alone"
    )
    assert "thinking" not in tiny


@pytest.mark.parametrize(
    ("model", "effort", "field", "value"),
    [
        ("gemini/gemini-2.5-flash", "low", "thinkingBudget", 1_024),
        ("gemini/gemini-2.5-flash", "high", "thinkingBudget", 24_576),
        ("gemini/gemini-2.5-flash", "max", "thinkingBudget", 24_576),
        ("gemini/gemini-2.5-pro", "max", "thinkingBudget", 32_768),
        ("gemini/gemini-3-pro", "medium", "thinkingLevel", "high"),
        ("gemini/gemini-3-flash", "medium", "thinkingLevel", "medium"),
    ],
)
def test_gemini_takes_a_budget_or_on_the_newest_generation_a_level(
    model: str, effort: str, field: str, value: object
) -> None:
    body: dict = {"generationConfig": {"temperature": 0}}
    assert apply_to_body(body, effort, model, "gemini") == f"thinkingConfig.{field}={value}"
    assert body["generationConfig"]["thinkingConfig"] == {field: value}
    assert body["generationConfig"]["temperature"] == 0


def test_the_steps_effort_wins_over_the_versions() -> None:
    assert inherit("low", "high") == "low"
    assert inherit(None, "high") == "high"
    assert inherit(None, None) is None


def test_a_model_that_cannot_reason_runs_at_auto_and_says_why() -> None:
    assert resolve("high", supports_reasoning=False).applied == "auto"
    assert resolve("high", supports_reasoning=False).note == NOTE_NO_REASONING
    assert resolve("high", supports_reasoning=False).requested == "high"
    assert resolve("high", supports_reasoning=True).applied == "high"
    assert resolve("high", supports_reasoning=None).applied == "high", "an unknown is not held against it"
    assert resolve(None, supports_reasoning=False).note is None


def test_the_budget_factors_rise_with_the_effort() -> None:
    factors = [BUDGET_FACTORS[level] for level in ("low", "medium", "high", "max")]
    assert factors == sorted(factors) and factors[0] == 1.0


def _resolver(reasons: bool | None) -> ModelResolver:
    model = GatewayModel(
        model_name="platform/strong", litellm_model="anthropic/claude-sonnet-5", supports_reasoning=reasons
    )
    return ModelResolver(gateway_url="http://litellm:4000", gateway_models=[model])


def test_the_resolver_writes_the_applied_effort_into_the_models_params() -> None:
    ref = _resolver(True).resolve("profile:strong", effort="high").to_ref()
    assert ref.params["effort"] == "high" and ref.params["temperature"] == 0
    assert "effort_requested" not in ref.params


def test_the_resolver_records_why_a_model_without_reasoning_runs_at_auto() -> None:
    ref = _resolver(False).resolve("profile:strong", effort="high").to_ref()
    assert ref.params["effort"] == "auto"
    assert ref.params["effort_requested"] == "high"
    assert ref.params["effort_note"] == NOTE_NO_REASONING


def test_a_run_that_asked_for_nothing_keeps_its_stage_input_as_it_was() -> None:
    assert "effort" not in _resolver(False).resolve("profile:strong").to_ref().params
    assert "effort" not in _resolver(False).resolve("profile:strong", effort="auto").to_ref().params
