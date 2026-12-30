"""A model of a provider served through the deployment's gateway runs like any gateway model (S106-06,
ADR 0350 §1, §4).

The embedded gateway holds a wildcard route for such a provider and lists none of its models. Its catalogue
entries (`openrouter/<id>`) must therefore be valid without being listed, usable only while the provider is
enabled, keyed and not failing, and run on the deployment's gateway in the three places that mint a key: an
agent session, a conversation and a code session. No key is ever minted at the provider.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.code_sessions import DOOR, open_session, turn_on
from .kits.conversations import ME, _open, _say
from .kits.data_reach import ATTESTED, DECLARED, checks, connect, policy, vendor  # noqa: F401
from .kits.gateway_served import USABLE, Recording, Sides, _provider, _set_provider, _usable, sides  # noqa: F401
from .test_agent_sessions import RESPONSES, _agent

NAME = "openrouter/google/gemma-4-31b-it:free"


async def _entry(handling: dict[str, Any] | None = ATTESTED, *, enabled: bool = True) -> None:
    """The catalogue entry of the provider's model, priced, with what an administrator attests of it."""
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(
                org_id=organisation.id,
                model_name=NAME,
                provider_name="openrouter",
                display_name=NAME,
                source="gateway",
                enabled=enabled,
                allowed_roles=[],
                usages=["agent"],
                notes="",
                gateway_facts={"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002},
                data_handling_override=handling,
            )
        )


# ───────────────────────────── the usable list says what the resolver says ─────────────────────────────


async def test_an_enabled_entry_of_a_healthy_gateway_served_provider_is_usable(
    client: AsyncClient, admin: str, sides: Sides
) -> None:
    await _provider()
    await _entry()
    assert NAME in await _usable(client)


@pytest.mark.parametrize(
    "broken",
    [{"enabled": False}, {"key_version": 0, "ciphertext": None}, {"test_status": "error"}],
    ids=["disabled", "no key", "last test failed"],
)
async def test_the_entry_disappears_with_its_provider_and_comes_back(
    client: AsyncClient, admin: str, sides: Sides, broken: dict[str, Any]
) -> None:
    await _provider()
    await _entry()
    healthy = {"enabled": True, "key_version": 1, "ciphertext": b"sealed", "test_status": "ok"}
    await _set_provider(**broken)
    assert NAME not in await _usable(client)
    await _set_provider(**healthy)
    assert NAME in await _usable(client)


async def test_a_disabled_entry_is_not_usable_though_its_provider_is(
    client: AsyncClient, admin: str, sides: Sides
) -> None:
    await _provider()
    await _entry(enabled=False)
    assert NAME not in await _usable(client)


async def test_a_direct_provider_keeps_todays_list(client: AsyncClient, admin: str, sides: Sides) -> None:
    """Not wired (ADR 0350 §5): the provider's standing is not read for a `direct` one, as before."""
    await _provider(through="direct", enabled=False)
    await _entry()
    assert NAME in await _usable(client)


# ───────────────────────────── one helper: which gateway serves an entry ─────────────────────────────


async def test_the_gateway_of_such_a_model_is_the_deployments_and_never_a_providers(
    admin: str, sides: Sides
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agent_sessions import session_gateway

    await _provider()
    await _entry()
    async with session_scope(orgs="*") as db:
        org_id = (await db.execute(select(Organization.id))).scalars().first()
        assert org_id is not None
        assert await session_gateway(db, org_id, NAME) is sides.deployment
        assert await session_gateway(db, org_id, "platform/standard") is sides.other
        # A key closing is revoked where it was minted, the provider off or not.
        assert await session_gateway(db, org_id, NAME, settling=True) is sides.deployment
    assert sides.built_at_a_provider == []


async def test_a_provider_that_cannot_serve_refuses_before_a_gateway_is_asked(
    admin: str, sides: Sides
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.agent_sessions import session_gateway

    await _provider(key=False)
    await _entry()
    async with session_scope(orgs="*") as db:
        org_id = (await db.execute(select(Organization.id))).scalars().first()
        assert org_id is not None
        with pytest.raises(ApiError) as refused:
            await session_gateway(db, org_id, NAME)
    assert "`openrouter`" in refused.value.detail and "has no key" in refused.value.detail


# ───────────────────────────── the three places that mint a key ─────────────────────────────


async def test_an_agent_session_mints_on_the_deployments_gateway(
    client: AsyncClient, project: dict[str, Any], sides: Sides
) -> None:
    from tranibor_api.config import get_settings

    await _provider()
    await _entry()
    await _agent(client, model=NAME)
    sides.upstream.model.say("Three.")
    answer = await client.post(RESPONSES, json={"project": project["slug"], "input": "How many?"})
    assert answer.status_code == 200, answer.text
    assert sides.deployment.minted == [[NAME]]
    assert sides.other.minted == [], "nothing was minted on the organisation's gateway"
    assert sides.built_at_a_provider == [], "nothing was minted at the provider"
    assert sides.upstream.urls and sides.upstream.urls[0].startswith(get_settings().gateway_url.rstrip("/"))
    assert sides.upstream.urls[0].endswith("/chat/completions")


async def test_a_conversation_chooses_it_and_its_turn_mints_on_the_deployments_gateway(
    client: AsyncClient, admin: str, sides: Sides
) -> None:
    await _provider()
    await _entry()
    await _agent(client)
    conversation = await _open("northwind", admin)
    listed = (await client.get(f"{ME}/models", params={"conversation": conversation})).json()
    assert NAME in [m["name"] for m in listed["items"]]
    chosen = await client.patch(f"{ME}/{conversation}", json={"model": NAME})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["resolved_model"] == NAME
    sides.upstream.model.say("Hello.")
    assert (await _say(client, conversation, "Hi")).status_code == 200
    assert sides.deployment.minted == [[NAME]] and sides.other.minted == []
    assert sides.built_at_a_provider == []


async def test_a_conversation_does_not_offer_it_while_its_provider_is_off(
    client: AsyncClient, admin: str, sides: Sides
) -> None:
    await _provider(enabled=False)
    await _entry()
    await _agent(client)
    conversation = await _open("northwind", admin)
    listed = (await client.get(f"{ME}/models", params={"conversation": conversation})).json()
    assert NAME not in [m["name"] for m in listed["items"]]
    refused = await client.patch(f"{ME}/{conversation}", json={"model": NAME})
    assert refused.status_code == 422 and refused.json()["code"] == "model_not_choosable", refused.text


async def test_a_code_session_mints_on_the_deployments_gateway_and_hands_its_door(
    client: AsyncClient, project: dict[str, Any], sides: Sides
) -> None:
    await _provider()
    await _entry()
    await turn_on(client)
    opened = await open_session(client, project, model=NAME, tool="opencode")
    assert opened.status_code == 201, opened.text
    access = opened.json()["access"]
    assert access["model_door_url"] == DOOR and access["model"] == NAME
    assert sides.deployment.minted == [[NAME]] and sides.other.minted == []
    assert sides.built_at_a_provider == []


async def test_a_code_session_whose_engine_speaks_only_its_vendors_models_is_refused_with_a_proposal(
    client: AsyncClient, project: dict[str, Any], sides: Sides
) -> None:
    await _provider()
    await _entry()
    await turn_on(client)
    refused = await open_session(client, project, model=NAME, tool="claude-code")
    assert refused.status_code == 422, refused.text
    assert "choose a backend that speaks it" in refused.text and "codex" in refused.text
    assert sides.deployment.minted == []


# ───────────────────────────── the data class check sits beside the refusal ─────────────────────────────


async def test_enforce_refuses_such_a_model_for_secret_data_before_any_key(
    client: AsyncClient, project: dict[str, Any], sides: Sides, vendor: Any
) -> None:
    await _provider()
    await _entry(DECLARED)  # declared by the provider only: fit for `internal`, not for `secret`
    await connect(client, "hr-suite", data_class="secret")
    await _agent(client, model=NAME, mcp_servers=[{"connector": "hr-suite", "tools": ["*"]}])
    await policy(client, "enforce")
    refused = await client.post(RESPONSES, json={"project": project["slug"], "input": "Who is on leave?"})
    assert refused.status_code == 422, refused.text
    assert f"The model `{NAME}` may not be used with secret data" in refused.json()["detail"]
    assert sides.deployment.minted == [] and sides.other.minted == [], "no key was minted"
    (event,) = await checks()
    assert event["refused"] is True and event["model"] == NAME
