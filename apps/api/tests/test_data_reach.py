# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

"""The class of what an agent can reach in a project, and the source that raises it (S106-13, ADR 0351 §4).

Each test names a link of the rule and fails without it: the floor, a connector, one operation of a connector
(only the granted ones count), the administrator's value over the declared one in both directions, a
restricted knowledge base, the order that names a tie's source, and the conversation's floor at the default.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.services.data_reach import Reach

from .kits.conversations import _open
from .kits.data_reach import agent, classify, connect, floor, policy, vendor  # noqa: F401
from .kits.knowledge import create_base


async def _reach(slug: str = "helper", *, conversation: bool = False) -> Reach:
    from tranibor_api.db.models import Agent, AgentVersion, Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.schemas.agents import AgentSpec
    from tranibor_api.services.data_reach import conversation_reach, reach_of

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        project = (await session.execute(select(Project).where(Project.slug == "billing-api"))).scalar_one()
        row = (await session.execute(select(Agent).where(Agent.slug == slug))).scalar_one()
        stored = (
            await session.execute(select(AgentVersion.spec).where(AgentVersion.agent_id == row.id))
        ).scalar_one()
        spec = AgentSpec.model_validate(stored)
        one = conversation_reach if conversation else reach_of
        return await one(session, organisation, project, row, version=1, spec=spec)


async def test_nothing_reachable_is_the_organisations_default_class(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await agent(client)
    assert await _reach() == Reach("internal", "the organisation's default data class", "default")
    await policy(client, "off", default_class="public")
    assert (await _reach()).data_class == "public", "the default is the organisation's to set"


async def test_a_project_floor_above_the_default_is_named_as_the_floor(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await agent(client)
    await floor(client, project, "secret")
    assert await _reach() == Reach("secret", "the project's minimum data class", "project")


async def test_a_secret_connector_raises_the_class_and_is_named(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    assert await _reach() == Reach("secret", "the connector `hr-suite`", "connector")


async def test_a_connector_the_agent_does_not_name_raises_nothing(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client)
    assert (await _reach()).data_class == "internal"


async def test_only_the_operations_the_agent_is_granted_count(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    # An `internal` connector, one `secret` operation: granted, it raises the class and is named.
    await connect(client, "hr-suite", data_class="internal", operations={"payslip": "secret"})
    await agent(client, connector="hr-suite", tools=["payslip"])
    assert await _reach() == Reach(
        "secret", "the operation `payslip` of the connector `hr-suite`", "operation"
    )
    # Granted another operation only, the secret one raises nothing.
    await agent(client, "reader", connector="hr-suite", tools=["lookup"])
    assert (await _reach("reader")).data_class == "internal"


async def test_a_granted_operation_set_below_its_connector_lowers_what_the_connector_brings(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    """The granted operations are all `public`, another (not granted) is `secret`: not raised."""
    await policy(client, "off", default_class="public")
    await connect(
        client, "hr-suite", data_class="internal", operations={"lookup": "public", "payslip": "secret"}
    )
    await agent(client, connector="hr-suite", tools=["lookup"])
    assert await _reach() == Reach("public", "the organisation's default data class", "default")


async def test_the_administrators_class_overrides_the_declared_one_in_both_directions(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    await policy(client, "off", default_class="public")
    await connect(client, "declared-high")
    await connect(client, "declared-low")
    async with session_scope(orgs="*") as session:
        for name, declared in (("declared-high", "secret"), ("declared-low", "public")):
            row = (await session.execute(select(OrgConnector).where(OrgConnector.name == name))).scalar_one()
            row.data_class_declared = declared
    await agent(client, "high", connector="declared-high")
    await agent(client, "low", connector="declared-low")
    # No administrator value: the declared one stands.
    assert (await _reach("high")).data_class == "secret"
    assert (await _reach("low")).data_class == "public"
    # The administrator lowers the declared `secret` and raises the declared `public`.
    await classify(client, "declared-high", "public")
    await classify(client, "declared-low", "secret")
    assert (await _reach("high")).data_class == "public"
    assert await _reach("low") == Reach("secret", "the connector `declared-low`", "connector")


async def test_a_restricted_knowledge_base_is_at_least_secret(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await create_base(client, "board-minutes", restricted=True)
    await create_base(client, "handbook")
    await agent(client, "plain", knowledge=["handbook"])
    await agent(client, knowledge=["board-minutes"])
    assert (await _reach("plain")).data_class == "internal"
    assert await _reach() == Reach(
        "secret", "the restricted knowledge base `board-minutes`", "knowledge_base"
    )
    # What the administrator set on the base counts too.
    done = await client.patch("/api/v1/orgs/northwind/knowledge/handbook", json={"data_class": "secret"})
    assert done.status_code == 200
    assert await _reach("plain") == Reach("secret", "the knowledge base `handbook`", "knowledge_base")


async def test_a_tie_is_named_by_the_project_then_the_connectors_by_name_then_the_bases(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await connect(client, "zeta", data_class="secret")
    await connect(client, "alpha", data_class="secret")
    await create_base(client, "minutes")
    done = await client.patch("/api/v1/orgs/northwind/knowledge/minutes", json={"data_class": "secret"})
    assert done.status_code == 200, done.text
    await agent(client, connector=["zeta", "alpha"], knowledge=["minutes"])
    assert (await _reach()).raised_by == "the connector `alpha`", "connectors by name, before the bases"
    await agent(client, "bases", knowledge=["minutes"])
    assert (await _reach("bases")).raised_by == "the knowledge base `minutes`"
    await floor(client, project, "secret")
    assert await _reach() == Reach("secret", "the project's minimum data class", "project")


async def test_a_conversation_is_never_below_the_default(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await policy(client, "off", default_class="secret")
    await connect(client, "calendar", data_class="public")
    await agent(client, connector="calendar")
    assert await _reach(conversation=True) == Reach(
        "secret", "the organisation's default data class", "default"
    )
    await policy(client, "off", default_class="internal")
    await classify(client, "calendar", "secret")
    assert (await _reach(conversation=True)).raised_by == "the connector `calendar`"
    assert _open  # the conversations' own door is exercised by the enforcement tests
