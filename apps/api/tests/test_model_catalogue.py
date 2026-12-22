"""The organisation's model catalogue (S39-07b, ADR 0060): sync from the gateway, curate, enforce."""

from __future__ import annotations

import os
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core import GatewayModel

from .conftest import login
from .kits.model_gateway import MODELS, Scripted, gateway  # noqa: F401 - the fixture

BASE = "/api/v1/orgs/northwind/models"
SPEC: dict[str, Any] = {"instructions": "Do the work.", "model": "profile:standard"}


class _Recording:
    """An embedder that records what it is asked to embed."""

    model = "recording"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [[0.0] for _ in texts]


async def _entries(client: AsyncClient) -> dict[str, dict[str, Any]]:
    return {e["model_name"]: e for e in (await client.get(BASE)).json()["entries"]}


async def test_the_catalogue_names_the_gateway_and_what_it_can_do(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    body = (await client.get(BASE)).json()
    assert body["mode"] == "open"
    assert body["gateway"] == {
        "type": "scripted",
        "capabilities": ["list_models"],
        "source": "deployment",
        "base_url": None,
    }
    assert body["entries"] == []


async def test_the_deployment_gateway_is_an_environment_setting_whose_address_only_the_platform_reads(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """Owner review of 2026-11-03: the page did not show the gateway, set by the deployment's
    environment. Its address is an operator's internal one: a platform administrator reads it, a member
    of one organisation does not."""
    gateway.base_url = "http://litellm.choregos-gateway:4000"  # type: ignore[attr-defined]
    seen = (await client.get(BASE)).json()["gateway"]
    assert seen["source"] == "deployment"
    assert seen["base_url"] == "http://litellm.choregos-gateway:4000", (
        "one organisation: its admin is the platform's"
    )

    await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "po@northwind.dev", "role": "project_owner"}
    )
    await login(client, "po@northwind.dev")
    seen = (await client.get(BASE)).json()["gateway"]
    assert seen["source"] == "deployment"
    assert seen["base_url"] is None


async def test_the_organisations_own_gateway_shows_its_address_to_its_members(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def brings(session: Any, org_id: str) -> bool:
        return True

    monkeypatch.setattr("tranibor_api.routers.model_catalogue.org_brings_its_gateway", brings)
    gateway.base_url = "https://llm.acme.example/v1"  # type: ignore[attr-defined]
    await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "po@northwind.dev", "role": "project_owner"}
    )
    await login(client, "po@northwind.dev")
    seen = (await client.get(BASE)).json()["gateway"]
    assert seen == {
        "type": "scripted",
        "capabilities": ["list_models"],
        "source": "organisation",
        "base_url": "https://llm.acme.example/v1",
    }


async def test_sync_enables_new_models_in_open_mode_and_disables_them_in_curated(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    synced = await client.post(f"{BASE}/sync")
    assert synced.json() == {"added": 2, "missing": 0, "seen": 2, "conflicts": []}
    assert {e["enabled"] for e in (await _entries(client)).values()} == {True}

    assert (await client.put(f"{BASE}/settings", json={"mode": "curated"})).status_code == 200
    gateway.models.append(
        GatewayModel(
            model_name="acme/new", litellm_model="acme/new", input_cost_per_1k=0.001, output_cost_per_1k=0.002
        )
    )
    await client.post(f"{BASE}/sync")
    entries = await _entries(client)
    assert entries["acme/new"]["enabled"] is False, "a model discovered under curated mode arrives disabled"
    assert entries["platform/standard"]["enabled"] is True, "what was decided is kept"


async def test_a_decision_model_arrives_for_decision_steps_only(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """ADR 0121: a model the gateway lists as `evaluation` (Laya, Jev) is not an agent model by default."""
    gateway.models.append(
        GatewayModel(
            model_name="platform/decide",
            litellm_model="typesafe/multilingual",
            mode="evaluation",
            supports_tool_calling=False,
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        )
    )
    await client.post(f"{BASE}/sync")
    entries = await _entries(client)
    assert entries["platform/decide"]["usages"] == ["decide"]
    assert entries["platform/decide"]["gateway"]["mode"] == "evaluation"
    assert entries["platform/decide"]["gateway"]["supports_tool_calling"] is False
    assert all(e["usages"] == ["agent"] for name, e in entries.items() if name != "platform/decide")


async def test_the_catalogue_exposes_the_upstream_model_and_context_window_of_each_entry(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models[:] = [
        GatewayModel(
            model_name="platform/standard",
            litellm_model="anthropic/claude-sonnet-5-20261001",
            provider="anthropic",
            max_input_tokens=200000,
            supports_vision=True,
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        )
    ]
    await client.post(f"{BASE}/sync")
    facts = (await _entries(client))["platform/standard"]["gateway"]
    assert facts["upstream_model"] == "anthropic/claude-sonnet-5-20261001"
    assert facts["provider_model"] == ""
    assert facts["max_input_tokens"] == 200000
    assert (facts["provider"], facts["supports_vision"]) == ("anthropic", True)


async def test_the_catalogue_keeps_the_provider_model_behind_an_alias(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """OR-1204-03: the console shows the provider's model, not the alias another gateway serves it under."""
    gateway.models[:] = [
        GatewayModel(
            model_name="platform/standard",
            litellm_model="anthropic/tranibor-claude-sonnet",
            provider_model="anthropic/claude-sonnet-5-5",
            provider="anthropic",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        )
    ]
    await client.post(f"{BASE}/sync")
    facts = (await _entries(client))["platform/standard"]["gateway"]
    assert facts["upstream_model"] == "anthropic/tranibor-claude-sonnet"
    assert facts["provider_model"] == "anthropic/claude-sonnet-5-5"


async def test_the_catalogue_says_whether_a_model_reasons_only_when_the_gateway_said_it(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    gateway.models[:] = [
        GatewayModel(
            model_name="platform/strong",
            litellm_model="openai/o5",
            provider="openai",
            supports_reasoning=True,
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="platform/standard",
            litellm_model="openai/gpt-5-mini",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
    ]
    await client.post(f"{BASE}/sync")
    entries = await _entries(client)
    assert entries["platform/strong"]["gateway"]["supports_reasoning"] is True
    assert entries["platform/standard"]["gateway"]["supports_reasoning"] is None


async def test_a_model_gone_from_the_gateway_is_marked_and_keeps_its_settings(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["platform/strong"]
    await client.patch(f"{BASE}/{entry['id']}", json={"allowed_roles": ["review"], "notes": "keep"})
    gateway.models.pop()
    assert (await client.post(f"{BASE}/sync")).json()["missing"] == 1
    gone = (await _entries(client))["platform/strong"]
    assert gone["missing_since"] is not None
    assert (gone["allowed_roles"], gone["notes"]) == (["review"], "keep")
    gateway.models.append(MODELS[1])
    await client.post(f"{BASE}/sync")
    assert (await _entries(client))["platform/strong"]["missing_since"] is None


async def test_a_manual_entry_can_be_added_and_deleted_a_gateway_entry_cannot(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    added = await client.post(
        f"{BASE}",
        json={"model_name": "wild/*-chat", "price_override": {"input_per_1k": 0.1, "output_per_1k": 0.2}},
    )
    assert added.status_code == 201, added.text
    assert added.json()["source"] == "manual" and added.json()["price_override"]["output_per_1k"] == 0.2
    assert (await client.post(f"{BASE}", json={"model_name": "wild/*-chat"})).status_code == 409
    assert (await client.delete(f"{BASE}/{added.json()['id']}")).status_code == 204
    from_gateway = (await _entries(client))["platform/standard"]
    assert (await client.delete(f"{BASE}/{from_gateway['id']}")).status_code == 409


async def test_the_audio_prices_are_synced_and_a_per_minute_rate_is_set_and_cleared(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """S41-15: what a voice session is measured and capped at."""
    gateway.models.append(
        GatewayModel(
            model_name="openai/gpt-realtime",
            litellm_model="openai/gpt-realtime",
            input_cost_per_1k=0.004,
            output_cost_per_1k=0.016,
            input_audio_cost_per_1k=0.032,
            output_audio_cost_per_1k=0.064,
            cached_input_cost_per_1k=0.0004,
        )
    )
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["openai/gpt-realtime"]
    facts = entry["gateway"]
    assert (facts["input_audio_cost_per_1k"], facts["output_audio_cost_per_1k"]) == (0.032, 0.064)
    assert facts["cached_input_cost_per_1k"] == 0.0004 and entry["max_usd_per_minute"] is None

    set_ = await client.patch(f"{BASE}/{entry['id']}", json={"max_usd_per_minute": 0.25})
    assert set_.status_code == 200, set_.text
    assert set_.json()["max_usd_per_minute"] == 0.25
    kept = await client.patch(f"{BASE}/{entry['id']}", json={"notes": "voice"})
    assert kept.json()["max_usd_per_minute"] == 0.25, "a patch that does not name it keeps it"
    assert (await client.patch(f"{BASE}/{entry['id']}", json={"max_usd_per_minute": 0})).status_code == 422
    cleared = await client.patch(f"{BASE}/{entry['id']}", json={"clear_max_usd_per_minute": True})
    assert cleared.json()["max_usd_per_minute"] is None

    added = await client.post(f"{BASE}", json={"model_name": "wild/realtime", "max_usd_per_minute": 0.1})
    assert added.status_code == 201 and added.json()["max_usd_per_minute"] == 0.1


async def test_only_an_org_admin_changes_the_catalogue_and_every_change_is_audited(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["platform/standard"]
    owner = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "po@northwind.dev", "role": "project_owner"}
    )
    assert owner.status_code in {200, 201}
    patched = await client.patch(f"{BASE}/{entry['id']}", json={"enabled": False})
    assert patched.status_code == 200 and patched.json()["enabled"] is False
    await client.put(f"{BASE}/settings", json={"mode": "curated"})
    audit = (await client.get("/api/v1/audit")).json()["items"]
    actions = {row["action"] for row in audit}
    assert {"models.catalogue.sync", "models.catalogue.update", "models.catalogue.settings"} <= actions

    await login(client, "po@northwind.dev")
    assert (await client.get(BASE)).status_code == 200, "every member reads"
    assert (await client.patch(f"{BASE}/{entry['id']}", json={"enabled": True})).status_code == 403
    assert (await client.post(f"{BASE}/sync")).status_code == 403
    assert (await client.put(f"{BASE}/settings", json={"mode": "open"})).status_code == 403


async def test_publishing_an_agent_on_a_disabled_model_is_refused_naming_it(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["platform/standard"]
    await client.patch(f"{BASE}/{entry['id']}", json={"enabled": False})
    create = {"slug": "worker", "display_name": "Worker", "spec": SPEC}
    refused = await client.post("/api/v1/orgs/northwind/agents", json=create)
    assert refused.status_code == 422, refused.text
    assert "platform/standard" in refused.text and "disabled" in refused.text
    # a model that is enabled passes, and so does a new version after re-enabling
    await client.patch(f"{BASE}/{entry['id']}", json={"enabled": True})
    assert (await client.post("/api/v1/orgs/northwind/agents", json=create)).status_code == 201
    await client.patch(f"{BASE}/{entry['id']}", json={"enabled": False})
    version = await client.post("/api/v1/orgs/northwind/agents/worker/versions", json=SPEC)
    assert version.status_code == 422, version.text


async def test_a_profile_is_checked_through_the_tier_it_resolves_to(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    await client.post(f"{BASE}", json={"model_name": "acme/tiered"})
    entries = await _entries(client)
    assert (
        await client.put(f"{BASE}/settings", json={"mode": "open", "tiers": {"standard": "acme/tiered"}})
    ).status_code == 200
    await client.patch(f"{BASE}/{entries['acme/tiered']['id']}", json={"enabled": False})
    refused = await client.post(
        "/api/v1/orgs/northwind/agents", json={"slug": "tiered", "display_name": "T", "spec": SPEC}
    )
    assert refused.status_code == 422 and "acme/tiered" in refused.text


async def test_a_trial_on_a_disabled_model_is_refused(
    client: AsyncClient,
    project: dict[str, Any],
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["platform/standard"]
    await client.patch(f"{BASE}/{entry['id']}", json={"enabled": False})
    trial = await client.post(
        "/api/v1/orgs/northwind/agent-trials",
        json={"project": "billing-api", "spec": SPEC, "input": {"title": "t", "body": "b"}},
    )
    assert trial.status_code == 422, trial.text


async def test_a_project_profile_mapped_to_a_disabled_model_is_refused(
    client: AsyncClient,
    project: dict[str, Any],
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    await client.post(f"{BASE}", json={"model_name": "acme/off", "enabled": False})
    put = await client.put(
        f"/api/v1/projects/{project['id']}/models",
        json={"profiles": {"standard": {"litellm_model": "acme/off"}}, "allow_unvalidated": True},
    )
    assert put.status_code == 422, put.text
    assert "acme/off" in put.text


async def test_the_curation_preview_lists_what_would_be_refused(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["platform/standard"]
    await client.post(
        "/api/v1/orgs/northwind/agents", json={"slug": "worker", "display_name": "W", "spec": SPEC}
    )
    await client.patch(f"{BASE}/{entry['id']}", json={"enabled": False})
    preview = (await client.get(f"{BASE}/curate-preview")).json()
    assert preview["refused"] == [{"kind": "agent", "ref": "worker", "model": "platform/standard"}]


async def test_the_curation_preview_names_no_members_space(
    client: AsyncClient,
    project: dict[str, Any],
    gateway: Scripted,  # noqa: F811
) -> None:
    """A team project's profile is named; a profile in a member's space says the tier and the model, never
    whose space (ADR 0348 §3), once however many spaces share it."""
    from sqlalchemy import select
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.model_catalogue import SPACES_REF

    await client.post(f"{BASE}/sync")
    await client.post(f"{BASE}", json={"model_name": "acme/off"})
    for email in ("ada@northwind.dev", "bob@northwind.dev"):
        added = await client.post("/api/v1/orgs/northwind/members", json={"email": email, "role": "viewer"})
        assert added.status_code in {200, 201}, added.text
    profiles = {"models": {"profiles": {"standard": {"litellm_model": "acme/off"}}}}
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(Project))).scalars().all()
        spaces = [row for row in rows if row.kind == "personal"]
        assert len(spaces) >= 2
        for row in [*spaces, *[row for row in rows if row.id == project["id"]]]:
            row.config = {**(row.config or {}), **profiles}
    entry = (await _entries(client))["acme/off"]
    await client.patch(f"{BASE}/{entry['id']}", json={"enabled": False})
    refused = (await client.get(f"{BASE}/curate-preview")).json()["refused"]
    assert {"kind": "project_profile", "ref": f"{project['slug']}/standard", "model": "acme/off"} in refused
    assert [r for r in refused if r["ref"].startswith(SPACES_REF)] == [
        {"kind": "project_profile", "ref": f"{SPACES_REF}/standard", "model": "acme/off"}
    ]
    assert not [r for r in refused if r["ref"].startswith("personal-")]


async def test_usable_models_follow_the_catalogue_roles_and_usages(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await client.post(f"{BASE}/sync")
    entries = await _entries(client)
    await client.patch(f"{BASE}/{entries['platform/strong']['id']}", json={"allowed_roles": ["review"]})
    await client.patch(
        f"{BASE}/{entries['platform/standard']['id']}",
        json={"price_override": {"input_per_1k": 0.5, "output_per_1k": 1.5}},
    )

    async def names(**query: str) -> dict[str, Any]:
        found = (await client.get(f"{BASE}/usable", params={**query, "limit": "200"})).json()
        return {m["model_name"]: m for m in found["items"]}

    assert set(await names(role="implement")) == {"platform/standard"}
    assert set(await names(role="review")) == {"platform/standard", "platform/strong"}
    assert set(await names(usage="embed")) == set(), "no model is enabled for embedding"
    standard = (await names())["platform/standard"]
    assert (standard["priced_by"], standard["input_cost_per_1k"]) == ("override", 0.5)
    assert standard["tiers"] == ["standard"]
    await client.put(f"{BASE}/settings", json={"mode": "curated"})
    await client.patch(f"{BASE}/{entries['platform/standard']['id']}", json={"enabled": False})
    assert set(await names(role="review")) == {"platform/strong"}


async def test_decision_and_embedding_models_are_not_offered_to_an_agent(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """ADR 0121: the decision model answers a workflow's decision steps and an embedding model returns
    vectors; neither is offered to an agent, even when the gateway lists the decision model as a chat model
    (an OpenAI-compatible route). A chat model an administrator also enables for `decide` stays an agent
    model. The catalogue still lists them all."""
    gateway.models += [
        # As a deployment declares it behind an inference gateway: a chat model, by the gateway's word.
        GatewayModel(
            model_name="platform/decide",
            litellm_model="openai/house-decide",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="acme/judge",
            litellm_model="openai/house-judge",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="acme/decider",
            litellm_model="openai/house-decider",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="acme/evaluator",
            litellm_model="typesafe/multilingual",
            mode="evaluation",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="platform/embed",
            litellm_model="openai/house-embed",
            mode="embedding",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
    ]

    async def usable(**query: str) -> set[str]:
        found = await client.get(f"{BASE}/usable", params={**query, "limit": "200"})
        assert found.status_code == 200, found.text
        return {m["model_name"] for m in found.json()["items"]}

    offered = {"platform/standard", "platform/strong", "acme/judge", "acme/decider"}
    assert await usable() == offered, "before any sync: the gateway's own word and the platform's alias"

    await client.post(f"{BASE}/sync")
    entries = await _entries(client)
    for name, usages in (("acme/judge", ["agent", "decide"]), ("acme/decider", ["decide"])):
        patched = await client.patch(f"{BASE}/{entries[name]['id']}", json={"usages": usages})
        assert patched.status_code == 200, patched.text
    assert await usable() == {"platform/standard", "platform/strong", "acme/judge"}, (
        "an entry enabled for `decide` alone is left out; one also enabled for `agent` stays"
    )
    entries = await _entries(client)
    assert {"platform/decide", "acme/judge", "acme/decider", "acme/evaluator", "platform/embed"} <= set(
        entries
    ), "the catalogue an administrator manages still lists them"

    for model in ("platform/decide", "acme/decider", "acme/evaluator"):
        refused = await client.post(
            "/api/v1/orgs/northwind/agents",
            json={"slug": "decider", "display_name": "D", "spec": {**SPEC, "model": model}},
        )
        assert refused.status_code == 422, (model, refused.text)
        assert "decision model" in refused.text
    kept = await client.post(
        "/api/v1/orgs/northwind/agents",
        json={"slug": "worker", "display_name": "W", "spec": {**SPEC, "model": "acme/judge"}},
    )
    assert kept.status_code in (200, 201), "a chat model also enabled for `decide` runs an agent"


async def test_switching_to_curated_needs_enabled_tier_models(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    refused = await client.put(
        f"{BASE}/settings", json={"mode": "curated", "tiers": {"standard": "platform/standard"}}
    )
    assert refused.status_code == 422, "the tier names a model nobody enabled"
    await client.post(f"{BASE}/sync")
    ok = await client.put(
        f"{BASE}/settings", json={"mode": "curated", "tiers": {"standard": "platform/standard"}}
    )
    assert ok.status_code == 200
    assert (await client.get(BASE)).json()["tiers"]["standard"] == "platform/standard"


# ───────────────────────── the API's own model uses ─────────────────────────


async def test_indexing_is_refused_when_the_embedding_model_lost_its_usage(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions
    from tranibor_api.knowledge.embeddings import ModelNotAllowedError, embedding_model
    from tranibor_api.knowledge.index import FULL_TEXT, index_document, search_mode

    await client.post(
        "/api/v1/orgs/northwind/knowledge", json={"slug": "kb", "name": "KB", "serving_mode": "index"}
    )
    sent = await client.post(
        "/api/v1/orgs/northwind/knowledge/kb/documents",
        files={"file": ("a.md", b"# A\n\nTLS 1.3 is required.\n")},
    )
    assert sent.status_code == 202
    await conversions.drain()
    async with session_scope() as session:
        document_id = (await session.execute(select(KnowledgeDocument.id))).scalars().first()
    assert document_id is not None
    assert await index_document("northwind", document_id) > 0, "open mode: indexed"

    # the embedding model is in the catalogue and no longer carries the `embed` usage
    disabled = await client.post(
        BASE, json={"model_name": embedding_model(get_settings()), "usages": ["agent"]}
    )
    assert disabled.status_code < 300, disabled.text
    async with session_scope(orgs=["northwind"]) as session:
        mode = await search_mode(session)
    if os.environ.get("TRANIBOR_TEST_EXPECT_PGVECTOR") == "1":
        assert mode != FULL_TEXT, "the database has pgvector: vectors are what is indexed"
    if mode == FULL_TEXT:
        # PostgreSQL without pgvector (#2314): nothing is embedded, so no model is asked and there is
        # nothing to refuse; the document is still indexed, for the full-text ranking.
        embedder = _Recording()
        assert await index_document("northwind", document_id, embedder=embedder) > 0
        assert embedder.calls == [], "full-text mode sent the chunks to a model"
        return
    with pytest.raises(ModelNotAllowedError, match="/admin/models"):
        await index_document("northwind", document_id)


async def test_distillation_is_refused_when_its_model_lost_its_usage(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    from tranibor_api.knowledge.conversion import conversions

    await client.post("/api/v1/orgs/northwind/knowledge", json={"slug": "kb", "name": "KB"})
    await client.post(
        "/api/v1/orgs/northwind/knowledge/kb/documents",
        files={"file": ("a.md", b"# A\n\n## B\n\nTLS 1.3 is required.\n")},
    )
    await conversions.drain()
    await client.post(BASE, json={"model_name": "fake/distiller", "usages": ["agent"]})
    await client.post("/api/v1/orgs/northwind/knowledge/kb/distill")
    await conversions.drain()
    outcome = (await client.get("/api/v1/orgs/northwind/knowledge/kb")).json()["distillation"]
    assert outcome["status"] == "failed" and "/admin/models" in outcome["error"], outcome


async def test_the_cache_multipliers_are_set_read_back_with_their_effective_value_and_cleared(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    """S4-12: the entry carries its own multipliers; the entry also says what applies (the provider
    family's defaults for the ones it leaves null)."""
    await client.post(f"{BASE}/sync")
    entry = (await _entries(client))["platform/standard"]
    assert entry["cache_multipliers"] is None
    assert entry["effective_cache_multipliers"] == {
        "read": 0.1, "write_5m": 1.25, "write_1h": 2.0, "source": "family_default",
    }  # fmt: skip
    patched = await client.patch(
        f"{BASE}/{entry['id']}", json={"cache_multipliers": {"read": 0.05, "write_1h": 1.9}}
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["cache_multipliers"] == {"read": 0.05, "write_5m": None, "write_1h": 1.9}
    assert body["effective_cache_multipliers"] == {
        "read": 0.05, "write_5m": 1.25, "write_1h": 1.9, "source": "override",
    }  # fmt: skip
    assert (
        await client.patch(f"{BASE}/{entry['id']}", json={"cache_multipliers": {"read": -1}})
    ).status_code == 422
    cleared = await client.patch(f"{BASE}/{entry['id']}", json={"clear_cache_multipliers": True})
    assert cleared.json()["cache_multipliers"] is None
