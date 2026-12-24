"""The nightly's real-model proof waits for both calls before it counts them.

LiteLLM writes spend in batches (ADR 0289): a key's first call can show before the second. The proof
stopped waiting at the first cost read and then asked for two requests, which failed one night
(`assert 1 >= 2`). Run here with a gateway scripted that way: no LiteLLM, no model.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from tranibor_core.domain import Spend, VirtualKey

from tests.live import test_litellm_live as proof


class _BatchedSpend:
    def __init__(self) -> None:
        self.reads = 0

    async def mint_key(self, *args: Any, **kwargs: Any) -> VirtualKey:
        return VirtualKey(key="sk-test", key_id="key-1", budget_usd=0.5)  # gitleaks:allow

    async def spend(self, key: str) -> Spend:
        self.reads += 1
        return Spend(tokens_in=11, tokens_out=9, cost_usd=6e-06, requests=min(self.reads, 2))

    async def revoke(self, key: str) -> None:
        return None


async def test_the_proof_waits_for_the_second_call(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = httpx.AsyncClient

    def stubbed(**kwargs: Any) -> httpx.AsyncClient:
        return client(transport=httpx.MockTransport(answer), **kwargs)

    async def no_wait(seconds: float) -> None:
        return None

    monkeypatch.setattr(proof.httpx, "AsyncClient", stubbed)
    monkeypatch.setattr(asyncio, "sleep", no_wait)
    gateway = _BatchedSpend()
    await proof.test_the_cost_is_measured_at_the_gateway(gateway, "http://gateway.test")  # type: ignore[arg-type]
    assert gateway.reads == 2
