# SPDX-License-Identifier: Apache-2.0
"""What the LiteLLM adapter reads of a model beyond its prices (S106-04, ADR 0350): the operator's
`model_info.data_handling` and `model_info.tags`, and the vendor."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_adapters.fakes.wire import Wire
from tranibor_adapters.gateway.litellm import LiteLlmGateway
from tranibor_core.domain import GatewayModel, ModelDataHandling


async def read(entries: list[dict[str, Any]]) -> dict[str, GatewayModel]:
    wire = Wire({("GET", "/model/info"): (200, {"data": entries})})
    gateway = LiteLlmGateway("http://litellm", "sk-master", client=wire.client())  # gitleaks:allow
    return {m.model_name: m for m in await gateway.list_models()}


def entry(name: str, model: str, info: dict[str, Any]) -> dict[str, Any]:
    return {"model_name": name, "litellm_params": {"model": model}, "model_info": info}


async def test_the_operators_declaration_of_what_a_model_does_with_data_is_read() -> None:
    models = await read(
        [
            entry(
                "platform/eu",
                "azure/gpt",
                {
                    "data_handling": {
                        "retention_days": 0,
                        "training_use": False,
                        "hosting": "vendor",
                        "region": "eu",
                        "assurance": "contract",
                        "terms_ref": "https://example.org/terms",
                        "something_else": 1,
                    },
                    "tags": ["eu", "approved", 3],
                },
            )
        ]
    )
    model = models["platform/eu"]
    assert model.data_handling == ModelDataHandling(
        retention_days=0,
        training_use=False,
        hosting="vendor",
        region="eu",
        assurance="contract",
        terms_ref="https://example.org/terms",
    )
    assert model.tags == ["eu", "approved"]


async def test_a_value_of_the_wrong_type_is_unknown() -> None:
    models = await read(
        [
            entry(
                "m",
                "x/y",
                {"data_handling": {"retention_days": "30", "training_use": "no", "hosting": 4, "region": ""}},
            ),
            entry("b", "x/y", {"data_handling": {"retention_days": True}}),
            entry("n", "x/y", {"data_handling": {"retention_days": -1}, "tags": "eu"}),
        ]
    )
    assert models["m"].data_handling == ModelDataHandling()
    assert models["b"].data_handling == ModelDataHandling()
    assert models["n"].data_handling == ModelDataHandling() and models["n"].tags == []


async def test_a_model_that_declares_nothing_is_unknown() -> None:
    (model,) = (await read([entry("plain", "openai/gpt", {})])).values()
    assert model.data_handling is None and model.tags == []


@pytest.mark.parametrize(
    ("name", "model", "info", "vendor"),
    [
        (
            "platform/standard",
            "anthropic/tranibor-sonnet",
            {"provider_model": "anthropic/claude-x"},
            "anthropic",
        ),
        ("alias", "openai/dep", {"provider_model": "mistral/large"}, "mistral"),
        ("meta/llama", "openai/dep", {}, "meta"),
        ("bare", "openai/dep", {}, ""),
        ("bare", "openai/dep", {"provider_model": "no-slash"}, ""),
    ],
)
async def test_the_vendor_comes_from_the_provider_model_else_the_id(
    name: str, model: str, info: dict[str, Any], vendor: str
) -> None:
    assert (await read([entry(name, model, info)]))[name].vendor == vendor
