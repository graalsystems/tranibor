# SPDX-License-Identifier: Apache-2.0
"""What the OpenRouter adapter reads of a model and of the key (S106-04, ADR 0350).

The model list is a real answer of the public `/models`, cut to six entries (no key is needed to read
it): a free model, a paid one with a cache price, one that makes images, a dynamic router (`-1`, left
out), a `~` alias (left out), a model with an expiry date, three music models billed per request and the
free router (`openrouter/free`, left out). The `/key` answer is written by hand from
its real shape, with invented values."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.gateway.openrouter import OpenRouterGateway
from tranibor_core.domain import GatewayModel, ModelDataHandling

from ._transport import Wire

MGMT = "sk-or-v1-management-secret"  # gitleaks:allow
LIST = json.loads((Path(__file__).parent / "fixtures" / "openrouter_models.json").read_text())
KEY = {
    "data": {
        "label": "sk-or-v1-abc...def",
        "is_free_tier": True,
        "limit": 50,
        "data_policy": {
            "zdr_required": {
                "anthropic": False,
                "openai": False,
                "google": False,
                "xai": False,
                "other": False,
            },
            "free_model_training_disabled": False,
            "paid_model_training_disabled": True,
        },
        "free_model_daily_requests": {"used": 0, "limit": 50, "remaining": 50},
    }
}


def gateway(wire: Wire) -> OpenRouterGateway:
    return OpenRouterGateway(MGMT, client=wire.client())


async def listed() -> dict[str, GatewayModel]:
    wire = Wire({("GET", "/api/v1/models/user"): (200, LIST)})
    return {m.model_name: m for m in await gateway(wire).list_models()}


async def test_a_router_and_an_alias_are_not_models() -> None:
    models = await listed()
    assert sorted(models) == [
        "openrouter/google/gemini-3.7-flash",
        "openrouter/google/gemini-nano-banana-3",
        "openrouter/google/lyria-3-clip-preview",
        "openrouter/google/lyria-3-pro-preview",
        "openrouter/google/lyria-4",
        "openrouter/prime-intellect/intellect-4",
        "openrouter/prime-intellect/intellect-4:free",
    ]


async def test_an_entry_is_named_as_the_deployments_gateway_routes_it() -> None:
    for model in (await listed()).values():
        assert model.litellm_model == model.model_name
        assert model.provider == "openrouter"


async def test_a_free_model_is_free_and_a_paid_one_is_not() -> None:
    models = await listed()
    free = models["openrouter/prime-intellect/intellect-4:free"]
    paid = models["openrouter/prime-intellect/intellect-4"]
    assert free.free is True and free.input_cost_per_1k == 0.0
    assert paid.free is False and paid.input_cost_per_1k == 0.0001 and paid.output_cost_per_1k == 0.0004
    assert paid.cached_input_cost_per_1k == 0.00001


async def test_a_missing_price_is_not_a_free_model() -> None:
    wire = Wire(
        {("GET", "/api/v1/models/user"): (200, {"data": [{"id": "a/b", "pricing": {"prompt": "0"}}]})}
    )
    (model,) = await gateway(wire).list_models()
    assert model.free is False


@pytest.mark.parametrize("ident", ["lyria-4", "lyria-3-pro-preview", "lyria-3-clip-preview"])
async def test_a_model_billed_per_request_is_neither_free_nor_priced_per_token(ident: str) -> None:
    model = (await listed())[f"openrouter/google/{ident}"]
    assert model.free is False
    assert (model.input_cost_per_1k, model.output_cost_per_1k, model.cached_input_cost_per_1k) == (
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("more", "free"),
    [
        ({"request": "0", "discount": 0.5}, True),
        ({"overrides": [{"min_prompt_tokens": 1000, "prompt": "0", "utc_start": "0100"}]}, True),
        ({"overrides": [{"min_prompt_tokens": 1000, "prompt": "0.000001"}]}, False),
        ({"image": "0.02"}, False),
        ({"some_new_price": "0.1"}, False),
        ({"request": None}, False),
    ],
)
async def test_free_means_every_stated_price_is_zero(more: dict[str, Any], free: bool) -> None:
    pricing = {"prompt": "0", "completion": "0", **more}
    wire = Wire({("GET", "/api/v1/models/user"): (200, {"data": [{"id": "a/b", "pricing": pricing}]})})
    (model,) = await gateway(wire).list_models()
    assert model.free is free
    assert model.input_cost_per_1k == (0.0 if free else None)


async def test_the_facts_of_a_text_model() -> None:
    model = (await listed())["openrouter/prime-intellect/intellect-4"]
    assert model.vendor == "prime-intellect" and model.owned_by == "prime-intellect"
    assert model.description.startswith("INTELLECT-4 is a 284B-parameter")
    assert model.input_modalities == ["text"] and model.output_modalities == ["text"]
    assert model.max_output_tokens == 131072 and model.max_input_tokens == 1048576
    assert model.expires_at is None and model.tags == []


async def test_a_model_that_makes_images_says_so() -> None:
    model = (await listed())["openrouter/google/gemini-nano-banana-3"]
    assert model.input_modalities == ["image", "text"] and model.output_modalities == ["image", "text"]
    assert model.supports_vision is True and model.max_output_tokens == 65536 and model.vendor == "google"


async def test_an_expiry_date_is_read() -> None:
    model = (await listed())["openrouter/google/gemini-3.7-flash"]
    assert model.expires_at == datetime(2027, 1, 28, tzinfo=UTC)


async def test_an_aggregator_guarantees_nothing_about_data() -> None:
    for model in (await listed()).values():
        assert model.data_handling == ModelDataHandling(hosting="aggregator")
        assert model.data_handling is not None and model.data_handling.assurance is None


@pytest.mark.parametrize("status", [401, 403, 404])
async def test_the_public_list_is_the_fallback_of_the_users_list(status: int) -> None:
    wire = Wire({("GET", "/api/v1/models/user"): (status, "no"), ("GET", "/api/v1/models"): (200, LIST)})
    assert len(await gateway(wire).list_models()) == 7
    assert wire.sent() == [
        ("GET", "/api/v1/models/user"),
        ("GET", "/api/v1/models"),
        ("GET", "/api/v1/endpoints/zdr"),
    ]


async def test_the_users_list_is_preferred() -> None:
    wire = Wire({("GET", "/api/v1/models/user"): (200, LIST), ("GET", "/api/v1/models"): (500, "x")})
    assert len(await gateway(wire).list_models()) == 7
    assert wire.sent() == [("GET", "/api/v1/models/user"), ("GET", "/api/v1/endpoints/zdr")]


async def test_another_error_is_not_hidden_by_the_fallback() -> None:
    wire = Wire({("GET", "/api/v1/models/user"): (500, "boom"), ("GET", "/api/v1/models"): (200, LIST)})
    with pytest.raises(UpstreamError):
        await gateway(wire).list_models()


async def test_the_account_standing() -> None:
    wire = Wire({("GET", "/api/v1/key"): (200, KEY)})
    assert await gateway(wire).account() == {
        "free_tier": True,
        "free_requests_per_day": 50,
        "training_allowed_free": True,
        "training_allowed_paid": False,
    }
    assert wire.requests[0].headers["Authorization"] == f"Bearer {MGMT}"


@pytest.mark.parametrize("body", [{}, {"data": {}}, {"data": {"data_policy": None, "is_free_tier": "yes"}}])
async def test_an_account_that_says_nothing_is_unknown(body: dict[str, Any]) -> None:
    wire = Wire({("GET", "/api/v1/key"): (200, body)})
    assert await gateway(wire).account() == {
        "free_tier": None,
        "free_requests_per_day": None,
        "training_allowed_free": None,
        "training_allowed_paid": None,
    }


async def test_an_account_error_never_carries_the_key() -> None:
    wire = Wire({("GET", "/api/v1/key"): (401, f"bad token {MGMT}")})
    with pytest.raises(UpstreamError) as raised:
        await gateway(wire).account()
    assert MGMT not in str(raised.value) and raised.value.status_code == 401
