# SPDX-License-Identifier: Apache-2.0
"""What the gateway counts for a provider-route model, against the real provider (#3593, ADR 0350).

The gateway prices such a call by the provider's `usage.cost`, else by its own price map, else 0; a stand-in
upstream cannot say whether the real provider sends the cost, nor in which unit. One paid and one free model
are called through the deployment's gateway, whose `openrouter/*` route holds the provider's key, and the run
key's spend is held against the provider's public price list:

    TRANIBOR_LIVE_LITELLM_URL=… TRANIBOR_LIVE_LITELLM_KEY=… \\
    TRANIBOR_LIVE_PROVIDER_PAID_MODEL=openrouter/<vendor>/<model> \\
    TRANIBOR_LIVE_PROVIDER_FREE_MODEL=openrouter/<vendor>/<model>:free \\
    uv run pytest tests/live/test_provider_route_spend_live.py -m live

Choose a paid model the gateway's image has no price for, where one exists: that is the case in question.
It spends a fraction of a cent. The price is the headline one and an endpoint may bill another, so the paid
spend is held within half of it either way.
"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import httpx
import pytest
from tranibor_adapters.gateway.litellm import LiteLlmGateway
from tranibor_core.domain import Spend

from .conftest import require

pytestmark = pytest.mark.live

#: The provider's public model list: no key.
MODELS_URL = "https://openrouter.ai/api/v1/models"


async def _prices(client: httpx.AsyncClient, model: str) -> tuple[float, float]:
    """USD per input and per output token, as the provider lists them for `openrouter/<id>`."""
    listed = (await client.get(MODELS_URL)).raise_for_status().json()["data"]
    wanted = model.partition("/")[2]
    (entry,) = [m for m in listed if m["id"] == wanted]
    return float(entry["pricing"]["prompt"]), float(entry["pricing"]["completion"])


async def _call_and_read(model: str) -> tuple[Spend, float, float]:
    env = require("TRANIBOR_LIVE_LITELLM_URL", "TRANIBOR_LIVE_LITELLM_KEY")
    url = env["TRANIBOR_LIVE_LITELLM_URL"].rstrip("/")
    gateway = LiteLlmGateway(url, env["TRANIBOR_LIVE_LITELLM_KEY"])
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            price_in, price_out = await _prices(client, model)
            key = await gateway.mint_key(
                {"run_id": f"live-3593-{uuid4().hex[:8]}"}, budget_usd=0.05, ttl_s=600, models=[model]
            )
            try:
                answer = await client.post(
                    f"{url}/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key.key}"},
                    json={
                        "model": model,
                        "max_tokens": 200,
                        "messages": [{"role": "user", "content": "Count from 1 to 30."}],
                    },
                )
                assert answer.status_code == 200, answer.text[:300]
                # The gateway writes its spend in batches, up to about a minute after the call.
                spent = await gateway.spend(key.key)
                for _ in range(45):
                    if spent.tokens_in and (spent.cost_usd or price_in == price_out == 0):
                        break
                    await asyncio.sleep(2)
                    spent = await gateway.spend(key.key)
            finally:
                await gateway.revoke(key.key)
    finally:
        await gateway.aclose()
    return spent, price_in, price_out


async def test_a_paid_model_is_counted_at_about_its_price() -> None:
    model = require("TRANIBOR_LIVE_PROVIDER_PAID_MODEL")["TRANIBOR_LIVE_PROVIDER_PAID_MODEL"]
    spent, price_in, price_out = await _call_and_read(model)
    assert price_in > 0 or price_out > 0, f"{model} is listed as free: not the paid case"
    assert spent.tokens_in > 0 and spent.tokens_out > 0
    expected = spent.tokens_in * price_in + spent.tokens_out * price_out
    assert spent.cost_usd > 0, "a paid model counted 0: the run key's budget would never be consumed"
    assert spent.cost_usd == pytest.approx(expected, rel=0.5, abs=0.000001)


async def test_a_free_model_is_counted_at_nothing() -> None:
    model = require("TRANIBOR_LIVE_PROVIDER_FREE_MODEL")["TRANIBOR_LIVE_PROVIDER_FREE_MODEL"]
    spent, price_in, price_out = await _call_and_read(model)
    assert price_in == price_out == 0, f"{model} is not listed as free"
    assert spent.tokens_in > 0
    assert spent.cost_usd == 0.0
