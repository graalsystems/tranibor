"""The usable models say what they are and what data they may see (S106-14, ADR 0350, ADR 0351).

`GET /orgs/{org}/models/usable` serves each model's facts and the data classes the organisation's rules
admit it for; with a `project` (and an `agent`) it says whether those rules admit it for what the
context reaches and the policy is `report` or `enforce`, and records nothing: it is a read, not a decision.
With the policy `off` nothing is said and no reach is computed (S106-26).
`usage=any` is the member's Library list. The conversation list says the same for a discussion.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_contracts import load_openapi
from tranibor_core import GatewayModel
from tranibor_core.data_classes import DEFAULT_RULES, ModelFacts, allowed_classes

from .kits.conversations import ME, _open
from .kits.data_reach import ATTESTED, agent, checks, connect, floor, policy, vendor  # noqa: F401
from .kits.model_gateway import Scripted, gateway  # noqa: F401 - the fixture
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"
USABLE = f"{ORG}/models/usable"
PRICES = {"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002}
#: Keeps nothing, but only says so itself: fit for `internal`, not for `secret` (default rules).
DECLARED = {"retention_days": 0, "assurance": "declared", "hosting": "vendor"}


async def _row(name: str, **fields: Any) -> None:
    """An enabled, usage-`agent` catalogue row of the test organisation, with the fields given."""
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(
                **{
                    "org_id": organisation.id,
                    "model_name": name,
                    "display_name": name,
                    "source": "gateway",
                    "enabled": True,
                    "allowed_roles": [],
                    "usages": ["agent"],
                    "notes": "",
                    "gateway_facts": dict(PRICES),
                    **fields,
                }
            )
        )


async def _usable(client: AsyncClient, **params: Any) -> dict[str, dict[str, Any]]:
    answer = await client.get(USABLE, params=params)
    assert answer.status_code == 200, answer.text
    return {m["model_name"]: m for m in answer.json()["items"]}


def _classes(**facts: Any) -> list[str]:
    return list(allowed_classes(ModelFacts(**facts), DEFAULT_RULES))


# ───────────────────────────── the facts ─────────────────────────────


async def test_a_model_an_administrator_attested_serves_every_fact(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    await _row(
        "acme/attested",
        tags=["eu", "vetted"],
        data_handling_override=ATTESTED,
        gateway_facts={
            **PRICES,
            "cached_input_cost_per_1k": 0.0001,
            "vendor": "acme",
            "description": "A careful model.",
            "input_modalities": ["text", "image"],
            "output_modalities": ["text"],
            "max_input_tokens": 200000,
            "max_output_tokens": 8192,
            "supports_vision": True,
            "supports_reasoning": True,
        },
    )
    item = (await _usable(client))["acme/attested"]
    assert (item["vendor"], item["description"]) == ("acme", "A careful model.")
    assert item["input_modalities"] == ["text", "image"] and item["output_modalities"] == ["text"]
    assert (item["max_input_tokens"], item["max_output_tokens"]) == (200000, 8192)
    assert (item["supports_vision"], item["supports_reasoning"], item["supports_tool_calling"]) == (
        True,
        True,
        True,
    )
    assert item["free"] is False and item["tags"] == ["eu", "vetted"]
    assert item["data_handling"]["retention_days"] == 0 and item["data_handling"]["assurance"] == "contract"
    assert item["allowed_classes"] == ["public", "internal", "secret"]
    assert item["cached_input_cost_per_1k"] == 0.0001
    assert "usages" not in item and item["allowed"] is None and item["refusal"] is None


async def test_a_provider_entry_with_declared_facts_only_serves_them_as_the_effective_ones(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    await _row(
        "acme/declared",
        provider_name="or-a",
        gateway_facts={**PRICES, "data_handling": {**DECLARED, "region": "eu"}},
    )
    item = (await _usable(client))["acme/declared"]
    assert item["provider_name"] == "or-a"
    assert item["data_handling"]["retention_days"] == 0 and item["data_handling"]["assurance"] == "declared"
    assert item["data_handling"]["region"] == "eu"
    assert item["allowed_classes"] == ["public", "internal"]


async def test_an_entry_with_no_facts_has_none_and_is_admitted_for_public_only(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    await _row("acme/blank")
    item = (await _usable(client))["acme/blank"]
    assert item["data_handling"] is None and item["tags"] == [] and item["vendor"] is None
    assert item["input_modalities"] == [] and item["max_input_tokens"] is None
    assert item["cached_input_cost_per_1k"] is None
    assert item["allowed_classes"] == _classes(model_name="acme/blank") == ["public"]


async def test_a_free_entry_says_so(client: AsyncClient, admin: str, gateway: Scripted) -> None:
    await _row(
        "acme/free",
        gateway_facts={"input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0, "free": True},
    )
    items = await _usable(client)
    assert items["acme/free"]["free"] is True and items["acme/free"]["priced_by"] == "gateway"
    assert items["platform/standard"]["free"] is False


async def test_a_gateway_model_with_no_row_has_unknown_facts(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    item = (await _usable(client))["platform/standard"]  # listed by the gateway, no catalogue row
    assert item["data_handling"] is None and item["tags"] == [] and item["vendor"] is None
    assert item["allowed_classes"] == _classes(model_name="platform/standard") == ["public"]
    assert item["allowed"] is None and item["refusal"] is None


async def test_an_alias_says_which_model_it_runs(client: AsyncClient, admin: str, gateway: Scripted) -> None:
    """S106-29: the list names the model behind an alias, from the entry or the gateway's live list."""
    await _row(
        "acme/alias",
        gateway_facts={
            **PRICES,
            "upstream_model": "anthropic/gateway-alias",
            "provider_model": "anthropic/claude-sonnet-5-5",
        },
    )
    await _row("acme/blank")
    items = await _usable(client)
    assert items["acme/alias"]["upstream_model"] == "anthropic/gateway-alias"
    assert items["acme/alias"]["provider_model"] == "anthropic/claude-sonnet-5-5"
    # Not said is null, never an empty string.
    assert items["acme/blank"]["upstream_model"] is None and items["acme/blank"]["provider_model"] is None
    # No catalogue row: the gateway's live list says it (`open` mode).
    live = items["platform/standard"]
    assert live["upstream_model"] == "anthropic/claude-sonnet-5" and live["provider_model"] is None


async def test_allowed_classes_follow_the_organisations_own_rules_whatever_its_mode(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    await _row("acme/vetted", tags=["vetted"])
    await _row("acme/blank")
    for mode in ("off", "report", "enforce"):
        await policy(client, mode, secret=[{"tag": "vetted"}], internal=[{}])
        items = await _usable(client)
        assert items["acme/vetted"]["allowed_classes"] == ["public", "internal", "secret"], mode
        assert items["acme/blank"]["allowed_classes"] == ["public", "internal"], mode
        assert items["platform/standard"]["allowed_classes"] == ["public", "internal"], mode


# ───────────────────────────── the context ─────────────────────────────


async def test_with_an_agent_a_secret_connector_refuses_the_model_that_attests_nothing(
    client: AsyncClient, admin: str, project: dict[str, Any], gateway: Scripted, vendor: Any
) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    await _row("acme/attested", data_handling_override=ATTESTED)
    await _row("acme/blank")
    await policy(client, "report")
    items = await _usable(client, project=project["slug"], agent="helper")
    assert items["acme/attested"]["allowed"] is True and items["acme/attested"]["refusal"] is None
    blank = items["acme/blank"]
    assert blank["allowed"] is False
    assert blank["refusal"].startswith("the model `acme/blank` may not see secret data")
    assert "the connector `hr-suite`" in blank["refusal"]
    assert items["platform/standard"]["allowed"] is False, "a model with no row has no facts"
    # the same agent, no connector: the project's `internal` class, which the declared facts satisfy
    without = await _usable(client, project=project["slug"])
    assert without["acme/blank"]["allowed"] is False and "internal data" in without["acme/blank"]["refusal"]


async def test_with_a_project_only_its_floor_decides(
    client: AsyncClient, admin: str, project: dict[str, Any], gateway: Scripted
) -> None:
    await _row("acme/declared", gateway_facts={**PRICES, "data_handling": DECLARED})
    await policy(client, "enforce")
    items = await _usable(client, project=project["slug"])
    assert items["acme/declared"]["allowed"] is True, "the organisation's default class is internal"
    await floor(client, project, "secret")
    items = await _usable(client, project=project["slug"])
    declared = items["acme/declared"]
    assert declared["allowed"] is False
    assert "may not see secret data, which the project's minimum data class brings in" in declared["refusal"]


@pytest.fixture
def reach_spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every call to a function that computes what a context reaches, on either listing."""
    from tranibor_api.routers import model_catalogue
    from tranibor_api.services import conversation_models

    calls: list[str] = []

    def spy(name: str, real: Any) -> Any:
        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            calls.append(name)
            return await real(*args, **kwargs)

        return wrapped

    def spy_sync(name: str, real: Any) -> Any:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            calls.append(name)
            return real(*args, **kwargs)

        return wrapped

    monkeypatch.setattr(model_catalogue, "reach_of", spy("reach_of", model_catalogue.reach_of))
    monkeypatch.setattr(
        model_catalogue, "project_reach", spy_sync("project_reach", model_catalogue.project_reach)
    )
    monkeypatch.setattr(
        conversation_models,
        "conversation_reach",
        spy("conversation_reach", conversation_models.conversation_reach),
    )
    return calls


@pytest.mark.parametrize("mode", ["off", "report", "enforce"])
async def test_the_verdict_follows_the_mode_and_no_event_is_recorded(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    gateway: Scripted,
    vendor: Any,
    reach_spy: list[str],
    mode: str,
) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    await _row("acme/blank")
    await policy(client, mode)
    items = await _usable(client, project=project["slug"], agent="helper")
    blank = items["acme/blank"]
    if mode == "off":
        assert blank["allowed"] is None and blank["refusal"] is None
        assert all(m["allowed"] is None and m["refusal"] is None for m in items.values())
        assert reach_spy == [], "`off` costs what it cost before the stream: no reach is computed"
        # the project alone: the same
        await _usable(client, project=project["slug"])
        assert reach_spy == []
    else:
        assert blank["allowed"] is False and "may not see secret data" in blank["refusal"]
        assert reach_spy == ["reach_of"]
    # the classes are served in every mode: an administrator reads them while preparing a policy
    assert blank["allowed_classes"] == ["public"]
    assert await checks() == [], "a listing is a read: it records no security event"


async def test_a_context_that_does_not_exist_is_still_refused_when_the_policy_is_off(
    client: AsyncClient, admin: str, project: dict[str, Any], gateway: Scripted
) -> None:
    await policy(client, "off")
    assert (await client.get(USABLE, params={"project": "ghost"})).status_code == 404
    assert (
        await client.get(USABLE, params={"project": project["slug"], "agent": "ghost"})
    ).status_code == 404
    assert (await client.get(USABLE, params={"agent": "helper"})).status_code == 422


async def test_a_project_that_does_not_exist_or_belongs_to_another_organisation_is_refused(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        other = Organization(slug="other", name="Other")
        session.add(other)
        await session.flush()
        session.add(Project(org_id=other.id, slug="theirs", name="Theirs", config={}))
    assert (await client.get(USABLE, params={"project": "ghost"})).status_code == 404
    assert (await client.get(USABLE, params={"project": "theirs"})).status_code == 404
    lone = await client.get(USABLE, params={"agent": "helper"})
    assert lone.status_code == 422, "`agent` needs `project`"


async def test_an_agent_that_does_not_exist_is_refused(
    client: AsyncClient, admin: str, project: dict[str, Any], gateway: Scripted
) -> None:
    refused = await client.get(USABLE, params={"project": project["slug"], "agent": "ghost"})
    assert refused.status_code == 404


# ───────────────────────────── usage=any ─────────────────────────────


async def test_usage_any_lists_every_enabled_priced_model_with_its_usages(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    gateway.models.append(
        GatewayModel(
            model_name="vendor/embed",
            litellm_model="vendor/embed",
            provider="vendor",
            input_cost_per_1k=0.0001,
            mode="embedding",
        )
    )
    await _row("acme/embedder", usages=["embed"], gateway_facts={**PRICES, "mode": "embedding"})
    await _row("acme/off", enabled=False, usages=["embed"])
    await _row("acme/unpriced", usages=["embed"], gateway_facts={})
    by_default = await _usable(client)
    assert "acme/embedder" not in by_default and "usages" not in by_default["platform/standard"]
    items = await _usable(client, usage="any")
    assert items["acme/embedder"]["usages"] == ["embed"]
    assert items["platform/standard"]["usages"] == ["agent"]
    assert items["vendor/embed"]["usages"] == ["agent"], "what the gateway lists, until an administrator says"
    assert "acme/off" not in items and "acme/unpriced" not in items
    assert "acme/embedder" not in await _usable(client, usage="agent")


async def test_the_route_serves_every_usage_the_contract_declares_and_no_other(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    operation = load_openapi()["paths"]["/orgs/{org}/models/usable"]["get"]
    declared = next(p["schema"]["enum"] for p in operation["parameters"] if p.get("name") == "usage")
    for usage in [*declared, "route", "decide"]:
        status = (await client.get(USABLE, params={"usage": usage})).status_code
        assert status == (200 if usage in declared else 422), usage
    assert not {"route", "decide"} & set(declared)


# ───────────────────────────── the other prices ─────────────────────────────


async def test_the_cached_input_price_is_the_catalogues_when_it_knows_one(
    client: AsyncClient, admin: str, gateway: Scripted
) -> None:
    await _row("acme/cached", gateway_facts={**PRICES, "cached_input_cost_per_1k": 0.0002})
    gateway.models.append(
        GatewayModel(
            model_name="live/cached",
            litellm_model="live/cached",
            provider="live",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
            cached_input_cost_per_1k=0.0003,
        )
    )
    items = await _usable(client)
    assert items["acme/cached"]["cached_input_cost_per_1k"] == 0.0002
    assert items["live/cached"]["cached_input_cost_per_1k"] == 0.0003
    assert items["platform/standard"]["cached_input_cost_per_1k"] is None


# ───────────────────────────── the conversation list ─────────────────────────────


@pytest.mark.parametrize("mode", ["off", "report", "enforce"])
async def test_the_conversation_list_says_allowed_and_why_not_and_hides_nothing(
    client: AsyncClient, admin: str, upstream: Upstream, vendor: Any, reach_spy: list[str], mode: str
) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    await _row("platform/standard", data_handling_override=ATTESTED)
    await policy(client, mode)
    conversation = await _open("northwind", admin)
    reach_spy.clear()
    listed = await client.get(f"{ME}/models", params={"conversation": conversation})
    assert listed.status_code == 200, listed.text
    items = {m["name"]: m for m in listed.json()["items"]}
    assert sorted(items) == ["platform/cheap", "platform/standard", "platform/strong"], "nothing is hidden"
    standard = items["platform/standard"]
    assert standard["allowed_classes"] == ["public", "internal", "secret"]
    assert items["platform/strong"]["allowed_classes"] == ["public"]
    if mode == "off":
        assert all(m["allowed"] is None and m["refusal"] is None for m in items.values())
        assert reach_spy == [], "`off`: the reach is not computed"
    else:
        assert standard["allowed"] is True and standard["refusal"] is None
        strong = items["platform/strong"]
        assert strong["allowed"] is False
        assert "the model `platform/strong` may not see secret data" in strong["refusal"]
        assert "the connector `hr-suite`" in strong["refusal"]
        assert reach_spy == ["conversation_reach"]
    assert await checks() == []
    # without a discussion: the classes only
    bare = await client.get(f"{ME}/models", params={"org": "northwind"})
    assert {m["name"]: m["allowed"] for m in bare.json()["items"]} == dict.fromkeys(items)
    assert {m["name"]: m["allowed_classes"] for m in bare.json()["items"]}["platform/standard"] == [
        "public",
        "internal",
        "secret",
    ]


# ───────────────────────────── the operations ─────────────────────────────


async def test_an_operation_serves_the_class_its_server_declares(
    client: AsyncClient, admin: str, vendor: Any
) -> None:
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    await connect(client, "hr-suite")
    async with session_scope(orgs="*") as session:
        operation = (
            await session.execute(select(ConnectorOperation).where(ConnectorOperation.name == "payslip"))
        ).scalar_one()
        operation.data_class_declared = "secret"
    listed = (await client.get(f"{ORG}/connectors/hr-suite")).json()["operations"]
    assert {o["name"]: o["data_class_declared"] for o in listed} == {
        "lookup": None,
        "payslip": "secret",
        "hire": None,
    }
    one = await client.patch(f"{ORG}/connectors/hr-suite/operations/payslip", json={"policy": "approval"})
    assert one.json()["data_class_declared"] == "secret"
    assert one.json()["data_class"] is None, "the administrator's own class is another field"
