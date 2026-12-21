# SPDX-License-Identifier: Apache-2.0
"""The OpenRouter adapter against recorded response shapes (S91-22). No live key was available: the
shapes are those of OpenRouter's documentation of 2026-12-02, and `tests/live/test_openrouter_live.py`
is the check against the real service."""

from __future__ import annotations

import pytest
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.gateway.openrouter import OpenRouterGateway

from ._transport import Wire

MGMT = "sk-or-v1-management-secret"

MODELS = {
    "data": [
        {
            "id": "anthropic/claude-sonnet-4.5",
            "name": "Claude Sonnet 4.5",
            "context_length": 200000,
            "pricing": {"prompt": "0.000003", "completion": "0.000015", "input_cache_read": "0.0000003"},
            "architecture": {"input_modalities": ["text", "image"]},
            "supported_parameters": ["tools", "reasoning", "temperature"],
        },
        {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
        {"id": "meta/free-one", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": []},
    ]
}
CREATED = {
    "key": "sk-or-v1-run-secret",
    "data": {"hash": "h-123", "name": "run-r1", "limit": 2.5, "usage": 0, "disabled": False},
}


def gateway(wire: Wire) -> OpenRouterGateway:
    return OpenRouterGateway(MGMT, client=wire.client())


async def test_the_catalogue_carries_prices_per_1k_tokens() -> None:
    wire = Wire({("GET", "/api/v1/models"): (200, MODELS)})
    models = {m.model_name: m for m in await gateway(wire).list_models()}
    sonnet = models["openrouter/anthropic/claude-sonnet-4.5"]
    assert sonnet.input_cost_per_1k == 0.003 and sonnet.output_cost_per_1k == 0.015
    assert sonnet.cached_input_cost_per_1k == 0.0003
    assert sonnet.max_input_tokens == 200000 and sonnet.supports_vision and sonnet.supports_reasoning
    assert sonnet.provider == "openrouter" and sonnet.owned_by == "anthropic"
    assert sonnet.litellm_model == "openrouter/anthropic/claude-sonnet-4.5"
    # -1 is a dynamic router, not a model: it is left out. 0 is a free model.
    assert "openrouter/openrouter/auto" not in models
    assert models["openrouter/meta/free-one"].input_cost_per_1k == 0.0
    assert models["openrouter/meta/free-one"].supports_tool_calling is False
    assert wire.requests[0].headers["Authorization"] == f"Bearer {MGMT}"


async def test_a_key_per_run_with_a_credit_limit_and_an_expiry() -> None:
    wire = Wire({("POST", "/api/v1/keys"): (201, CREATED)})
    key = await gateway(wire).mint_key({"run_id": "r1"}, budget_usd=2.5, ttl_s=3600, models=["m"])
    sent = wire.body()
    assert sent["limit"] == 2.5 and sent["name"] == "run-r1"
    assert len(sent["expires_at"]) == len("2026-12-02T10:00:00Z") and sent["expires_at"].endswith("Z")
    assert key.key == "sk-or-v1-run-secret" and key.key_id == "h-123" and key.budget_usd == 2.5
    assert MGMT not in key.model_dump_json()


async def test_a_mint_without_a_key_is_an_error() -> None:
    wire = Wire({("POST", "/api/v1/keys"): (201, {"data": {}})})
    with pytest.raises(UpstreamError):
        await gateway(wire).mint_key({}, 1.0, 60, [])


async def test_the_spend_is_the_keys_usage_and_has_no_tokens() -> None:
    wire = Wire({("GET", "/api/v1/keys/h-123"): (200, {"data": {"hash": "h-123", "usage": 0.4213567}})})
    spend = await gateway(wire).spend("h-123")
    assert spend.cost_usd == 0.421357 and spend.tokens_in == 0 and spend.requests == 0


async def test_revoking_a_key_that_is_gone_is_fine() -> None:
    wire = Wire({("DELETE", "/api/v1/keys/h-123"): [(200, {"deleted": True})]})
    await gateway(wire).revoke("h-123")
    await gateway(Wire()).revoke("h-gone")  # 404
    with pytest.raises(UpstreamError):
        await gateway(Wire({("DELETE", "/api/v1/keys/h"): (500, "boom")})).revoke("h")


async def test_a_refusal_never_carries_the_key() -> None:
    wire = Wire({("GET", "/api/v1/models/user"): (500, f"bad token {MGMT}")})
    with pytest.raises(UpstreamError) as raised:
        await gateway(wire).list_models()
    assert MGMT not in str(raised.value) and raised.value.status_code == 500


async def test_the_test_says_whether_the_key_can_mint() -> None:
    ok = gateway(
        Wire({("GET", "/api/v1/models"): (200, MODELS), ("GET", "/api/v1/keys"): (200, {"data": []})})
    )
    assert await ok.test() == {"ok": True, "models": 2, "can_mint": True}
    assert "virtual_keys" in ok.capabilities and "teams" not in ok.capabilities
    plain = gateway(Wire({("GET", "/api/v1/models"): (200, MODELS), ("GET", "/api/v1/keys"): (403, "no")}))
    assert (await plain.test())["can_mint"] is False
    assert plain.capabilities == frozenset({"list_models", "pricing"})
