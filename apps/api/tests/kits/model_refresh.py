"""The daily refresh of the catalogues, in a test (S106-08, ADR 0350).

Three organisations: two hold entries of a platform provider and of the deployment's gateway, one holds the
gateway's only; northwind also holds a provider of its own. The providers' adapters are scripted. Shared with
the tests of the zero-retention route (S106-21).
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import GatewayModel

from .model_gateway import MODELS, Scripted
from .model_providers import KEY_1, ORG, PLATFORM, _declare, sealed_key  # noqa: F401 - the fixture

PLAT = "plat-or"
OWN = "nw-or"


def _model(name: str, input_price: float = 0.001, output_price: float = 0.002) -> GatewayModel:
    return GatewayModel(
        model_name=name,
        litellm_model=name,
        provider="openrouter",
        input_cost_per_1k=input_price,
        output_cost_per_1k=output_price,
    )


class Listing:
    capabilities = frozenset({"list_models"})

    def __init__(self, models: list[GatewayModel]) -> None:
        self.models = models
        self.calls = 0
        self.fail: str | None = None

    async def list_models(self) -> list[GatewayModel]:
        self.calls += 1
        if self.fail:
            raise RuntimeError(self.fail)
        return list(self.models)

    async def aclose(self) -> None:
        return None


class World:
    def __init__(self) -> None:
        self.listings: dict[str, Listing] = {}
        self.gateway = Scripted(list(MODELS))
        self.deployment = Scripted([GatewayModel(model_name="openrouter/*", litellm_model="openrouter/*")])


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    from tranibor_api.services import model_refresh

    built = World()

    async def org_gateway(session: Any, org_id: str) -> Scripted:
        return built.gateway

    monkeypatch.setattr(model_refresh, "build_gateway", lambda row, key: built.listings[row.name])
    monkeypatch.setattr(model_refresh, "org_gateway", org_gateway)
    monkeypatch.setattr(model_refresh, "deployment_gateway", lambda: built.deployment)
    return built


async def _ready(client: AsyncClient, path: str, name: str) -> None:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    await _declare(client, path, {"name": name, "kind": "openrouter"})
    assert (await client.put(f"{path}/{name}/key", json={"value": KEY_1})).status_code == 200
    async with session_scope(orgs="*") as db:
        row = (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == name))).scalar_one()
        row.test_status = "ok"


async def _provider(name: str) -> Any:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        return (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == name))).scalar_one()


async def _set_provider(name: str, **fields: Any) -> None:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        row = (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == name))).scalar_one()
        for key, value in fields.items():
            setattr(row, key, value)


@pytest.fixture
async def setup(client: AsyncClient, admin: str, world: World, sealed_key: None) -> World:  # noqa: F811
    """Northwind and contoso hold `plat-or` and the gateway; fabrikam holds the gateway only; northwind also
    holds `nw-or`, its own provider."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import model_catalogue

    await _ready(client, PLATFORM, PLAT)
    await _ready(client, ORG, OWN)
    world.listings[PLAT] = Listing([_model("openrouter/a/one"), _model("openrouter/a/two")])
    world.listings[OWN] = Listing([_model("openrouter/own/one")])
    async with session_scope(orgs="*") as db:
        for slug in ("contoso", "fabrikam"):
            db.add(Organization(slug=slug, name=slug.title()))
        await db.flush()
        orgs = {o.slug: o for o in (await db.execute(select(Organization))).scalars()}
        for slug in ("northwind", "contoso", "fabrikam"):
            await model_catalogue.sync(db, orgs[slug], world.gateway.models, "admin")
        for slug in ("northwind", "contoso"):
            await model_catalogue.sync(
                db, orgs[slug], world.listings[PLAT].models, "admin", provider_name=PLAT
            )
        await model_catalogue.sync(
            db, orgs["northwind"], world.listings[OWN].models, "admin", provider_name=OWN
        )
    world.listings[PLAT].calls = world.listings[OWN].calls = 0
    return world


async def _refresh() -> list[dict[str, Any]]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.model_refresh import refresh_catalogues

    async with session_scope(orgs="*") as db:
        return await refresh_catalogues(db)


def _item(items: list[dict[str, Any]], organisation: str, provider: str | None) -> dict[str, Any]:
    (found,) = [i for i in items if i["organisation"] == organisation and i["provider"] == provider]
    return found
