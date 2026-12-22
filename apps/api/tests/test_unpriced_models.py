"""A model without a price is not a free model (S106-09, ADR 0350): it is not offered to a run until an
administrator prices it, and only the provider's own declaration makes a model free."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.gateway import DEFAULT_MODELS
from tranibor_api.services.model_catalogue import price_from
from tranibor_core import GatewayModel, ModelPolicy
from tranibor_core.models import CatalogueEntry

from .kits.model_gateway import Scripted, gateway  # noqa: F401 - the fixture

BASE = "/api/v1/orgs/northwind/models"
SPEC: dict[str, Any] = {"instructions": "Do the work.", "model": "vendor/paid"}


def _models() -> list[GatewayModel]:
    return [
        GatewayModel(
            model_name="vendor/paid",
            litellm_model="vendor/paid",
            provider="vendor",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(model_name="vendor/blank", litellm_model="vendor/blank", provider="vendor"),
        GatewayModel(
            model_name="vendor/zero",
            litellm_model="vendor/zero",
            provider="vendor",
            input_cost_per_1k=0.0,
            output_cost_per_1k=0.0,
        ),
        GatewayModel(
            model_name="vendor/free",
            litellm_model="vendor/free",
            provider="vendor",
            input_cost_per_1k=0.0,
            output_cost_per_1k=0.0,
            free=True,
        ),
        GatewayModel(
            model_name="vendor/embed",
            litellm_model="vendor/embed",
            provider="vendor",
            input_cost_per_1k=0.0001,
            mode="embedding",
        ),
    ]


@pytest.mark.parametrize(
    ("facts", "priced_by", "free", "usable"),
    [
        ({"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002}, "gateway", False, True),
        ({"input_cost_per_1k": 0.0001, "output_cost_per_1k": None}, "gateway", False, True),
        # An embedding model bills its input only: one price above zero is a price (`platform/embed`).
        ({"input_cost_per_1k": 0.00002, "output_cost_per_1k": 0.0}, "gateway", False, True),
        ({"input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0, "free": True}, "gateway", True, True),
        ({"input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0}, "none", False, False),
        ({"input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0, "free": False}, "none", False, False),
        ({"input_cost_per_1k": None, "output_cost_per_1k": None, "free": True}, "none", False, False),
        ({}, "none", False, False),
        (None, "none", False, False),
    ],
)
def test_the_three_price_states(
    facts: dict[str, Any] | None, priced_by: str, free: bool, usable: bool
) -> None:
    price = price_from(None, facts)
    assert (price.priced_by, price.free, price.usable) == (priced_by, free, usable)
    if free:
        assert (price.input_per_1k, price.output_per_1k) == (0.0, 0.0)


def test_the_policy_refuses_an_unpriced_model_naming_it_and_the_remedy() -> None:
    policy = ModelPolicy(
        entries={"vendor/blank": CatalogueEntry(priced=False), "vendor/paid": CatalogueEntry()}
    )
    refusal = policy.check("vendor/blank")
    assert refusal is not None
    assert "vendor/blank" in refusal and "administrator must set a price" in refusal
    assert policy.check("vendor/paid") is None


def test_no_model_the_deployment_ships_is_unpriced() -> None:
    """The fake gateway's models (the deployment's default aliases, in tests) all carry a price; the
    embedding model has an input price only, which is enough."""
    for model in DEFAULT_MODELS:
        facts = {"input_cost_per_1k": model.input_cost_per_1k, "output_cost_per_1k": model.output_cost_per_1k}
        assert price_from(None, facts).usable, model.model_name


async def _usable(client: AsyncClient, **query: str) -> dict[str, Any]:
    found = (await client.get(f"{BASE}/usable", params={**query, "limit": "200"})).json()
    return {m["model_name"]: m for m in found["items"]}


async def test_an_unpriced_model_is_listed_to_the_administrator_and_not_offered_to_a_run(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models = _models()
    await client.post(f"{BASE}/sync")
    entries = {e["model_name"]: e for e in (await client.get(BASE)).json()["entries"]}
    assert {"vendor/blank", "vendor/zero"} <= set(entries), "the administrator's list still shows them"
    assert entries["vendor/free"]["gateway"]["free"] is True

    usable = await _usable(client)
    assert set(usable) == {"vendor/paid", "vendor/free"}
    assert (
        usable["vendor/free"]["input_cost_per_1k"] == 0.0 and usable["vendor/free"]["priced_by"] == "gateway"
    )
    # an embedding model with an input price only is priced
    assert (
        await client.patch(f"{BASE}/{entries['vendor/embed']['id']}", json={"usages": ["embed"]})
    ).status_code == 200
    assert "vendor/embed" in await _usable(client, usage="embed")


async def test_a_price_override_makes_an_unpriced_model_usable(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models = _models()
    await client.post(f"{BASE}/sync")
    entries = {e["model_name"]: e for e in (await client.get(BASE)).json()["entries"]}
    assert "vendor/zero" not in await _usable(client)
    patched = await client.patch(
        f"{BASE}/{entries['vendor/zero']['id']}",
        json={"price_override": {"input_per_1k": 0.5, "output_per_1k": 1.5}},
    )
    assert patched.status_code == 200
    usable = await _usable(client)
    assert usable["vendor/zero"]["priced_by"] == "override"


async def test_an_agent_on_an_unpriced_model_is_refused_with_the_sentence(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models = _models()
    await client.post(f"{BASE}/sync")
    create = {"slug": "worker", "display_name": "Worker", "spec": {**SPEC, "model": "vendor/blank"}}
    refused = await client.post("/api/v1/orgs/northwind/agents", json=create)
    assert refused.status_code == 422, refused.text
    assert "vendor/blank" in refused.text and "administrator must set a price" in refused.text
    paid = await client.post("/api/v1/orgs/northwind/agents", json={**create, "spec": SPEC})
    assert paid.status_code == 201, paid.text


async def test_a_model_added_by_hand_that_the_gateway_prices_is_usable_without_a_sync(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """S106-09 left an entry added by hand without its facts until a sync, so unpriced and refused, though
    the gateway priced it (the nightly e2e, `platform/decide`). The add reads them for that model."""
    gateway.models = _models()
    added = await client.post(BASE, json={"model_name": "vendor/paid", "usages": ["agent"]})
    assert added.status_code == 201, added.text
    assert added.json()["gateway"]["input_cost_per_1k"] == 0.001
    usable = await _usable(client)
    assert usable["vendor/paid"]["priced_by"] == "gateway"


async def test_a_model_added_by_hand_that_the_gateway_does_not_list_stays_unpriced(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models = _models()
    added = await client.post(BASE, json={"model_name": "vendor/private-route", "usages": ["agent"]})
    assert added.status_code == 201, added.text
    assert "vendor/private-route" not in await _usable(client)


async def test_a_gateway_that_does_not_answer_never_refuses_the_add(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def down() -> list[GatewayModel]:
        raise ConnectionError("the gateway is down")

    monkeypatch.setattr(gateway, "list_models", down)
    added = await client.post(BASE, json={"model_name": "vendor/paid", "usages": ["agent"]})
    assert added.status_code == 201, added.text
    assert "vendor/paid" not in await _usable(client), "unpriced, with the policy's sentence, until a price"
