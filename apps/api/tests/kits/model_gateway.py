"""The organisation's model gateway, scripted: it lists what the test says (S39-07b, ADR 0060)."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_core import GatewayModel

MODELS = [
    GatewayModel(
        model_name="platform/standard",
        litellm_model="anthropic/claude-sonnet-5",
        provider="anthropic",
        input_cost_per_1k=0.003,
        output_cost_per_1k=0.015,
    ),
    GatewayModel(
        model_name="platform/strong",
        litellm_model="anthropic/claude-opus-5",
        provider="anthropic",
        input_cost_per_1k=0.015,
        output_cost_per_1k=0.075,
    ),
]


class Scripted:
    """A gateway that lists what the test says; a different type from LiteLLM on purpose."""

    capabilities = frozenset({"list_models"})

    def __init__(self, models: list[GatewayModel]) -> None:
        self.models = models

    async def list_models(self) -> list[GatewayModel]:
        return list(self.models)


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Scripted:
    scripted = Scripted(list(MODELS))

    async def org_gateway(session: Any, org_id: str) -> Scripted:
        return scripted

    async def with_type(session: Any, org_id: str) -> tuple[str, Scripted]:
        return "scripted", scripted

    monkeypatch.setattr("tranibor_api.routers.model_catalogue.org_gateway", org_gateway)
    monkeypatch.setattr("tranibor_api.routers.model_catalogue.org_gateway_and_type", with_type)
    return scripted
