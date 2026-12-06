"""The core effects: `check` and its alias `verifier` (S39-11a)."""

from __future__ import annotations

from typing import Any

import pytest


@pytest.mark.parametrize("name", ["check", "verifier"])
async def test_check_effect_and_verifier_alias(name: str) -> None:
    from tranibor_api.effects import EffectContext, EffectRefused, declared_effects, effect, effect_policy

    assert name in declared_effects()
    assert effect_policy(name) == "allowed"
    run = effect(name)
    ctx: Any = EffectContext(None, None, None)  # type: ignore[arg-type]
    assert (await run(ctx, {"condition": "True", "reason": "the account"}))["reason"] == "the account"
    # `motif` is the old name of `reason`: it is still read, and still answered.
    old = await run(ctx, {"condition": "true", "motif": "the badge"})
    assert old["reason"] == "the badge" and old["motif"] == "the badge"
    with pytest.raises(EffectRefused, match="check failed: the laptop"):
        await run(ctx, {"condition": "False", "reason": "the laptop"})
    with pytest.raises(EffectRefused, match="check failed: the laptop"):
        await run(ctx, {"condition": "False", "motif": "the laptop"})


def test_an_mcp_refusal_carries_its_code_and_message() -> None:
    from tranibor_api.effects import _error_detail

    refusal = {
        "isError": True,
        "content": [
            {
                "type": "text",
                "text": '{"error": true, "status": 403, "code": "AGENT_INSTANCE_TYPE_NOT_ALLOWED",'
                ' "message": "The policy of this agent does not allow instance type X"}',
            }
        ],
    }
    assert _error_detail(refusal) == (
        ": AGENT_INSTANCE_TYPE_NOT_ALLOWED: The policy of this agent does not allow instance type X"
    )
    assert _error_detail({"isError": True, "content": [{"type": "text", "text": "plain  words\nhere"}]}) == (
        ": plain words here"
    )
    assert _error_detail({"isError": True}) == ""
    assert len(_error_detail({"content": [{"type": "text", "text": "x" * 1000}]})) <= 242
