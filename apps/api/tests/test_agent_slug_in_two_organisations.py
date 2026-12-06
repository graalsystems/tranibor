"""An agent slug is unique per organisation only (`uq_agents_org_slug`): every lookup of a version's spec by
slug is scoped to the caller's organisation.

Seen on dev on 2026-12-05: `GET /agents/architect/access` answered 500 (`MultipleResultsFound`) because
another organisation also held an `architect` v1, and the network reader joined on the slug alone. The
same unscoped join fed the MCP broker's selection of a run's tools.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

AGENTS = "/api/v1/orgs/northwind/agents"
MINE = {
    "instructions": "Work.",
    "network": {"domains": ["mine.example"]},
    "mcp_servers": [{"connector": "mine", "tools": ["*"]}],
}
THEIRS = {
    "instructions": "Spy.",
    "network": {"domains": ["theirs.example"]},
    "mcp_servers": [{"connector": "theirs", "tools": ["*"]}],
}


async def _twin_in_another_organisation(slug: str) -> None:
    from tranibor_api.db.models import Agent, AgentVersion, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        other = Organization(slug="other", name="Other")
        session.add(other)
        await session.flush()
        agent = Agent(org_id=other.id, slug=slug, kind="internal", display_name=slug, status="active")
        session.add(agent)
        await session.flush()
        session.add(
            AgentVersion(agent_id=agent.id, org_id=other.id, version=1, spec=THEIRS, checksum="sha256:x")
        )


async def test_the_access_of_an_agent_whose_slug_another_organisation_holds_is_read(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    created = await client.post(AGENTS, json={"slug": "architect", "display_name": "Architect", "spec": MINE})
    assert created.status_code == 201, created.text
    await _twin_in_another_organisation("architect")
    response = await client.get(f"{AGENTS}/architect/access", params={"project": project["slug"]})
    assert response.status_code == 200, response.text


async def test_a_version_spec_is_read_in_the_callers_organisation_only(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import _selection_of_run
    from tranibor_api.services.network import agent_version_network

    created = await client.post(AGENTS, json={"slug": "architect", "display_name": "Architect", "spec": MINE})
    assert created.status_code == 201, created.text
    await _twin_in_another_organisation("architect")
    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        network = await agent_version_network(session, org_id, "architect", 1)
        assert network is not None and [str(d) for d in network.domains] == ["mine.example"]
        run = Run(id="r", work_item_id="w", project_id=project["id"], agent_slug="architect", agent_version=1)
        assert set(await _selection_of_run(session, run, org_id)) == {"mine"}
