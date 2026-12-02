"""The OpenRouter adapter against the real service (S91-22).

`packages/adapters/tests/test_openrouter.py` replays recorded response shapes; this proves OpenRouter
accepts them. It needs a MANAGEMENT key (it creates and deletes a key with a 0.01 USD limit, spending
nothing):

    TRANIBOR_LIVE_OPENROUTER_MANAGEMENT_KEY=sk-or-v1-... \\
    uv run pytest tests/live/test_openrouter_live.py -m live
"""

from __future__ import annotations

import pytest
from tranibor_adapters.gateway.openrouter import OpenRouterGateway

from .conftest import require

pytestmark = pytest.mark.live


async def test_a_key_per_run_is_minted_read_and_deleted() -> None:
    env = require("TRANIBOR_LIVE_OPENROUTER_MANAGEMENT_KEY")
    gateway = OpenRouterGateway(env["TRANIBOR_LIVE_OPENROUTER_MANAGEMENT_KEY"])
    try:
        assert (await gateway.test())["can_mint"] is True
        assert any(m.input_cost_per_1k is not None for m in await gateway.list_models())
        key = await gateway.mint_key({"run_id": "s91-22-live"}, budget_usd=0.01, ttl_s=300, models=[])
        try:
            assert key.key and key.key_id
            assert (await gateway.spend(key.key_id)).cost_usd == 0.0
        finally:
            await gateway.revoke(key.key_id)
    finally:
        await gateway.aclose()
