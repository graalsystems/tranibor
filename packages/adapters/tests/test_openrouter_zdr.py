# SPDX-License-Identifier: Apache-2.0
"""The zero-retention twins of the OpenRouter adapter (S106-21, ADR 0350).

`fixtures/openrouter_zdr_endpoints.json` is a real answer of the provider's public, unauthenticated
`GET /api/v1/endpoints/zdr` (read on 2026-12-21 with no key; the documented endpoint, one row per
endpoint with `model_id`, `pricing` and `safety_retention`), cut to the rows of four models. The prices and
the other cases below are written by hand on top of that shape."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.gateway.openrouter import ZDR_TERMS_REF, OpenRouterGateway
from tranibor_core.domain import GatewayModel, ModelDataHandling

from ._transport import Wire

FIXTURES = Path(__file__).parent / "fixtures"
LIST = json.loads((FIXTURES / "openrouter_models.json").read_text())
ENDPOINTS = json.loads((FIXTURES / "openrouter_zdr_endpoints.json").read_text())
MODELS = ("GET", "/api/v1/models/user")
ZDR = ("GET", "/api/v1/endpoints/zdr")


def gateway(wire: Wire) -> OpenRouterGateway:
    return OpenRouterGateway("sk-or-v1-management-secret", client=wire.client())  # gitleaks:allow


async def listed(endpoints: Any = ENDPOINTS, models: Any = LIST) -> dict[str, GatewayModel]:
    wire = Wire({MODELS: (200, models), ZDR: (200, endpoints)})
    return {m.model_name: m for m in await gateway(wire).list_models()}


def row(model_id: str, prompt: str, completion: str, *, safety: bool = False, **more: str) -> dict[str, Any]:
    return {
        "model_id": model_id,
        "pricing": {"prompt": prompt, "completion": completion, **more},
        "safety_retention": safety,
    }


def one_model(ident: str, prompt: str, completion: str) -> dict[str, Any]:
    return {"data": [{"id": ident, "pricing": {"prompt": prompt, "completion": completion}}]}


async def test_a_twin_exists_only_for_a_model_with_an_endpoint_that_keeps_nothing() -> None:
    models = await listed()
    assert sorted(models) == [
        "openrouter-zdr/prime-intellect/intellect-4",
        "openrouter/google/gemini-3.7-flash",
        "openrouter/google/gemini-nano-banana-3",
        "openrouter/google/lyria-3-clip-preview",
        "openrouter/google/lyria-3-pro-preview",
        "openrouter/google/lyria-4",
        "openrouter/prime-intellect/intellect-4",
        "openrouter/prime-intellect/intellect-4:free",
    ]


async def test_a_free_model_without_such_an_endpoint_has_no_twin() -> None:
    assert "openrouter-zdr/prime-intellect/intellect-4:free" not in await listed()


async def test_an_endpoint_that_retains_for_safety_is_not_one_that_keeps_nothing() -> None:
    models = await listed()  # the three Google endpoints of the fixture all say `safety_retention: true`
    assert not [name for name in models if name.startswith("openrouter-zdr/google/")]


async def test_the_twin_has_the_facts_of_the_plain_entry_and_declares_zero_retention() -> None:
    models = await listed()
    plain = models["openrouter/prime-intellect/intellect-4"]
    twin = models["openrouter-zdr/prime-intellect/intellect-4"]
    assert twin.model_name == twin.litellm_model == "openrouter-zdr/prime-intellect/intellect-4"
    assert twin.provider == "openrouter"
    assert twin.data_handling == ModelDataHandling(
        retention_days=0,
        training_use=False,
        hosting="aggregator",
        assurance="declared",
        terms_ref=ZDR_TERMS_REF,
    )
    assert plain.data_handling == ModelDataHandling(hosting="aggregator")
    same = {"vendor", "description", "input_modalities", "output_modalities", "max_output_tokens"}
    same |= {
        "max_input_tokens",
        "supports_tool_calling",
        "supports_vision",
        "supports_reasoning",
        "expires_at",
    }
    same |= {"input_cost_per_1k", "output_cost_per_1k", "cached_input_cost_per_1k", "free"}
    assert twin.model_dump(include=same) == plain.model_dump(include=same)  # the fixture's price is the same


async def test_the_terms_point_at_the_providers_public_page() -> None:
    assert ZDR_TERMS_REF == "https://openrouter.ai/docs/guides/features/zdr"


async def test_the_dearest_endpoint_sets_the_price_never_under_priced() -> None:
    endpoints = {
        "data": [
            row("a/b", "0.0000001", "0.0000004"),
            row("a/b", "0.0000009", "0.0000003", input_cache_read="0.0000002"),
            row("a/b", "0.0000005", "0.0000020", safety=True),  # dear but retains: still counted in the price
        ]
    }
    models = await listed(endpoints, one_model("a/b", "0.0000001", "0.0000004"))
    plain, twin = models["openrouter/a/b"], models["openrouter-zdr/a/b"]
    assert (plain.input_cost_per_1k, plain.output_cost_per_1k) == (0.0001, 0.0004)
    assert (twin.input_cost_per_1k, twin.output_cost_per_1k) == (0.0009, 0.002)
    assert twin.cached_input_cost_per_1k == 0.0002 and plain.cached_input_cost_per_1k is None


async def test_the_twin_is_never_cheaper_than_the_headline_price() -> None:
    endpoints = {"data": [row("a/b", "0.0000001", "0.0000001")]}
    models = await listed(endpoints, one_model("a/b", "0.0000003", "0.0000005"))
    assert models["openrouter-zdr/a/b"].input_cost_per_1k == 0.0003
    assert models["openrouter-zdr/a/b"].output_cost_per_1k == 0.0005


async def test_a_free_model_with_a_zero_retention_endpoint_has_a_free_twin_until_that_endpoint_charges() -> (
    None
):
    free = one_model("a/b:free", "0", "0")
    twin = (await listed({"data": [row("a/b:free", "0", "0")]}, free))["openrouter-zdr/a/b:free"]
    assert twin.free is True
    charged = (await listed({"data": [row("a/b:free", "0.000001", "0")]}, free))["openrouter-zdr/a/b:free"]
    assert charged.free is False and charged.input_cost_per_1k == 0.001


@pytest.mark.parametrize("headline", ["0", "0.000001"])
async def test_a_twin_of_a_model_billed_per_request_is_not_free(headline: str) -> None:
    endpoints = {"data": [row("a/b", "0", "0", request="0.04")]}
    models = await listed(endpoints, one_model("a/b", headline, headline))
    twin = models["openrouter-zdr/a/b"]
    assert twin.free is False
    assert twin.input_cost_per_1k == (None if headline == "0" else 0.001)


async def test_a_twin_of_a_music_model_has_no_token_price() -> None:
    models = await listed({"data": [row("google/lyria-4", "0", "0")]})
    twin = models["openrouter-zdr/google/lyria-4"]
    assert twin.free is False and twin.input_cost_per_1k is None and twin.output_cost_per_1k is None


async def test_the_providers_own_routers_are_never_entries_nor_twins() -> None:
    endpoints = {"data": [row("openrouter/free", "0", "0"), row("openrouter/new-router", "0", "0")]}
    listing = {"data": [*LIST["data"], *one_model("openrouter/new-router", "0", "0")["data"]]}
    assert not [name for name in await listed(endpoints, listing) if "/openrouter/" in name]


@pytest.mark.parametrize(
    "answer",
    [
        (500, "boom"),
        (401, "no"),
        (403, "no"),
        (404, "no"),
        (200, "not json"),
        (200, {"data": "x"}),
        (200, []),
    ],
)
async def test_a_list_that_cannot_be_read_gives_no_twin_and_does_not_fail_the_listing(
    answer: tuple[int, Any],
) -> None:
    wire = Wire({MODELS: (200, LIST), ZDR: answer})
    names = sorted(m.model_name for m in await gateway(wire).list_models())
    assert len(names) == 7 and not [n for n in names if n.startswith("openrouter-zdr/")]


async def test_a_network_error_on_the_list_gives_no_twin() -> None:
    import httpx

    wire = Wire({MODELS: (200, LIST), ZDR: httpx.ConnectError("down")})
    assert len(await gateway(wire).list_models()) == 7


async def test_a_row_that_is_not_the_documented_shape_is_skipped() -> None:
    endpoints = {
        "data": ["x", {"model_id": 3}, {"no_model": True}, row("prime-intellect/intellect-4", "1", "1")]
    }
    assert "openrouter-zdr/prime-intellect/intellect-4" in await listed(endpoints)


async def test_a_listing_error_of_the_models_is_still_an_error() -> None:
    wire = Wire({MODELS: (500, "boom"), ("GET", "/api/v1/models"): (500, "boom"), ZDR: (200, ENDPOINTS)})
    with pytest.raises(UpstreamError):
        await gateway(wire).list_models()


async def test_the_test_counts_a_model_once() -> None:
    wire = Wire({MODELS: (200, LIST), ZDR: (200, ENDPOINTS), ("GET", "/api/v1/keys"): (200, {})})
    assert (await gateway(wire).test())["models"] == 7


async def test_an_id_with_a_routing_suffix_is_never_an_entry() -> None:
    """`:online` adds web search (the prompt leaves for a search provider); `:nitro` and `:floor` sort
    providers: none is a model, and a key's allowlist admits only an entry's exact name."""
    ids = ["a/b", "a/b:online", "a/b:nitro", "a/b:floor", "a/b:free", "a/b:thinking"]
    listing = {"data": [{"id": i, "pricing": {"prompt": "0.000001", "completion": "0.000001"}} for i in ids]}
    wire = Wire({MODELS: (200, listing)})
    names = sorted(m.model_name for m in await gateway(wire).list_models())
    assert names == ["openrouter/a/b", "openrouter/a/b:free", "openrouter/a/b:thinking"]
