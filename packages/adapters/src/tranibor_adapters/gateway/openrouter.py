# SPDX-License-Identifier: Apache-2.0
"""The OpenRouter GatewayAdapter (ADR 0258, decision 6): a key per run with a credit limit.

The credential the administrator enters is OpenRouter's **management** key. It cannot call the
completion endpoints; it creates, reads and deletes the keys that can. Written against OpenRouter's
documentation of 2026-12-02 (`/api/v1/models`, `/api/v1/keys`), with no live key: the tests replay
recorded response shapes, and `tests/live/test_openrouter_live.py` is the check to run with one.

Where the real API differs from what ADR 0258 assumed:

- **No token counts.** A key's read-back (`GET /keys/{hash}`) gives its USD usage, not tokens or
  requests: `spend` carries `cost_usd` only, the tokens stay 0 ("not measured").
- **No model allowlist on a key.** `models` is accepted by `mint_key` and ignored; the run is held by the
  credit `limit` alone, and the platform's own model resolution decides what a run may ask for.
- **No metadata on a key.** The run is named in the key's `name`, which is the only attribution.
- **The key's expiry** is `expires_at` (ISO 8601, with seconds), not a duration.
- **The secret comes back once**, in the `key` field of the create response; the identifier used
  afterwards is the key's `hash`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from tranibor_core.domain import GatewayModel, Spend, VirtualKey

from ..errors import UpstreamError

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_HOST = "openrouter.ai"
#: What this adapter does. No `teams`: OpenRouter has none; no `realtime`, `llm_guard`, `systemone`.
OPENROUTER_CAPABILITIES: frozenset[str] = frozenset(
    {"list_models", "virtual_keys", "hard_budget", "spend_readback", "pricing"}
)
#: What a management key that cannot mint keys still does (the `openai-compatible` behaviour).
_DISCOVERY_ONLY: frozenset[str] = frozenset({"list_models", "pricing"})


class OpenRouterGateway:
    """Client of OpenRouter (model catalogue with prices, a key per run, its spend)."""

    capabilities: frozenset[str] = OPENROUTER_CAPABILITIES

    def __init__(
        self,
        management_key: str,
        *,
        base_url: str = OPENROUTER_BASE_URL,
        timeout: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.management_key = management_key
        self.base_url = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self._client.request(
            method,
            f"{self.base_url}{path}",
            headers={"Authorization": f"Bearer {self.management_key}"},
            **kwargs,
        )
        if response.status_code >= 400:
            text = response.text.replace(self.management_key, "[redacted]")
            raise UpstreamError(
                "openrouter",
                f"{method} {path} → {response.status_code} : {text[:300]}",
                status_code=response.status_code,
            )
        return response.json() if response.content else {}

    async def mint_key(
        self,
        metadata: dict[str, Any],
        budget_usd: float,
        ttl_s: int,
        models: list[str],
        team_id: str | None = None,
    ) -> VirtualKey:
        expires = (datetime.now(UTC) + timedelta(seconds=ttl_s)).replace(microsecond=0)
        run = str(metadata.get("run_id") or "")
        payload: dict[str, Any] = {
            "name": f"run-{run}"[:256] if run else "run",
            "limit": budget_usd,
            # ISO 8601 UTC with seconds: a minute-precision timestamp is refused.
            "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        data = await self._request("POST", "/keys", json=payload)
        secret = data.get("key")
        meta = data.get("data") or {}
        key_hash = meta.get("hash")
        if not secret or not key_hash:
            raise UpstreamError("openrouter", "POST /keys answered without a key or its hash")
        return VirtualKey(
            key=str(secret),
            key_id=str(key_hash),
            budget_usd=budget_usd,
            expires_at=expires,
            models=list(models),
            metadata=dict(metadata),
        )

    async def ensure_team(self, team_id: str, budget_usd: float, duration: str = "1d") -> str:
        return team_id  # OpenRouter has no teams: the capability is not declared

    async def spend(self, key_id: str) -> Spend:
        """The key's USD usage. OpenRouter does not give tokens per key: they stay 0."""
        data = await self._request("GET", f"/keys/{key_id}")
        details = data.get("data", data)
        return Spend(cost_usd=round(float(details.get("usage") or 0.0), 6))

    async def revoke(self, key_id: str) -> None:
        try:
            await self._request("DELETE", f"/keys/{key_id}")
        except UpstreamError as exc:
            if exc.status_code != 404:  # already gone: the wanted result
                raise

    async def list_models(self) -> list[GatewayModel]:
        # The catalogue is public; the key is sent anyway, it does no harm.
        data = await self._request("GET", "/models")
        models: list[GatewayModel] = []
        for item in (data or {}).get("data", []):
            name = str(item.get("id") or "")
            if not name:
                continue
            pricing = item.get("pricing") or {}
            params = item.get("supported_parameters")
            arch = item.get("architecture") or {}
            vendor = name.split("/", 1)[0]
            models.append(
                GatewayModel(
                    model_name=name,
                    litellm_model=f"openrouter/{name}",
                    provider="openrouter",
                    owned_by=vendor,
                    input_cost_per_1k=_per_1k(pricing.get("prompt")),
                    output_cost_per_1k=_per_1k(pricing.get("completion")),
                    cached_input_cost_per_1k=_per_1k(pricing.get("input_cache_read")),
                    max_input_tokens=_int(item.get("context_length")),
                    supports_tool_calling="tools" in params if isinstance(params, list) else True,
                    supports_vision="image" in (arch.get("input_modalities") or []),
                    supports_reasoning="reasoning" in params if isinstance(params, list) else None,
                )
            )
        return models

    async def test(self) -> dict[str, Any]:
        """Lists the catalogue, then asks whether the key can mint: a plain key (403) falls back to
        discovery only, and `capabilities` says so."""
        models = await self.list_models()
        can_mint = True
        try:
            await self._request("GET", "/keys")
        except UpstreamError as exc:
            if exc.status_code not in {401, 403}:
                raise
            can_mint = False
        self.capabilities = OPENROUTER_CAPABILITIES if can_mint else _DISCOVERY_ONLY
        return {"ok": bool(models), "models": len(models), "can_mint": can_mint}


def _per_1k(per_token: Any) -> float | None:
    """OpenRouter prices a token as a string of USD; `-1` is a dynamic router, not a price."""
    try:
        value = float(per_token)
    except (TypeError, ValueError):
        return None
    return None if value < 0 else round(value * 1000, 8)


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
