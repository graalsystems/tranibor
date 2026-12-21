"""The zero-retention route in the catalogue (S106-21, ADR 0350).

A provider's sync lists each model twice when the aggregator has an endpoint that keeps nothing for it:
`openrouter/<id>` (says nothing about data) and `openrouter-zdr/<id>` (zero retention, declared). The twin is
admitted for `internal` data by the default rules, never `secret`, and is unusable while the deployment's
gateway does not list that route.
"""

# ruff: noqa: F811 - fixtures imported from other modules are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import CatalogueEntry, GatewayModel, ModelPolicy
from tranibor_core.domain import ModelDataHandling

from .kits.gateway_served import USABLE, Sides, _provider, _set_provider, _usable, sides  # noqa: F401
from .kits.model_gateway import Scripted, gateway  # noqa: F401 - the fixture
from .kits.model_providers import sealed_key  # noqa: F401 - the fixture
from .kits.model_refresh import World, _item, _refresh, setup, world  # noqa: F401 - the fixtures
from .kits.model_refresh import _provider as _row
from .kits.provider_catalogue import BASE, Listing, _entries, _ready, providers  # noqa: F401

PLAIN = "openrouter/acme/fast"
TWIN = "openrouter-zdr/acme/fast"
ZERO = ModelDataHandling(
    retention_days=0,
    training_use=False,
    hosting="aggregator",
    assurance="declared",
    terms_ref="https://x.test/zdr",
)


def _model(name: str, handling: ModelDataHandling) -> GatewayModel:
    return GatewayModel(
        model_name=name,
        litellm_model=name,
        provider="openrouter",
        input_cost_per_1k=0.001,
        output_cost_per_1k=0.002,
        data_handling=handling,
    )


def _listing() -> Listing:
    return Listing([_model(PLAIN, ModelDataHandling(hosting="aggregator")), _model(TWIN, ZERO)])


async def test_a_provider_sync_creates_both_families_disabled(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,
    providers: dict[str, Listing],
) -> None:
    await _ready(client, "or-a")
    providers["or-a"] = _listing()
    synced = await client.post(f"{BASE}/sync", json={"provider": "or-a"})
    assert synced.status_code == 200, synced.text
    assert synced.json() == {"added": 2, "missing": 0, "seen": 2, "conflicts": []}
    entries = await _entries(client)
    assert entries[PLAIN]["enabled"] is False and entries[TWIN]["enabled"] is False
    assert entries[PLAIN]["provider_name"] == entries[TWIN]["provider_name"] == "or-a"
    assert entries[TWIN]["gateway"]["data_handling"]["retention_days"] == 0
    assert entries[TWIN]["gateway"]["data_handling"]["assurance"] == "declared"
    assert entries[PLAIN]["gateway"]["data_handling"]["retention_days"] is None


async def test_the_twin_is_admitted_for_internal_data_and_never_secret_and_the_plain_entry_for_neither(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,
    providers: dict[str, Listing],
) -> None:
    await _ready(client, "or-a")
    providers["or-a"] = _listing()
    await client.post(f"{BASE}/sync", json={"provider": "or-a"})
    entries = await _entries(client)
    assert entries[TWIN]["allowed_classes"] == ["public", "internal"]
    assert entries[PLAIN]["allowed_classes"] == ["public"]


def test_the_core_default_rules_say_the_same_of_the_facts() -> None:
    from tranibor_core.data_classes import ModelFacts, allowed_classes

    facts = ModelFacts(retention_days=0, training_use=False, hosting="aggregator", assurance="declared")
    assert allowed_classes(facts) == ("public", "internal")
    assert allowed_classes(ModelFacts(hosting="aggregator")) == ("public",)


# ───────────────────── only listed when the gateway really serves the route ─────────────────────


async def _twin_entry(name: str) -> None:
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(
                org_id=organisation.id,
                model_name=name,
                provider_name="openrouter",
                display_name=name,
                source="gateway",
                enabled=True,
                allowed_roles=[],
                usages=["agent"],
                notes="",
                gateway_facts={"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002},
            )
        )


async def test_a_twin_is_usable_only_when_the_gateway_lists_its_route(
    client: AsyncClient, admin: str, sides: Sides
) -> None:
    await _provider()
    await _twin_entry(PLAIN)
    await _twin_entry(TWIN)
    await _set_provider(served_prefixes=["openrouter"])
    usable = await _usable(client)
    assert PLAIN in usable and TWIN not in usable
    await _set_provider(served_prefixes=["openrouter", "openrouter-zdr"])
    assert {PLAIN, TWIN} <= set(await _usable(client))
    await _set_provider(served_prefixes=["openrouter-zdr"])
    assert TWIN in await _usable(client) and PLAIN not in await _usable(client)


async def test_a_provider_served_before_the_prefixes_were_recorded_is_not_assumed_to_serve_the_zdr_route(
    client: AsyncClient, admin: str, sides: Sides
) -> None:
    await _provider()
    await _twin_entry(PLAIN)
    await _twin_entry(TWIN)
    await _set_provider(served_prefixes=None)
    usable = await _usable(client)
    assert PLAIN in usable and TWIN not in usable


def test_the_refusal_names_the_missing_route_in_the_resolvers_words() -> None:
    entry = CatalogueEntry(provider_name="or", served_through_gateway=True, served_prefixes=("openrouter",))
    policy = ModelPolicy(entries={TWIN: entry, PLAIN: entry})
    refusal = policy.check(TWIN)
    assert refusal is not None and "`openrouter-zdr/*`" in refusal and "providerRoutes" in refusal
    assert policy.check(PLAIN) is None
    listed = CatalogueEntry(
        provider_name="or", served_through_gateway=True, served_prefixes=("openrouter", "openrouter-zdr")
    )
    assert ModelPolicy(entries={TWIN: listed}).check(TWIN) is None
    unknown = CatalogueEntry(provider_name="or", served_through_gateway=True)
    assert ModelPolicy(entries={TWIN: unknown}).check(TWIN) is not None
    assert ModelPolicy(entries={PLAIN: unknown}).check(PLAIN) is None
    direct = CatalogueEntry(provider_name="or", served_through_gateway=False)
    assert ModelPolicy(entries={TWIN: direct}).check(TWIN) is None, (
        "a direct provider is not wired: as before"
    )


async def test_a_provider_state_is_still_said_before_the_route() -> None:
    entry = CatalogueEntry(
        provider_name="or", served_through_gateway=True, provider_state="no_key", served_prefixes=()
    )
    refusal = ModelPolicy(entries={TWIN: entry}).check(TWIN)
    assert refusal is not None and "has no key" in refusal


# ───────────────────────────── served_through_of, and what the refresh records ─────────────────────────────


def test_served_through_with_only_the_zdr_prefix_listed() -> None:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.services.model_providers import served_prefixes_of, served_through_of

    platform = ModelProviderRow(name="or", kind="openrouter", org_id=None)
    own = ModelProviderRow(name="or", kind="openrouter", org_id="an-org")
    only_zdr = ["platform/standard", "openrouter-zdr/*"]
    both = ["openrouter/*", "openrouter-zdr/a/b"]
    assert served_through_of(platform, only_zdr) == "gateway"
    assert served_prefixes_of(platform, only_zdr) == ["openrouter-zdr"]
    assert served_prefixes_of(platform, both) == ["openrouter", "openrouter-zdr"]
    assert served_prefixes_of(platform, ["openrouter/*"]) == ["openrouter"]
    assert served_prefixes_of(platform, ["openrouter-zdr/", "openrouter-zdrx/a", "platform/x"]) == []
    assert served_prefixes_of(own, both) == []


async def test_the_refresh_records_which_prefixes_the_gateway_lists(setup: World) -> None:
    setup.deployment.models = [
        GatewayModel(model_name="openrouter/*", litellm_model="openrouter/*"),
        GatewayModel(model_name="openrouter-zdr/*", litellm_model="openrouter/*"),
    ]
    await _refresh()
    assert (await _row("plat-or")).served_prefixes == ["openrouter", "openrouter-zdr"]
    setup.deployment.models = [GatewayModel(model_name="openrouter/*", litellm_model="openrouter/*")]
    await _refresh()
    assert (await _row("plat-or")).served_prefixes == ["openrouter"]
    assert (await _row("nw-or")).served_prefixes is None, "an organisation's provider is never served so"


async def test_the_gateway_sync_ignores_zdr_names_like_the_plain_ones(setup: World) -> None:
    setup.gateway.models.append(
        GatewayModel(model_name="openrouter-zdr/z/priced", litellm_model="openrouter/z/priced")
    )
    items = await _refresh()
    assert _item(items, "northwind", None)["added"] == 0


async def test_a_provider_test_records_the_listed_prefixes(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.services import model_providers

    class Probe:
        capabilities = frozenset({"list_models"})

        async def test(self) -> dict[str, Any]:
            return {"ok": True, "models": 1}

        async def aclose(self) -> None:
            return None

    class Deployment:
        async def list_models(self) -> list[GatewayModel]:
            return [GatewayModel(model_name="openrouter-zdr/a/b", litellm_model="x")]

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: Probe())
    monkeypatch.setattr(model_providers, "deployment_gateway", Deployment)
    monkeypatch.setattr(model_providers, "open_key", lambda row: "a-key")  # gitleaks:allow
    row = ModelProviderRow(name="or", kind="openrouter", org_id=None)
    await model_providers.run_test(row)
    assert row.served_through == "gateway" and row.served_prefixes == ["openrouter-zdr"]
