"""The ceiling's guardrail keys (ADR 0257 §6): no loosening of the injection block or secret masking."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from tranibor_core import parse_policy
from tranibor_core.policy import load_preset, preset_yaml
from tranibor_core.policy_ceiling import PolicyCeiling, clamp, widenings


def _policy(**sandbox: object):
    policy = load_preset("solo")
    for name, value in sandbox.items():
        setattr(policy.sandbox, name, value)
    policy.sandbox.model_fields_set.update(sandbox)
    return policy


def test_a_ceiling_without_the_keys_says_nothing() -> None:
    assert not [m for m in widenings(_policy(prompt_injection="ignore"), PolicyCeiling()) if "sandbox" in m]


def test_the_injection_floor_forbids_ignore_then_warn() -> None:
    warn = PolicyCeiling.model_validate({"guardrails": {"prompt_injection": "warn"}})
    block = PolicyCeiling.model_validate({"guardrails": {"prompt_injection": "block"}})
    assert any("sandbox.prompt_injection" in m for m in widenings(_policy(prompt_injection="ignore"), warn))
    assert not any("sandbox.prompt_injection" in m for m in widenings(_policy(prompt_injection="warn"), warn))
    assert any("sandbox.prompt_injection" in m for m in widenings(_policy(prompt_injection="warn"), block))
    assert not any(
        "sandbox.prompt_injection" in m for m in widenings(_policy(prompt_injection="block"), block)
    )


def test_clamp_brings_the_injection_mode_up() -> None:
    block = PolicyCeiling.model_validate({"guardrails": {"prompt_injection": "block"}})
    clamped, said = clamp(_policy(prompt_injection="ignore"), block)
    assert clamped.sandbox.prompt_injection == "block"
    assert any("sandbox.prompt_injection" in line for line in said)


def test_required_masking_refuses_a_written_off() -> None:
    ceiling = PolicyCeiling.model_validate({"guardrails": {"secret_masking": "required"}})
    assert any(
        "sandbox.llm_security_analyzer" in m for m in widenings(_policy(llm_security_analyzer=False), ceiling)
    )
    assert not any(
        "sandbox.llm_security_analyzer" in m for m in widenings(_policy(llm_security_analyzer=True), ceiling)
    )
    clamped, _ = clamp(_policy(llm_security_analyzer=False), ceiling)
    assert clamped.sandbox.llm_security_analyzer is True


def test_the_keys_take_their_values_only() -> None:
    with pytest.raises(ValidationError):
        PolicyCeiling.model_validate({"guardrails": {"prompt_injection": "ignore"}})
    with pytest.raises(ValidationError):
        PolicyCeiling.model_validate({"guardrails": {"secret_masking": "off"}})


def test_the_ceiling_carries_rules_and_floors() -> None:
    ceiling = PolicyCeiling.model_validate(
        {
            "permissions": {"deny": ["egress(*.example.org)"]},
            "content": {"pii": {"mode": "mask", "types": ["iban"]}},
        }
    )
    assert ceiling.permissions is not None and ceiling.content is not None


@pytest.mark.parametrize("preset", ["solo", "team", "regulated"])
def test_no_preset_turns_secret_masking_off(preset: str) -> None:
    """S89-18b turns masking off for the personal posture's seeded policy only (`personal_seed`); the hosted
    solo preset, and every other preset, keep main's default (S91-07): a gateway masks."""
    # Parsed afresh: `load_preset` is cached and `_policy` above mutates what it returns.
    assert parse_policy(preset_yaml(preset)).sandbox.llm_security_analyzer is True
