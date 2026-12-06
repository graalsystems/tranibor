"""Model providers declared in the console (S91-17, ADR 0258).

Several per organisation, the platform's seen by every organisation, a key typed once, sealed and never
given back: not by an answer, not by the audit log, not by a test's error.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

import pytest
from httpx import AsyncClient

KEY_1 = "sk-or-v1-AAAA-1111-secret"
KEY_2 = "sk-or-v1-BBBB-2222-secret"
ORG = "/api/v1/orgs/northwind/providers"
PLATFORM = "/api/v1/platform/providers"


@pytest.fixture(autouse=True)
def sealed_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_core.redaction import forget_secrets

    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", f"k1:{base64.b64encode(os.urandom(32)).decode()}")
    forget_secrets()


def _litellm(name: str, url: str = "https://llm.northwind.test") -> dict[str, Any]:
    return {"name": name, "kind": "litellm", "base_url": url}


async def _declare(client: AsyncClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(path, json=body)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_an_organisation_declares_several_providers(client: AsyncClient, admin: str) -> None:
    await _declare(client, ORG, _litellm("gateway-eu"))
    await _declare(client, ORG, {"name": "openrouter", "kind": "openrouter"})
    page = (await client.get(ORG)).json()
    assert [p["name"] for p in page["items"]] == ["gateway-eu", "openrouter"]
    assert {p["level"] for p in page["items"]} == {"organisation"}
    openrouter = (await client.get(f"{ORG}/openrouter")).json()
    assert openrouter["status"] == "no_key"
    assert openrouter["egress_host"] == "openrouter.ai"
    assert openrouter["key"] == {"set": False, "set_at": None, "set_by": None}


async def test_a_declaration_is_checked(client: AsyncClient, admin: str) -> None:
    assert (await client.post(ORG, json={"name": "x-1", "kind": "litellm"})).status_code == 422
    assert (
        await client.post(ORG, json={"name": "or", "kind": "openrouter", "base_url": "https://a.b"})
    ).status_code == 422
    assert (
        await client.post(ORG, json={"name": "u", "kind": "litellm", "base_url": "ftp://a.b"})
    ).status_code == 422
    credentials = {"name": "cred", "kind": "litellm", "base_url": "https://user:pw@a.b"}
    assert (await client.post(ORG, json=credentials)).status_code == 422


async def test_a_name_is_taken_across_the_levels(client: AsyncClient, admin: str) -> None:
    await _declare(client, PLATFORM, {"name": "shared-or", "kind": "openrouter"})
    again = await client.post(ORG, json={"name": "shared-or", "kind": "openrouter"})
    assert again.status_code == 409
    assert again.json()["code"] == "provider_name_taken"
    await _declare(client, ORG, _litellm("mine"))
    twice = await client.post(ORG, json=_litellm("mine"))
    assert twice.status_code == 409 and twice.json()["code"] == "provider_name_taken"


async def test_a_platform_provider_is_seen_by_every_organisation(
    client: AsyncClient, admin: str, two_organisations: dict[str, Any]
) -> None:
    await _declare(client, PLATFORM, {"name": "platform-or", "kind": "openrouter"})
    for org in ("northwind", "subsidiary"):
        seen = (await client.get(f"/api/v1/orgs/{org}/providers")).json()["items"]
        assert [(p["name"], p["level"]) for p in seen] == [("platform-or", "platform")]
    # An organisation's administrator changes its own, never the platform's.
    refused = await client.patch(f"{ORG}/platform-or", json={"enabled": False})
    assert refused.status_code == 404
    assert (await client.delete(f"{ORG}/platform-or")).status_code == 404


async def test_a_platform_providers_address_is_for_the_platform_administrator(
    client: AsyncClient, admin: str
) -> None:
    await _declare(client, PLATFORM, _litellm("platform-llm", "https://llm.platform.test"))
    assert (await client.get(f"{PLATFORM}/platform-llm")).json()["base_url"] == "https://llm.platform.test"
    seen = (await client.get(f"{ORG}/platform-llm")).json()
    assert seen["base_url"] is None


async def test_the_key_is_typed_once_sealed_and_never_returned(client: AsyncClient, admin: str) -> None:
    await _declare(client, ORG, {"name": "openrouter", "kind": "openrouter"})
    typed = await client.put(f"{ORG}/openrouter/key", json={"value": KEY_1})
    assert typed.status_code == 200, typed.text
    assert typed.json()["key"]["set"] is True and typed.json()["status"] == "untested"
    assert typed.json()["key"]["set_by"] == admin
    answers = [typed.text, (await client.get(f"{ORG}/openrouter")).text, (await client.get(ORG)).text]
    assert all(KEY_1 not in text for text in answers)

    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, ModelProviderRow
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.model_providers import open_key

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(ModelProviderRow))).scalar_one()
        assert KEY_1.encode() not in (row.ciphertext or b"")
        assert open_key(row) == KEY_1
        audit = json.dumps(
            [(r.action, r.payload) for r in (await session.execute(select(AuditLog))).scalars()], default=str
        )
    assert KEY_1 not in audit and "model.provider.key.set" in audit

    await client.put(f"{ORG}/openrouter/key", json={"value": KEY_2})
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(ModelProviderRow))).scalar_one()
        assert open_key(row) == KEY_2 and row.key_version == 2

    cleared = await client.delete(f"{ORG}/openrouter/key")
    assert cleared.json()["key"]["set"] is False and cleared.json()["status"] == "no_key"


async def test_the_key_is_refused_when_the_deployment_has_none(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _declare(client, ORG, {"name": "openrouter", "kind": "openrouter"})
    monkeypatch.delenv("TRANIBOR_SECRETS_KEKS")
    refused = await client.put(f"{ORG}/openrouter/key", json={"value": KEY_1})
    assert refused.status_code == 409 and KEY_1 not in refused.text


async def test_a_test_reads_the_provider_and_never_leaks_the_key(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import model_providers

    class Gateway:
        capabilities = frozenset({"list_models"})

        def __init__(self, fail: bool) -> None:
            self.fail = fail

        async def test(self) -> dict[str, Any]:
            if self.fail:
                raise RuntimeError(f"401 for key {KEY_1}")
            return {"ok": True, "models": 3}

    fail = {"on": False}
    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: Gateway(fail["on"]))
    await _declare(client, ORG, _litellm("gateway-eu"))
    assert (await client.post(f"{ORG}/gateway-eu/test")).json()["error"] == "no key is set"
    await client.put(f"{ORG}/gateway-eu/key", json={"value": KEY_1})
    ok = (await client.post(f"{ORG}/gateway-eu/test")).json()
    assert ok["ok"] is True and ok["model_count"] == 3
    assert (await client.get(f"{ORG}/gateway-eu")).json()["status"] == "ok"
    fail["on"] = True
    bad = await client.post(f"{ORG}/gateway-eu/test")
    assert bad.json()["ok"] is False and KEY_1 not in bad.text
    shown = (await client.get(f"{ORG}/gateway-eu")).json()
    assert shown["status"] == "error" and KEY_1 not in json.dumps(shown)


async def test_disabling_and_deleting(client: AsyncClient, admin: str) -> None:
    await _declare(client, ORG, _litellm("gateway-eu"))
    await client.put(f"{ORG}/gateway-eu/key", json={"value": KEY_1})
    off = await client.patch(f"{ORG}/gateway-eu", json={"enabled": False})
    assert off.json()["status"] == "disabled"
    assert (await client.delete(f"{ORG}/gateway-eu")).status_code == 204
    assert (await client.get(f"{ORG}/gateway-eu")).status_code == 404


async def test_direct_is_refused_in_production(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "env", "prod")
    refused = await client.post(ORG, json={"name": "raw", "kind": "direct", "base_url": "https://api.v.test"})
    assert refused.status_code == 409 and refused.json()["code"] == "direct_refused"


async def test_only_an_administrator_declares(client: AsyncClient, admin: str) -> None:
    from .conftest import login

    await client.post("/api/v1/orgs/northwind/members", json={"email": "dev@northwind.dev", "role": "member"})
    await login(client, "dev@northwind.dev")
    assert (await client.post(ORG, json=_litellm("nope"))).status_code == 403
    assert (await client.post(PLATFORM, json=_litellm("nope"))).status_code == 403


async def test_an_openrouter_provider_is_tested_through_its_own_adapter(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The adapter is replayed by the unit tests in packages/adapters; here, that the route builds it."""
    from tranibor_api.services import model_providers

    built: list[str] = []

    class Gateway:
        capabilities = frozenset({"list_models", "virtual_keys", "pricing"})

        async def test(self) -> dict[str, object]:
            return {"ok": True, "models": 2, "can_mint": True}

    def build(row: object, key: str) -> Gateway:
        built.append(getattr(row, "kind", ""))
        return Gateway()

    monkeypatch.setattr(model_providers, "build_gateway", build)
    await _declare(client, ORG, {"name": "openrouter", "kind": "openrouter"})
    await client.put(f"{ORG}/openrouter/key", json={"value": KEY_1})
    result = (await client.post(f"{ORG}/openrouter/test")).json()
    assert built == ["openrouter"] and result["ok"] is True
    assert result["capabilities"] == ["list_models", "pricing", "virtual_keys"]


def test_the_openrouter_kind_builds_the_openrouter_adapter() -> None:
    from tranibor_adapters.gateway.openrouter import OpenRouterGateway
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.services import model_providers

    row = ModelProviderRow(name="or", kind="openrouter", base_url=None)
    assert isinstance(model_providers.build_gateway(row, KEY_1), OpenRouterGateway)


CATALOGUE = "/api/v1/orgs/northwind/models"


async def _serve(client: AsyncClient, model: str, provider: str) -> None:
    added = await client.post(CATALOGUE, json={"model_name": model, "provider_name": provider})
    assert added.status_code == 201, added.text
    assert added.json()["provider_name"] == provider


async def test_a_provider_that_serves_models_cannot_be_deleted(client: AsyncClient, admin: str) -> None:
    await _declare(client, ORG, _litellm("gateway-eu"))
    assert (await client.get(f"{ORG}/gateway-eu")).json()["model_count"] == 0
    await _serve(client, "gpt-x", "gateway-eu")
    await _serve(client, "claude-y", "gateway-eu")
    assert (await client.get(f"{ORG}/gateway-eu")).json()["model_count"] == 2
    assert [p["model_count"] for p in (await client.get(ORG)).json()["items"]] == [2]
    refused = await client.delete(f"{ORG}/gateway-eu")
    assert refused.status_code == 409
    body = refused.json()
    assert body["code"] == "provider_in_use" and body["entries"] == ["claude-y", "gpt-x"]
    assert (await client.get(f"{ORG}/gateway-eu")).status_code == 200


async def test_a_catalogue_entry_cannot_name_an_unknown_provider(client: AsyncClient, admin: str) -> None:
    refused = await client.post(CATALOGUE, json={"model_name": "m1", "provider_name": "nowhere"})
    assert refused.status_code == 422


async def test_a_model_runs_through_its_provider_and_never_falls_to_another(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import ModelCatalogueRow, ModelProviderRow
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services import agent_sessions, model_providers

    await _declare(client, ORG, _litellm("gateway-eu"))
    await _declare(client, ORG, {"name": "openrouter", "kind": "openrouter"})
    await _serve(client, "gpt-x", "gateway-eu")
    await _serve(client, "plain", "openrouter")
    await client.post(CATALOGUE, json={"model_name": "legacy"})
    await client.put(f"{ORG}/openrouter/key", json={"value": KEY_1})
    keys: list[str] = []
    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: keys.append(key) or object())
    agent_sessions._OVERRIDES.pop("gateway", None)
    monkeypatch.setattr(agent_sessions, "fakes_enabled", lambda: False)
    async with session_scope(orgs="*") as db:
        org_id = (await db.execute(select(ModelCatalogueRow.org_id))).scalars().first()
        assert org_id is not None
        await agent_sessions.session_gateway(db, org_id, "plain")
        assert keys == [KEY_1]
        with pytest.raises(ApiError) as refused:
            await agent_sessions.session_gateway(db, org_id, "gpt-x")
        assert "has no key" in refused.value.detail
        row = (
            await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == "openrouter"))
        ).scalar_one()
        row.enabled = False
        with pytest.raises(ApiError) as refused:
            await agent_sessions.session_gateway(db, org_id, "plain")
        assert "is disabled" in refused.value.detail
        # A closing key is revoked where it was minted, even when the provider is off.
        await agent_sessions.session_gateway(db, org_id, "plain", settling=True)


async def test_a_catalogue_entry_changes_and_clears_its_provider(client: AsyncClient, admin: str) -> None:
    await _declare(client, ORG, _litellm("gateway-eu"))
    entry = (await client.post(CATALOGUE, json={"model_name": "m1"})).json()
    assert entry["provider_name"] is None
    patched = await client.patch(f"{CATALOGUE}/{entry['id']}", json={"provider_name": "gateway-eu"})
    assert patched.status_code == 200 and patched.json()["provider_name"] == "gateway-eu"
    assert (await client.get(f"{ORG}/gateway-eu")).json()["model_count"] == 1
    unknown = await client.patch(f"{CATALOGUE}/{entry['id']}", json={"provider_name": "nowhere"})
    assert unknown.status_code == 422
    kept = await client.patch(f"{CATALOGUE}/{entry['id']}", json={"notes": "n"})
    assert kept.json()["provider_name"] == "gateway-eu"  # null is "no change"
    cleared = await client.patch(f"{CATALOGUE}/{entry['id']}", json={"clear_provider_name": True})
    assert cleared.json()["provider_name"] is None
    assert (await client.delete(f"{ORG}/gateway-eu")).status_code == 204


async def test_a_platform_provider_is_counted_across_organisations_by_the_platform_only(
    client: AsyncClient, two_organisations: dict[str, Any]
) -> None:
    await _declare(client, PLATFORM, _litellm("shared-gw", "https://llm.platform.test"))
    mine = (await client.post(CATALOGUE, json={"model_name": "m-n", "provider_name": "shared-gw"})).json()
    other = await client.post(
        "/api/v1/orgs/subsidiary/models", json={"model_name": "m-s", "provider_name": "shared-gw"}
    )
    assert other.status_code == 201, other.text
    # An organisation counts its own entries; the platform counts every organisation's.
    assert (await client.get(f"{ORG}/shared-gw")).json()["model_count"] == 1
    assert (await client.get(f"{PLATFORM}/shared-gw")).json()["model_count"] == 2
    refused = await client.delete(f"{PLATFORM}/shared-gw")
    assert refused.status_code == 409
    assert refused.json()["entries"] == ["northwind/m-n", "subsidiary/m-s"]
    await client.delete(f"{CATALOGUE}/{mine['id']}")
    assert (await client.get(f"{PLATFORM}/shared-gw")).json()["model_count"] == 1
