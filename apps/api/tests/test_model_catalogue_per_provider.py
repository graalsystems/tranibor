"""The catalogue is synced per declared provider (S106-05, ADR 0350 §7): one provider's sync never disturbs
another's rows, an entry of a declared provider arrives disabled whatever the mode, and a platform
`openrouter` provider records whether the deployment's gateway serves it."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core import GatewayModel
from tranibor_core.domain import ModelDataHandling

from .conftest import login
from .kits.model_gateway import Scripted, gateway  # noqa: F401 - the fixture
from .kits.model_providers import KEY_1, ORG, PLATFORM, _declare, sealed_key  # noqa: F401 - the fixture

BASE = "/api/v1/orgs/northwind/models"


def _model(name: str, **facts: Any) -> GatewayModel:
    return GatewayModel(model_name=name, litellm_model=name, provider="openrouter", **facts)


class Listing:
    """What a provider's adapter lists, scripted; records that it was closed."""

    capabilities = frozenset({"list_models"})

    def __init__(self, models: list[GatewayModel]) -> None:
        self.models = models
        self.fail: str | None = None
        self.closed = False

    async def list_models(self) -> list[GatewayModel]:
        if self.fail:
            raise RuntimeError(self.fail)
        return list(self.models)

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> dict[str, Listing]:
    """`build_gateway` answers by the provider's name."""
    from tranibor_api.services import model_providers

    listings: dict[str, Listing] = {}
    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: listings[row.name])
    return listings


async def _ready(client: AsyncClient, name: str, path: str = ORG) -> None:
    """Declare an `openrouter` provider with a key and a passing last test."""
    from sqlalchemy import select
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    await _declare(client, path, {"name": name, "kind": "openrouter"})
    assert (await client.put(f"{path}/{name}/key", json={"value": KEY_1})).status_code == 200
    async with session_scope(orgs="*") as db:
        row = (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == name))).scalar_one()
        row.test_status = "ok"


async def _entries(client: AsyncClient) -> dict[str, dict[str, Any]]:
    return {e["model_name"]: e for e in (await client.get(BASE)).json()["entries"]}


async def test_syncing_a_provider_adds_its_models_disabled_even_in_open_mode_and_serves_the_facts(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    providers: dict[str, Listing],
) -> None:
    await client.post(f"{BASE}/sync")  # the deployment's gateway, `open` mode
    await _ready(client, "or-a")
    providers["or-a"] = Listing(
        [
            _model(
                "openrouter/acme/fast",
                vendor="acme",
                description="A fast model.",
                input_modalities=["text", "image"],
                output_modalities=["text"],
                max_output_tokens=4096,
                free=True,
                expires_at=datetime(2027, 1, 2, 3, 4, tzinfo=UTC),
                data_handling=ModelDataHandling(hosting="aggregator"),
            )
        ]
    )
    synced = await client.post(f"{BASE}/sync", json={"provider": "or-a"})
    assert synced.status_code == 200, synced.text
    assert synced.json() == {"added": 1, "missing": 0, "seen": 1, "conflicts": []}
    assert providers["or-a"].closed is True
    entries = await _entries(client)
    fast = entries["openrouter/acme/fast"]
    assert fast["enabled"] is False, "open mode enables the deployment's gateway only"
    assert fast["provider_name"] == "or-a"
    assert fast["gateway"]["vendor"] == "acme" and fast["gateway"]["description"] == "A fast model."
    assert fast["gateway"]["input_modalities"] == ["text", "image"]
    assert fast["gateway"]["output_modalities"] == ["text"]
    assert fast["gateway"]["max_output_tokens"] == 4096 and fast["gateway"]["free"] is True
    assert fast["gateway"]["expires_at"].startswith("2027-01-02T03:04")
    assert fast["gateway"]["data_handling"]["hosting"] == "aggregator"
    assert fast["gateway"]["data_handling"]["assurance"] is None
    assert entries["platform/standard"]["enabled"] is True
    assert entries["platform/standard"]["gateway"]["data_handling"] is None


async def test_one_provider_sync_marks_only_its_own_rows_missing(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    providers: dict[str, Listing],
) -> None:
    await client.post(f"{BASE}/sync")
    await _ready(client, "or-a")
    await _ready(client, "or-b")
    providers["or-a"] = Listing([_model("openrouter/a/one"), _model("openrouter/a/two")])
    providers["or-b"] = Listing([_model("openrouter/b/one")])
    await client.post(f"{BASE}/sync", json={"provider": "or-a"})
    await client.post(f"{BASE}/sync", json={"provider": "or-b"})
    providers["or-a"].models.pop()  # A stops listing `a/two`
    again = await client.post(f"{BASE}/sync", json={"provider": "or-a"})
    assert again.json() == {"added": 0, "missing": 1, "seen": 1, "conflicts": []}
    entries = await _entries(client)
    assert entries["openrouter/a/two"]["missing_since"] is not None
    assert entries["openrouter/a/one"]["missing_since"] is None
    assert entries["openrouter/b/one"]["missing_since"] is None
    assert entries["platform/standard"]["missing_since"] is None
    assert entries["platform/strong"]["missing_since"] is None


async def test_syncing_the_gateway_leaves_a_providers_rows_alone(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    providers: dict[str, Listing],
) -> None:
    await _ready(client, "or-a")
    providers["or-a"] = Listing([_model("openrouter/a/one")])
    await client.post(f"{BASE}/sync", json={"provider": "or-a"})
    first = await client.post(f"{BASE}/sync")
    assert first.json() == {"added": 2, "missing": 0, "seen": 2, "conflicts": []}
    gateway.models.pop()
    assert (await client.post(f"{BASE}/sync")).json()["missing"] == 1
    entries = await _entries(client)
    assert entries["openrouter/a/one"]["missing_since"] is None
    assert entries["platform/strong"]["missing_since"] is not None
    assert entries["platform/standard"]["enabled"] is True, "the gateway's own rule is unchanged"


async def test_a_route_the_gateway_declares_for_a_provider_is_not_a_model(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """`openrouter/*` is how the deployment's gateway serves a provider; an entry of that name, enabled in
    `open` mode, would let a run's key reach every model of the provider."""
    gateway.models.append(GatewayModel(model_name="openrouter/*", litellm_model="openrouter/*"))
    answer = (await client.post(f"{BASE}/sync")).json()
    assert answer["added"] == answer["seen"] == 2
    assert "openrouter/*" not in await _entries(client)


async def test_a_name_held_by_another_provider_or_the_gateway_is_not_taken_over(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    providers: dict[str, Listing],
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog

    await client.post(f"{BASE}/sync")
    await _ready(client, "or-a")
    await _ready(client, "or-b")
    providers["or-a"] = Listing([_model("openrouter/shared", vendor="from-a")])
    await client.post(f"{BASE}/sync", json={"provider": "or-a"})
    providers["or-b"] = Listing(
        [_model("openrouter/shared", vendor="from-b"), _model("platform/standard", vendor="from-b")]
    )
    result = await client.post(f"{BASE}/sync", json={"provider": "or-b"})
    assert result.json() == {
        "added": 0,
        "missing": 0,
        "seen": 0,
        "conflicts": ["openrouter/shared", "platform/standard"],
    }
    entries = await _entries(client)
    assert entries["openrouter/shared"]["provider_name"] == "or-a"
    assert entries["openrouter/shared"]["gateway"]["vendor"] == "from-a"
    assert entries["platform/standard"]["provider_name"] is None
    assert entries["platform/standard"]["gateway"]["vendor"] is None
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        payloads = [
            r.payload
            for r in (await db.execute(select(AuditLog).where(AuditLog.action == "models.catalogue.sync")))
            .scalars()
            .all()
        ]
    last = payloads[-1]
    assert last["provider"] == "or-b"
    assert sorted(last["conflicts"]) == ["openrouter/shared", "platform/standard"]


async def test_the_sync_of_a_provider_is_refused_when_it_cannot_be_read(
    client: AsyncClient, admin: str, providers: dict[str, Listing]
) -> None:
    assert (await client.post(f"{BASE}/sync", json={"provider": "ghost"})).status_code == 404
    await _declare(client, ORG, {"name": "no-key", "kind": "openrouter"})
    nokey = await client.post(f"{BASE}/sync", json={"provider": "no-key"})
    assert nokey.status_code == 409 and "`no-key`" in nokey.text and "has no key" in nokey.text
    await _ready(client, "off")
    await client.patch(f"{ORG}/off", json={"enabled": False})
    off = await client.post(f"{BASE}/sync", json={"provider": "off"})
    assert off.status_code == 409 and "`off`" in off.text and "is disabled" in off.text
    await _ready(client, "bad")
    providers["bad"] = Listing([])
    providers["bad"].fail = f"401 for key {KEY_1}"
    from sqlalchemy import select
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        row = (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == "bad"))).scalar_one()
        row.test_status = "error"
    failed = await client.post(f"{BASE}/sync", json={"provider": "bad"})
    assert failed.status_code == 409 and "`bad`" in failed.text and "failed its last test" in failed.text
    async with session_scope(orgs="*") as db:
        row = (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == "bad"))).scalar_one()
        row.test_status = "ok"
    upstream = await client.post(f"{BASE}/sync", json={"provider": "bad"})
    assert upstream.status_code == 502 and KEY_1 not in upstream.text
    assert providers["bad"].closed is True


async def test_a_plain_member_cannot_sync_a_provider(client: AsyncClient, admin: str) -> None:
    await client.post("/api/v1/orgs/northwind/members", json={"email": "dev@northwind.dev", "role": "member"})
    await login(client, "dev@northwind.dev")
    assert (await client.post(f"{BASE}/sync", json={"provider": "or-a"})).status_code == 403


def test_served_through_is_decided_by_what_the_gateway_lists_under_the_prefix() -> None:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.services.model_providers import served_through_of

    platform = ModelProviderRow(name="or", kind="openrouter", org_id=None)
    organisation = ModelProviderRow(name="or", kind="openrouter", org_id="an-org")
    litellm = ModelProviderRow(name="ll", kind="litellm", org_id=None)
    wildcard = ["platform/standard", "openrouter/*"]
    expanded = ["platform/standard", "openrouter/acme/fast", "openrouter/other/slow"]  # a real gateway
    assert served_through_of(platform, wildcard) == "gateway"
    assert served_through_of(platform, expanded) == "gateway"
    assert served_through_of(platform, ["openrouter/acme/fast"]) == "gateway"
    assert served_through_of(platform, ["platform/standard", "openrouter-zdr/acme/fast"]) == "direct"
    assert served_through_of(platform, ["platform/standard", "openrouterx/a", "openrouter"]) == "direct"
    assert served_through_of(platform, ["openrouter/"]) == "direct"
    assert served_through_of(platform, ["platform/standard"]) == "direct"
    assert served_through_of(platform, []) == "direct"
    assert served_through_of(organisation, expanded) == "direct"
    assert served_through_of(litellm, [*expanded, "litellm/*", "litellm/a"]) == "direct"


def test_the_adapters_naming_and_the_route_prefixes_agree() -> None:
    from tranibor_adapters.gateway.openrouter import ROUTE_PREFIX
    from tranibor_core.provider_routes import all_route_prefixes, is_under_route_prefix, route_prefixes

    assert route_prefixes("openrouter") == (ROUTE_PREFIX,) and ROUTE_PREFIX == "openrouter"
    assert route_prefixes("litellm") == route_prefixes("direct") == route_prefixes("nothing") == ()
    assert all_route_prefixes() == {"openrouter"}
    assert is_under_route_prefix("openrouter/a/b") and is_under_route_prefix("openrouter/*")
    assert not is_under_route_prefix("platform/standard") and not is_under_route_prefix("openrouter")
    assert not is_under_route_prefix("openrouterx/a")


async def test_the_adapter_names_every_model_under_a_route_prefix() -> None:
    import httpx
    from tranibor_adapters.gateway.openrouter import OpenRouterGateway
    from tranibor_core.provider_routes import is_under_route_prefix

    def answer(request: httpx.Request) -> httpx.Response:
        item = {"id": "acme/fast", "pricing": {"prompt": "0.000001", "completion": "0.000002"}}
        return httpx.Response(200, json={"data": [item]})

    adapter = OpenRouterGateway(
        "a-key",  # gitleaks:allow
        client=httpx.AsyncClient(transport=httpx.MockTransport(answer)),
    )
    names = [m.model_name for m in await adapter.list_models()]
    await adapter.aclose()
    assert names == ["openrouter/acme/fast"] and all(is_under_route_prefix(n) for n in names)


class Probe:
    capabilities = frozenset({"list_models"})

    def __init__(self, account: dict[str, Any] | Exception) -> None:
        self._account = account

    async def test(self) -> dict[str, Any]:
        return {"ok": True, "models": 1}

    async def account(self) -> dict[str, Any]:
        if isinstance(self._account, Exception):
            raise self._account
        return self._account


async def test_a_test_records_how_the_provider_is_served_and_its_account(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import model_providers

    deployment = Listing([_model("platform/standard"), _model("openrouter/*")])
    probe = Probe(
        {
            "free_tier": True,
            "free_requests_per_day": 50,
            "training_allowed_free": None,
            "training_allowed_paid": False,
            "secret": KEY_1,
        }
    )
    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: probe)
    monkeypatch.setattr(model_providers, "deployment_gateway", lambda: deployment)
    await _declare(client, PLATFORM, {"name": "platform-or", "kind": "openrouter"})
    await client.put(f"{PLATFORM}/platform-or/key", json={"value": KEY_1})
    assert (await client.get(f"{PLATFORM}/platform-or")).json()["served_through"] == "direct"
    tested = await client.post(f"{PLATFORM}/platform-or/test")
    assert tested.json()["ok"] is True
    shown = (await client.get(f"{PLATFORM}/platform-or")).json()
    assert shown["served_through"] == "gateway"
    assert shown["account"] == {
        "free_tier": True,
        "free_requests_per_day": 50,
        "training_allowed_free": None,
        "training_allowed_paid": False,
    }
    assert (await client.get(f"{ORG}/platform-or")).json()["served_through"] == "gateway"
    deployment.models = [_model("platform/standard")]
    await client.post(f"{PLATFORM}/platform-or/test")
    assert (await client.get(f"{PLATFORM}/platform-or")).json()["served_through"] == "direct"
    deployment.fail = f"boom {KEY_1}"
    await client.post(f"{PLATFORM}/platform-or/test")
    assert (await client.get(f"{PLATFORM}/platform-or")).json()["served_through"] == "direct"
    probe._account = RuntimeError(f"401 {KEY_1}")
    failing = await client.post(f"{PLATFORM}/platform-or/test")
    assert failing.json()["ok"] is True, "an account that cannot be read never fails the test"
    texts = [tested.text, json.dumps(shown), failing.text, (await client.get(PLATFORM)).text]
    async with session_scope(orgs="*") as db:
        texts.append(
            json.dumps([r.payload for r in (await db.execute(select(AuditLog))).scalars()], default=str)
        )
    assert all(KEY_1 not in text for text in texts)


async def test_an_organisation_provider_is_always_direct_and_a_provider_without_account_has_none(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import model_providers

    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: Probe(RuntimeError("no")))
    monkeypatch.setattr(model_providers, "deployment_gateway", lambda: Listing([_model("openrouter/*")]))
    await _declare(client, ORG, {"name": "mine", "kind": "openrouter"})
    await client.put(f"{ORG}/mine/key", json={"value": KEY_1})
    await client.post(f"{ORG}/mine/test")
    shown = (await client.get(f"{ORG}/mine")).json()
    assert shown["served_through"] == "direct" and shown["account"] is None


async def test_a_test_reads_a_gateway_that_lists_only_the_expanded_names_as_serving_the_provider(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import model_providers

    expanded = Listing([_model("platform/standard"), _model("openrouter/acme/fast")])
    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: Probe({}))
    monkeypatch.setattr(model_providers, "deployment_gateway", lambda: expanded)
    await _declare(client, PLATFORM, {"name": "platform-or", "kind": "openrouter"})
    await client.put(f"{PLATFORM}/platform-or/key", json={"value": KEY_1})
    assert (await client.post(f"{PLATFORM}/platform-or/test")).json()["ok"] is True
    assert (await client.get(f"{PLATFORM}/platform-or")).json()["served_through"] == "gateway"


@pytest.mark.parametrize("mode", ["open", "curated"])
async def test_the_gateway_sync_ignores_every_name_under_a_provider_route(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    providers: dict[str, Listing],
    mode: str,
) -> None:
    """A real gateway expands `openrouter/*` into the names of its own price map: neither the provider's
    catalogue nor its prices. They are not entries, whatever the mode, and nothing is marked missing."""
    if mode == "curated":
        assert (await client.put(f"{BASE}/settings", json={"mode": "curated"})).status_code == 200
    gateway.models[:] = [
        _model("platform/standard"),
        _model("openrouter/a/b"),
        _model("openrouter/*"),
    ]
    first = (await client.post(f"{BASE}/sync")).json()
    assert (first["added"], first["seen"], first["missing"]) == (1, 1, 0)
    assert set(await _entries(client)) == {"platform/standard"}
    assert (await client.post(f"{BASE}/sync")).json() == {
        "added": 0,
        "missing": 0,
        "seen": 1,
        "conflicts": [],
    }
    assert set(await _entries(client)) == {"platform/standard"}
    # the provider's own sync then creates its models, disabled
    await _ready(client, "or-a")
    providers["or-a"] = Listing([_model("openrouter/a/b")])
    assert (await client.post(f"{BASE}/sync", json={"provider": "or-a"})).json()["added"] == 1
    entries = await _entries(client)
    assert entries["openrouter/a/b"]["enabled"] is False
    assert entries["openrouter/a/b"]["provider_name"] == "or-a"
    # and the gateway sync neither takes it back nor marks it missing
    assert (await client.post(f"{BASE}/sync")).json()["missing"] == 0
    assert (await _entries(client))["openrouter/a/b"]["missing_since"] is None


async def test_a_row_the_gateway_sync_made_under_a_route_prefix_is_left_alone_and_reported(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    providers: dict[str, Listing],
) -> None:
    """An organisation that synced before this fix may own `openrouter/<id>` with no provider. Nothing is
    deleted or marked missing, and a provider's sync reports the name as a conflict, as for any name another
    source holds."""
    from sqlalchemy import select
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    await client.post(f"{BASE}/sync")
    async with session_scope(orgs="*") as db:
        org = (await db.execute(select(Organization).where(Organization.slug == "northwind"))).scalar_one()
        db.add(
            ModelCatalogueRow(
                org_id=org.id, model_name="openrouter/a/b", display_name="openrouter/a/b", source="gateway",
                enabled=True, allowed_roles=[], usages=["agent"], gateway_facts={}, notes="", updated_by="x",
            )
        )  # fmt: skip
    assert (await client.post(f"{BASE}/sync")).json()["missing"] == 0
    assert (await _entries(client))["openrouter/a/b"]["missing_since"] is None
    await _ready(client, "or-a")
    providers["or-a"] = Listing([_model("openrouter/a/b")])
    answer = (await client.post(f"{BASE}/sync", json={"provider": "or-a"})).json()
    assert answer["conflicts"] == ["openrouter/a/b"] and answer["added"] == 0
    kept = (await _entries(client))["openrouter/a/b"]
    assert kept["provider_name"] is None and kept["enabled"] is True
