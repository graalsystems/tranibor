"""S106-08 (ADR 0350): the catalogues refresh themselves daily and enable nothing.

Three organisations: two hold entries of a platform provider and of the deployment's gateway, one holds the
gateway's only and is left alone by the provider's refresh. The providers' adapters are scripted.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import GatewayModel

from .kits.model_gateway import MODELS, Scripted
from .kits.model_providers import KEY_1, ORG, PLATFORM, _declare, sealed_key  # noqa: F401 - the fixture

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


async def _rows(slug: str) -> dict[str, Any]:
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        org = (await db.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
        rows = (
            await db.execute(select(ModelCatalogueRow).where(ModelCatalogueRow.org_id == org.id))
        ).scalars()
        return {row.model_name: row for row in rows}


async def _refresh() -> list[dict[str, Any]]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.model_refresh import refresh_catalogues

    async with session_scope(orgs="*") as db:
        return await refresh_catalogues(db)


def _item(items: list[dict[str, Any]], organisation: str, provider: str | None) -> dict[str, Any]:
    (found,) = [i for i in items if i["organisation"] == organisation and i["provider"] == provider]
    return found


async def test_a_new_model_arrives_disabled_even_in_open_mode_whatever_its_source(setup: World) -> None:
    setup.listings[PLAT].models.append(_model("openrouter/a/three"))
    setup.gateway.models.append(GatewayModel(model_name="platform/extra", litellm_model="x/y"))
    setup.gateway.models.append(GatewayModel(model_name="openrouter/*", litellm_model="openrouter/*"))
    items = await _refresh()
    for slug in ("northwind", "contoso"):
        assert _item(items, slug, PLAT)["added"] == 1
        assert (await _rows(slug))["openrouter/a/three"].enabled is False
    assert (await _rows("fabrikam")).get("openrouter/a/three") is None, "fabrikam never synced the provider"
    assert not [i for i in items if i["organisation"] == "fabrikam" and i["provider"] == PLAT]
    # the deployment's own gateway too: `open` enables what an administrator syncs, not what a job finds
    assert (await _rows("northwind"))["platform/extra"].enabled is False
    # and the route the gateway declares for a provider is not a model
    assert "openrouter/*" not in await _rows("northwind")


async def test_what_an_administrator_decided_survives_a_refresh(setup: World) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        row = (await _rows_in(db, "northwind"))["openrouter/a/one"]
        row.enabled = True
        row.tags = ["reviewed"]
        row.input_per_1k_override = 0.5
        row.output_per_1k_override = 0.7
        row.data_handling_override = {"hosting": "vendor"}
        row.display_name = "Chosen"
    setup.listings[PLAT].models[0] = _model("openrouter/a/one", 0.009, 0.01)
    await _refresh()
    row = (await _rows("northwind"))["openrouter/a/one"]
    assert row.enabled is True and row.tags == ["reviewed"] and row.display_name == "Chosen"
    assert (row.input_per_1k_override, row.output_per_1k_override) == (0.5, 0.7)
    assert row.data_handling_override == {"hosting": "vendor"}
    assert row.gateway_facts["input_cost_per_1k"] == 0.009, "the listed price is read again"
    assert (await _rows("contoso"))["openrouter/a/one"].enabled is False


async def _rows_in(db: Any, slug: str) -> dict[str, Any]:
    from tranibor_api.db.models import ModelCatalogueRow, Organization

    org = (await db.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
    rows = (await db.execute(select(ModelCatalogueRow).where(ModelCatalogueRow.org_id == org.id))).scalars()
    return {row.model_name: row for row in rows}


async def test_a_model_gone_is_marked_missing_and_only_in_its_provider(setup: World) -> None:
    setup.listings[PLAT].models.pop()  # `a/two` is gone
    items = await _refresh()
    assert _item(items, "northwind", PLAT)["missing"] == 1
    rows = await _rows("northwind")
    assert rows["openrouter/a/two"].missing_since is not None
    assert rows["openrouter/a/one"].missing_since is None
    assert rows["openrouter/own/one"].missing_since is None, "another provider's rows are not marked"
    assert rows["platform/standard"].missing_since is None


async def test_a_changed_price_is_counted_audited_and_served(setup: World, client: AsyncClient) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    setup.listings[PLAT].models[0] = _model("openrouter/a/one", 0.004, 0.002)
    items = await _refresh()
    assert _item(items, "northwind", PLAT)["prices_changed"] == 1
    assert _item(items, "northwind", None)["prices_changed"] == 0
    shown = {
        e["model_name"]: e for e in (await client.get("/api/v1/orgs/northwind/models")).json()["entries"]
    }
    assert shown["openrouter/a/one"]["gateway"]["input_cost_per_1k"] == 0.004
    async with session_scope(orgs="*") as db:
        lines = (
            (await db.execute(select(AuditLog).where(AuditLog.action == "models.catalogue.refresh")))
            .scalars()
            .all()
        )
    plat = [line for line in lines if line.payload.get("provider") == PLAT]
    assert len(plat) == 2, "one line per organisation and provider"
    assert {line.actor_kind for line in lines} == {"system"}
    changed = [line.payload for line in plat if line.payload["prices_changed"]]
    assert len(changed) == 2 and {"added", "missing", "seen", "conflicts"} <= set(changed[0])
    again = await _refresh()
    assert _item(again, "northwind", PLAT)["prices_changed"] == 0, "an unchanged price is not counted"


async def test_a_providers_listing_is_fetched_once_for_all_organisations(setup: World) -> None:
    await _refresh()
    assert setup.listings[PLAT].calls == 1
    assert setup.listings[OWN].calls == 1


async def test_a_provider_that_cannot_be_read_is_skipped(setup: World) -> None:
    from tranibor_api.services import model_refresh

    setup.listings[PLAT].models.append(_model("openrouter/a/three"))
    for fields in ({"enabled": False}, {"test_status": "error"}, {"ciphertext": None}):
        await _set_provider(PLAT, **fields)
        items = await _refresh()
        assert "skipped" in _item(items, "northwind", PLAT), fields
        assert "openrouter/a/three" not in await _rows("northwind"), fields
        assert setup.listings[PLAT].calls == 0
        await _set_provider(PLAT, enabled=True, test_status="ok")
        assert model_refresh  # the module under test stays imported
        await _restore_key()


async def _restore_key() -> None:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.model_providers import set_key

    async with session_scope(orgs="*") as db:
        row = (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == PLAT))).scalar_one()
        set_key(row, KEY_1, "test")
        row.test_status = "ok"


async def test_one_upstream_failure_is_recorded_and_the_others_still_refresh(
    setup: World, caplog: pytest.LogCaptureFixture
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    caplog.set_level(logging.DEBUG)
    setup.listings[PLAT].fail = f"401 for key {KEY_1}"
    setup.listings[OWN].models.append(_model("openrouter/own/two"))
    items = await _refresh()
    failed = [i for i in items if "error" in i]
    assert {(i["organisation"], i["provider"]) for i in failed} == {("northwind", PLAT), ("contoso", PLAT)}
    assert (await _rows("northwind")).get("openrouter/own/two") is not None, "the other provider refreshed"
    assert _item(items, "fabrikam", None)["seen"] == len(MODELS)
    async with session_scope(orgs="*") as db:
        audit = json.dumps(
            [line.payload for line in (await db.execute(select(AuditLog))).scalars()], default=str
        )
    everything = json.dumps(items) + audit + caplog.text
    assert KEY_1 not in everything
    assert setup.listings[PLAT].calls == 1, "a failed listing is not retried for each organisation"


async def test_the_gateway_is_refreshed_only_where_it_was_synced(setup: World) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        db.add(Organization(slug="never", name="Never"))
    items = await _refresh()
    assert not [i for i in items if i["organisation"] == "never"]
    assert _item(items, "fabrikam", None)["seen"] == len(MODELS)


async def test_served_through_is_read_again_before_the_sync_and_stored(setup: World) -> None:
    assert (await _provider(PLAT)).served_through == "direct"
    setup.deployment.models = [GatewayModel(model_name="openrouter/*", litellm_model="openrouter/*")]
    await _refresh()
    assert (await _provider(PLAT)).served_through == "gateway"
    assert (await _provider(OWN)).served_through == "direct", "an organisation's provider is never served so"
    setup.deployment.models = []
    await _refresh()
    assert (await _provider(PLAT)).served_through == "direct"


async def test_the_command_fails_after_trying_everything_when_an_item_failed(
    setup: World, capsys: pytest.CaptureFixture[str]
) -> None:
    from tranibor_api import model_refresh

    assert await model_refresh._main() == 0
    capsys.readouterr()
    setup.listings[PLAT].fail = "boom"
    code = await model_refresh._main()
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert code == 1
    assert lines[-1]["failed"] == 2 and lines[-1]["refreshed"] >= 3
    assert setup.listings[OWN].calls == 2, "the other provider was still tried"


async def test_the_refresh_ignores_the_names_a_gateway_expands_from_a_provider_route(setup: World) -> None:
    """The scheduled refresh goes through the same sync: a gateway that lists `openrouter/<id>` names (its
    expansion of the wildcard) creates, updates and marks missing nothing under the prefix."""
    setup.gateway.models.extend(
        [_model("openrouter/z/priced"), GatewayModel(model_name="openrouter/*", litellm_model="x")]
    )
    for _ in range(2):
        items = await _refresh()
        assert _item(items, "northwind", None)["added"] == 0
        assert _item(items, "northwind", None)["missing"] == 0
    rows = await _rows("northwind")
    assert "openrouter/z/priced" not in rows and "openrouter/*" not in rows
    assert rows["openrouter/a/one"].missing_since is None and rows["openrouter/a/one"].provider_name == PLAT


async def test_a_gateway_listing_only_the_expanded_names_is_read_as_serving_the_provider(
    setup: World,
) -> None:
    setup.deployment.models = [_model("openrouter/x/y")]
    await _set_provider(PLAT, served_through="direct")
    await _refresh()
    assert (await _provider(PLAT)).served_through == "gateway"
