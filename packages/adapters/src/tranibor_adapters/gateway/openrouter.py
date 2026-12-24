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
from tranibor_core.domain import GatewayModel, ModelDataHandling, Spend, VirtualKey
from tranibor_core.llm_guardrail import ROUTING_SUFFIXES
from tranibor_core.provider_routes import route_prefixes

from ..errors import UpstreamError

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_HOST = "openrouter.ai"
#: The prefix the deployment's gateway routes this provider under (ADR 0350): read from the one table.
ROUTE_PREFIX = route_prefixes("openrouter")[0]
#: The second route (S106-21): the same models, reached only through endpoints that keep nothing.
ZDR_ROUTE_PREFIX = route_prefixes("openrouter")[1]
#: The provider's public page on zero data retention: where the twin's terms are written down.
ZDR_TERMS_REF = "https://openrouter.ai/docs/guides/features/zdr"
#: What this adapter does. No `teams`: OpenRouter has none; no `realtime`, `llm_guard`, `systemone`.
OPENROUTER_CAPABILITIES: frozenset[str] = frozenset(
    {"list_models", "virtual_keys", "hard_budget", "spend_readback", "pricing"}
)
#: What a management key that cannot mint keys still does (the `openai-compatible` behaviour).
_DISCOVERY_ONLY: frozenset[str] = frozenset({"list_models", "pricing"})
#: Keys of a `pricing` object that are not prices: a rebate, and the conditions of an override.
_NOT_PRICES: frozenset[str] = frozenset({"discount", "min_prompt_tokens", "utc_days", "utc_end", "utc_start"})
#: The first segment of the provider's own ids: its routers (`openrouter/auto`, `openrouter/free`).
_ROUTERS_VENDOR = "openrouter"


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
        """The models this account may call (`/models/user`: its privacy settings applied), else the
        public list. Each is named `openrouter/<id>`, the name the deployment's gateway routes (ADR 0350).
        Routers (a price of `-1`, or an id under `openrouter/`), `~` aliases and ids with a routing suffix
        (`:online`) are not models and are left out. A model is free only when every price stated for it is
        zero; one with zero token prices and another charge has no token price (unknown, not free).

        Each model that has an endpoint keeping nothing (`/endpoints/zdr`, the provider's public list) is
        listed a second time as `openrouter-zdr/<id>`: same facts, zero-retention `data_handling` (S106-21).
        A list that cannot be read gives no twin and never fails the listing."""
        try:
            data = await self._request("GET", "/models/user")
        except UpstreamError as exc:
            if exc.status_code not in {401, 403, 404}:
                raise
            data = await self._request("GET", "/models")
        models: list[GatewayModel] = []
        for item in (data or {}).get("data", []):
            ident = str(item.get("id") or "")
            pricing = item.get("pricing") or {}
            if not ident or ident.startswith("~") or _is_router(ident, pricing) or _routes_elsewhere(ident):
                continue
            params = item.get("supported_parameters")
            arch = item.get("architecture") or {}
            top = item.get("top_provider") or {}
            vendor = ident.split("/", 1)[0]
            free = _is_free(pricing)
            # Zero per token and billed some other way (per request): the token price is unknown.
            unknown = not free and _zero_per_token(pricing)
            name = f"{ROUTE_PREFIX}/{ident}"
            models.append(
                GatewayModel(
                    model_name=name,
                    litellm_model=name,
                    provider="openrouter",
                    owned_by=vendor,
                    vendor=vendor,
                    description=str(item.get("description") or ""),
                    input_modalities=_strings(arch.get("input_modalities")),
                    output_modalities=_strings(arch.get("output_modalities")),
                    max_output_tokens=_int(top.get("max_completion_tokens")),
                    expires_at=_when(item.get("expiration_date")),
                    free=free,
                    input_cost_per_1k=None if unknown else _per_1k(pricing.get("prompt")),
                    output_cost_per_1k=None if unknown else _per_1k(pricing.get("completion")),
                    cached_input_cost_per_1k=None if unknown else _per_1k(pricing.get("input_cache_read")),
                    max_input_tokens=_int(item.get("context_length")),
                    supports_tool_calling="tools" in params if isinstance(params, list) else True,
                    supports_vision="image" in (arch.get("input_modalities") or []),
                    supports_reasoning="reasoning" in params if isinstance(params, list) else None,
                    # An aggregator's plain route guarantees nothing about retention or training (ADR 0350).
                    data_handling=ModelDataHandling(hosting="aggregator"),
                )
            )
        return models + await self._zero_retention_twins(models)

    async def _zero_retention_endpoints(self) -> dict[str, list[dict[str, Any]]]:
        """The endpoints that keep nothing, by model id (`GET /endpoints/zdr`: public, one row per endpoint).
        An endpoint the provider marks `safety_retention` is left out: it keeps what it deems unsafe. Empty
        when the list cannot be read or has not the documented shape."""
        try:
            data = await self._request("GET", "/endpoints/zdr")
        except (UpstreamError, httpx.HTTPError, ValueError):
            return {}
        rows = data.get("data") if isinstance(data, dict) else None
        found: dict[str, list[dict[str, Any]]] = {}
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not isinstance(row.get("model_id"), str):
                continue
            found.setdefault(row["model_id"], []).append(row)
        return found

    async def _zero_retention_twins(self, models: list[GatewayModel]) -> list[GatewayModel]:
        endpoints = await self._zero_retention_endpoints()
        twins: list[GatewayModel] = []
        for model in models:
            ident = model.model_name.removeprefix(f"{ROUTE_PREFIX}/")
            rows = endpoints.get(ident, [])
            if not any(row.get("safety_retention") is not True for row in rows):
                continue  # no endpoint that keeps nothing: no twin, a free model's included
            name = f"{ZDR_ROUTE_PREFIX}/{ident}"
            prices: list[dict[str, Any]] = [
                row["pricing"] if isinstance(row.get("pricing"), dict) else {} for row in rows
            ]
            inputs = _highest(model.input_cost_per_1k, [_per_1k(p.get("prompt")) for p in prices])
            outputs = _highest(model.output_cost_per_1k, [_per_1k(p.get("completion")) for p in prices])
            cached = _highest(
                model.cached_input_cost_per_1k, [_per_1k(p.get("input_cache_read")) for p in prices]
            )
            free = model.free and all(_is_free(p) for p in prices)
            if not free and not inputs and not outputs:  # as for a plain entry: unknown, not zero
                inputs = outputs = cached = None
            twins.append(
                model.model_copy(
                    update={
                        "model_name": name,
                        "litellm_model": name,
                        "input_cost_per_1k": inputs,
                        "output_cost_per_1k": outputs,
                        "cached_input_cost_per_1k": cached,
                        "free": free,
                        "data_handling": ModelDataHandling(
                            retention_days=0,
                            training_use=False,
                            hosting="aggregator",
                            assurance="declared",
                            terms_ref=ZDR_TERMS_REF,
                        ),
                    }
                )
            )
        return twins

    async def account(self) -> dict[str, Any]:
        """The key's own standing (`GET /key`): free tier, the free models' daily quota and whether
        the account lets providers train on what it sends. `None` for what the answer does not say."""
        data = (await self._request("GET", "/key") or {}).get("data") or {}
        policy = data.get("data_policy") or {}
        quota = data.get("free_model_daily_requests") or {}
        return {
            "free_tier": _bool(data.get("is_free_tier")),
            "free_requests_per_day": _int(quota.get("limit")),
            "training_allowed_free": _not(policy.get("free_model_training_disabled")),
            "training_allowed_paid": _not(policy.get("paid_model_training_disabled")),
        }

    async def test(self) -> dict[str, Any]:
        """Lists the catalogue, then asks whether the key can mint: a plain key (403) falls back to
        discovery only, and `capabilities` says so."""
        # A zero-retention twin is the same model reached another way: it is not counted twice.
        models = [m for m in await self.list_models() if not m.model_name.startswith(f"{ZDR_ROUTE_PREFIX}/")]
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


def _routes_elsewhere(ident: str) -> bool:
    """An id with a routing suffix (`:online` adds web search, `:nitro` and `:floor` sort providers) is a way
    of calling a model, not a model: such an entry would send prompts to a search provider (S106-21)."""
    return ":" in ident and ident.rpartition(":")[2] in ROUTING_SUFFIXES


def _highest(headline: float | None, from_endpoints: list[float | None]) -> float | None:
    """The dearest of a model's headline price and its zero-retention endpoints' (never under-priced)."""
    known = [price for price in (headline, *from_endpoints) if price is not None]
    return max(known) if known else None


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _price(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _is_router(ident: str, pricing: dict[str, Any]) -> bool:
    """A router picks a model per call: the provider's own ids, and any whose price is `-1`."""
    return ident.partition("/")[0] == _ROUTERS_VENDOR or any(
        (p := _price(pricing.get(key))) is not None and p < 0 for key in ("prompt", "completion")
    )


def _zero_per_token(pricing: dict[str, Any]) -> bool:
    return _price(pricing.get("prompt")) == 0.0 and _price(pricing.get("completion")) == 0.0


def _charges(pricing: dict[str, Any]) -> list[Any]:
    """Every price a `pricing` object states, its conditional `overrides` included."""
    overrides = pricing.get("overrides")
    tiers = [t for t in overrides if isinstance(t, dict)] if isinstance(overrides, list) else []
    return [v for part in (pricing, *tiers) for k, v in part.items() if k not in {*_NOT_PRICES, "overrides"}]


def _is_free(pricing: dict[str, Any]) -> bool:
    """Both token prices stated as zero, and no other price above it: an unreadable one is not zero."""
    return _zero_per_token(pricing) and all(_price(v) == 0.0 for v in _charges(pricing))


def _strings(value: Any) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def _when(value: Any) -> datetime | None:
    """`expiration_date` is a date (`2027-01-10`) or null; a date is read as midnight UTC."""
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _not(value: Any) -> bool | None:
    return None if not isinstance(value, bool) else not value
