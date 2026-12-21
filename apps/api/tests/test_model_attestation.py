"""An administrator attests what a model does with data, and tags it (S106-07, ADR 0350, ADR 0351).

The catalogue serves the effective facts (the provider's declaration under the administrator's override), the
tags, and the data classes the organisation's rules admit each model for. Nothing enforces them yet.
"""

from __future__ import annotations

import pathlib
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import create_engine, inspect, select
from tranibor_core import GatewayModel
from tranibor_core.data_classes import DEFAULT_RULES
from tranibor_core.domain import ModelDataHandling

from .conftest import login
from .kits.model_gateway import Scripted, gateway  # noqa: F401 - the fixture

BASE = "/api/v1/orgs/northwind/models"
POLICY = "/api/v1/orgs/northwind/data-policy"
REVISION = "c7e2a95d4b18"
PARENT = "b4d27c9e1a63"


def _row(**changes: Any) -> Any:
    from tranibor_api.db.models import ModelCatalogueRow

    fields: dict[str, Any] = {
        "model_name": "acme/fast",
        "provider_name": None,
        "gateway_facts": {},
        "tags": [],
        "data_handling_override": None,
    }
    return ModelCatalogueRow(**{**fields, **changes})


async def _entry(client: AsyncClient, name: str = "acme/fast", **body: Any) -> dict[str, Any]:
    created = await client.post(BASE, json={"model_name": name, **body})
    assert created.status_code == 201, created.text
    return created.json()  # type: ignore[no-any-return]


async def _entries(client: AsyncClient) -> dict[str, dict[str, Any]]:
    return {e["model_name"]: e for e in (await client.get(BASE)).json()["entries"]}


# --- the migration -----------------------------------------------------------------------------------------


@pytest.fixture
def migrated(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    file = tmp_path / "attestation.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{file}")
    from tranibor_api.config import reset_settings_cache

    reset_settings_cache()
    yield f"sqlite:///{file}"
    reset_settings_cache()


def _columns(url: str) -> dict[str, Any]:
    engine = create_engine(url)
    try:
        return {c["name"]: c for c in inspect(engine).get_columns("model_catalogue")}
    finally:
        engine.dispose()


def test_the_migration_is_the_one_head_and_adds_the_two_columns_and_removes_them(migrated: str) -> None:
    from alembic import command
    from alembic.script import ScriptDirectory
    from tranibor_api.migrate import configuration

    config = configuration(with_extensions=False)
    # S106-21 added `d5a81f3c9e27` on top of this revision: it is the one head now.
    assert ScriptDirectory.from_config(config).get_heads() == ["d5a81f3c9e27"]
    assert ScriptDirectory.from_config(config).get_revision("d5a81f3c9e27").down_revision == REVISION  # type: ignore[union-attr]
    assert ScriptDirectory.from_config(config).get_revision(REVISION).down_revision == PARENT  # type: ignore[union-attr]
    command.upgrade(config, "head")
    columns = _columns(migrated)
    assert columns["tags"]["nullable"] is False and columns["data_handling_override"]["nullable"] is True
    command.downgrade(config, PARENT)
    assert "tags" not in _columns(migrated) and "data_handling_override" not in _columns(migrated)


# --- writing -----------------------------------------------------------------------------------------------


async def test_tags_are_deduplicated_sorted_and_replaced(client: AsyncClient, admin: str) -> None:
    entry = await _entry(client)
    assert entry["tags"] == []
    patched = await client.patch(
        f"{BASE}/{entry['id']}", json={"tags": ["onpremise", "eu", "onpremise", "a-1"]}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["tags"] == ["a-1", "eu", "onpremise"]
    assert (await _entries(client))["acme/fast"]["tags"] == ["a-1", "eu", "onpremise"]
    cleared = await client.patch(f"{BASE}/{entry['id']}", json={"tags": []})
    assert cleared.json()["tags"] == []


@pytest.mark.parametrize("label", ["Upper", "-lead", "has space", "x" * 33, "", "under_score"])
async def test_a_tag_that_is_not_a_label_is_refused_by_name(
    client: AsyncClient, admin: str, label: str
) -> None:
    entry = await _entry(client)
    refused = await client.patch(f"{BASE}/{entry['id']}", json={"tags": ["fine", label]})
    assert refused.status_code == 422
    assert f"`{label}`" in refused.text
    assert (await _entries(client))["acme/fast"]["tags"] == []


async def test_more_than_sixteen_tags_are_refused(client: AsyncClient, admin: str) -> None:
    entry = await _entry(client)
    many = [f"t{i}" for i in range(17)]
    assert (await client.patch(f"{BASE}/{entry['id']}", json={"tags": many})).status_code == 422
    assert (await client.patch(f"{BASE}/{entry['id']}", json={"tags": many[:16]})).status_code == 200


FACTS = {
    "retention_days": 30,
    "training_use": False,
    "hosting": "vendor",
    "region": "eu-west",
    "assurance": "contract",
    "terms_ref": "https://acme.test/terms",
}


async def test_each_fact_of_the_override_is_stored_and_served(client: AsyncClient, admin: str) -> None:
    entry = await _entry(client)
    patched = await client.patch(f"{BASE}/{entry['id']}", json={"data_handling_override": FACTS})
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["data_handling_override"] == FACTS
    assert body["data_handling"] == FACTS
    assert body["data_handling_set_by"] == "administrator"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("retention_days", -1),
        ("retention_days", "3"),
        ("retention_days", True),
        ("training_use", "no"),
        ("hosting", "cloud"),
        ("assurance", "promised"),
        ("region", ""),
        ("region", "r" * 33),
        ("terms_ref", "  "),
        ("terms_ref", "t" * 501),
        ("colour", "red"),
    ],
)
async def test_a_bad_fact_is_refused_by_its_key(
    client: AsyncClient, admin: str, key: str, value: Any
) -> None:
    entry = await _entry(client)
    refused = await client.patch(f"{BASE}/{entry['id']}", json={"data_handling_override": {key: value}})
    assert refused.status_code == 422, refused.text
    assert key in refused.text
    assert (await _entries(client))["acme/fast"]["data_handling_override"] is None


async def test_a_fact_set_to_null_is_not_attested_and_clearing_removes_the_override(
    client: AsyncClient, admin: str
) -> None:
    entry = await _entry(client)
    patched = await client.patch(
        f"{BASE}/{entry['id']}", json={"data_handling_override": {"retention_days": 0, "region": None}}
    )
    assert patched.json()["data_handling_override"] == {
        "retention_days": 0,
        "training_use": None,
        "hosting": None,
        "region": None,
        "assurance": None,
        "terms_ref": None,
    }
    only_nulls = await client.patch(
        f"{BASE}/{entry['id']}", json={"data_handling_override": {"region": None}}
    )
    assert only_nulls.json()["data_handling_override"] is None
    assert only_nulls.json()["data_handling_set_by"] is None
    await client.patch(f"{BASE}/{entry['id']}", json={"data_handling_override": {"hosting": "vendor"}})
    cleared = await client.patch(f"{BASE}/{entry['id']}", json={"clear_data_handling_override": True})
    assert cleared.status_code == 200
    assert cleared.json()["data_handling_override"] is None and cleared.json()["data_handling"] is None


async def test_clearing_and_setting_in_one_patch_is_refused(client: AsyncClient, admin: str) -> None:
    entry = await _entry(client)
    both = await client.patch(
        f"{BASE}/{entry['id']}",
        json={"data_handling_override": {"hosting": "vendor"}, "clear_data_handling_override": True},
    )
    assert both.status_code == 422


async def test_a_plain_member_may_read_but_not_attest_or_tag(client: AsyncClient, admin: str) -> None:
    entry = await _entry(client)
    await login(client, "po@northwind.dev")
    assert (await client.get(BASE)).status_code == 200
    assert (await client.patch(f"{BASE}/{entry['id']}", json={"tags": ["eu"]})).status_code == 403
    attest = {"data_handling_override": {"hosting": "vendor"}}
    assert (await client.patch(f"{BASE}/{entry['id']}", json=attest)).status_code == 403


async def _attested() -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as db:
        rows = (
            (await db.execute(select(AuditLog).where(AuditLog.action == "model.catalogue.attested")))
            .scalars()
            .all()
        )
        return [dict(r.payload) for r in rows]


async def test_the_audit_names_the_entry_the_facts_and_tags_before_and_after_and_only_on_a_change(
    client: AsyncClient, admin: str
) -> None:
    entry = await _entry(client)
    await client.patch(f"{BASE}/{entry['id']}", json={"enabled": False, "notes": "untouched"})
    assert await _attested() == [], "a patch that attests nothing writes no attestation event"
    await client.patch(
        f"{BASE}/{entry['id']}", json={"tags": ["eu"], "data_handling_override": {"retention_days": 0}}
    )
    await client.patch(
        f"{BASE}/{entry['id']}", json={"tags": ["eu"], "data_handling_override": {"retention_days": 0}}
    )
    await client.patch(f"{BASE}/{entry['id']}", json={"data_handling_override": {"hosting": "vendor"}})
    events = await _attested()
    assert len(events) == 2, "the identical second patch changed nothing"
    first, second = events
    assert first["model"] == "acme/fast" and first["by"] == "admin@northwind.dev"
    assert first["facts_before"] is None and first["facts_after"] == {"retention_days": 0}
    assert first["tags_before"] == [] and first["tags_after"] == ["eu"]
    assert second["facts_before"] == {"retention_days": 0} and second["facts_after"] == {"hosting": "vendor"}
    assert second["tags_before"] == ["eu"] and second["tags_after"] == ["eu"]


# --- the effective facts -----------------------------------------------------------------------------------


def test_the_provider_alone_stands_behind_what_it_declared() -> None:
    from tranibor_api.services.model_catalogue import effective_data_handling

    row = _row(gateway_facts={"data_handling": {"hosting": "aggregator", "retention_days": None}})
    assert effective_data_handling(row) == ({"hosting": "aggregator"}, "provider")


def test_the_administrator_alone_stands_behind_what_it_attested() -> None:
    from tranibor_api.services.model_catalogue import effective_data_handling

    row = _row(gateway_facts={"data_handling": None}, data_handling_override={"retention_days": 0})
    assert effective_data_handling(row) == ({"retention_days": 0}, "administrator")


def test_the_override_wins_key_by_key_and_the_providers_other_keys_remain() -> None:
    from tranibor_api.services.model_catalogue import effective_data_handling

    row = _row(
        gateway_facts={"data_handling": {"hosting": "aggregator", "region": "us", "retention_days": 30}},
        data_handling_override={"retention_days": 0, "assurance": "contract"},
    )
    assert effective_data_handling(row) == (
        {"hosting": "aggregator", "region": "us", "retention_days": 0, "assurance": "contract"},
        "administrator",
    )


def test_nobody_declared_nothing() -> None:
    from tranibor_api.services.model_catalogue import effective_data_handling

    assert effective_data_handling(_row()) == (None, None)
    assert effective_data_handling(_row(gateway_facts={"data_handling": {}})) == (None, None)


def test_model_facts_read_the_name_the_vendor_the_provider_the_tags_and_the_effective_facts() -> None:
    from tranibor_api.services.model_catalogue import model_facts
    from tranibor_core.data_classes import ModelFacts

    row = _row(
        provider_name="or-a",
        tags=["eu", "onpremise"],
        gateway_facts={"vendor": "acme", "data_handling": {"hosting": "aggregator", "region": "us"}},
        data_handling_override={"region": "eu", "training_use": False},
    )
    assert model_facts(row) == ModelFacts(
        model_name="acme/fast",
        vendor="acme",
        provider_name="or-a",
        tags=("eu", "onpremise"),
        hosting="aggregator",
        region="eu",
        training_use=False,
    )
    assert model_facts(_row(gateway_facts={"vendor": ""})).vendor is None
    assert model_facts(_row()).retention_days is None


def test_allowed_classes_of_applies_the_policy_rules() -> None:
    from tranibor_api.services.model_catalogue import allowed_classes_of

    rules = {k: [dict(a) for a in v] for k, v in DEFAULT_RULES.items()}
    assert allowed_classes_of(_row(), {"rules": rules}) == ["public"]
    rules["internal"] = [{"tag": "onpremise"}]
    assert allowed_classes_of(_row(tags=["onpremise"]), {"rules": rules}) == ["public", "internal"]


# --- the classes the catalogue serves ---------------------------------------------------------------------


async def test_the_catalogue_serves_the_classes_each_entry_may_see_under_the_default_rules(
    client: AsyncClient, admin: str
) -> None:
    bare = await _entry(client, "bare")
    full = await _entry(client, "full")
    zero = await _entry(client, "zero")
    assert bare["allowed_classes"] == ["public"]
    await client.patch(
        f"{BASE}/{full['id']}",
        json={"data_handling_override": {"retention_days": 0, "assurance": "contract", "hosting": "vendor"}},
    )
    await client.patch(f"{BASE}/{zero['id']}", json={"data_handling_override": {"retention_days": 0}})
    entries = await _entries(client)
    assert entries["bare"]["allowed_classes"] == ["public"]
    assert entries["full"]["allowed_classes"] == ["public", "internal", "secret"]
    assert entries["zero"]["allowed_classes"] == ["public", "internal"]


async def test_a_tag_a_rule_names_admits_the_model_and_the_mode_does_not_change_what_is_served(
    client: AsyncClient, admin: str
) -> None:
    entry = await _entry(client, "local-llama")
    await client.patch(f"{BASE}/{entry['id']}", json={"tags": ["onpremise"]})
    assert (await _entries(client))["local-llama"]["allowed_classes"] == ["public"]
    rules = {k: [dict(a) for a in v] for k, v in DEFAULT_RULES.items()}
    rules["internal"] = [{"tag": "onpremise"}]
    for mode in ("off", "enforce"):
        put = await client.put(POLICY, json={"mode": mode, "default_class": "internal", "rules": rules})
        assert put.status_code == 200, put.text
        assert (await _entries(client))["local-llama"]["allowed_classes"] == ["public", "internal"]


async def test_the_providers_declaration_counts_until_the_administrator_overrides_it(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models = [
        GatewayModel(
            model_name="acme/declared",
            litellm_model="acme/declared",
            provider="acme",
            vendor="acme",
            data_handling=ModelDataHandling(hosting="vendor", retention_days=0, assurance="declared"),
        )
    ]
    await client.post(f"{BASE}/sync")
    declared = (await _entries(client))["acme/declared"]
    assert declared["data_handling_set_by"] == "provider"
    assert declared["data_handling"]["retention_days"] == 0
    assert declared["data_handling_override"] is None
    assert declared["allowed_classes"] == ["public", "internal"]
    patched = await client.patch(
        f"{BASE}/{declared['id']}", json={"data_handling_override": {"assurance": "contract"}}
    )
    body = patched.json()
    assert body["data_handling_set_by"] == "administrator"
    assert body["data_handling"]["hosting"] == "vendor", "the provider's other facts remain"
    assert body["allowed_classes"] == ["public", "internal", "secret"]


async def test_a_sync_after_an_attestation_keeps_the_override_and_the_tags(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models = [
        GatewayModel(
            model_name="acme/kept",
            litellm_model="acme/kept",
            provider="acme",
            data_handling=ModelDataHandling(hosting="vendor"),
        )
    ]
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["acme/kept"]
    await client.patch(
        f"{BASE}/{entry['id']}", json={"tags": ["eu"], "data_handling_override": {"retention_days": 0}}
    )
    gateway.models = [
        GatewayModel(
            model_name="acme/kept",
            litellm_model="acme/kept",
            provider="acme",
            data_handling=ModelDataHandling(hosting="aggregator", retention_days=90),
        )
    ]
    assert (await client.post(f"{BASE}/sync")).status_code == 200
    after = (await _entries(client))["acme/kept"]
    assert after["tags"] == ["eu"]
    assert after["data_handling_override"]["retention_days"] == 0
    assert after["data_handling"]["retention_days"] == 0, "the attestation wins over the refreshed fact"
    assert after["data_handling"]["hosting"] == "aggregator", "the provider's refresh is read"
