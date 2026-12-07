# SPDX-License-Identifier: Apache-2.0
"""What an assistant's task step reaches through a need bound to a `selected_projects` connector (S63-89).

A task step runs in the subscriber's personal space (`assistant_tasks`), like a discussion, and its need tools
go the same way (`agent_reach.tool_reach` -> `conversation_needs.task_need_tools` -> `_reached_needs`). Before
S63-89 a connector restricted to selected projects was dropped there exactly as in a discussion. Now a binding
an administrator made while the connector was restricted reaches it from the task's step; a binding made while
it was open does not lift a restriction set later (ADR 0133 amendment, `lifts_availability`).
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient

from .kits.assistant_install import NEWS, ORG, _bind, _connector, _install, _plugin
from .kits.assistant_tasks import (  # noqa: F401
    AUDIENCE,
    MARKET,
    TASKS,
    _subscriber,
    as_admin,
    markets,
    offline,
)

#: A task step's agent naming the need, as the installation's agent does.
SPEC = {"mcp_servers": [{"connector": "market_data", "tools": ["*"]}]}


async def _markets(client: AsyncClient) -> None:
    body = {
        "name": "markets",
        "type": "mcp",
        "config": {"url": "https://markets.test/mcp"},
        "secret_refs": {"token": "env:CONNECTOR_TEST_MARKETS_KEY"},
    }
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/markets/discover")).status_code == 200
    for operation in MARKET:
        opened = await client.patch(
            f"{ORG}/connectors/markets/operations/{operation}", json={"policy": "allowed"}
        )
        assert opened.status_code == 200, opened.text


async def _step_tools(work_item_id: str) -> set[str]:
    """The brokered tools a step of the task's work item is offered, as the runner asks for them."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agent_reach import tool_reach

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, work_item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None and project.kind == "personal"
        run = await session.get(Run, f"run-{work_item_id[:8]}")
        if run is None:
            run = Run(
                id=f"run-{work_item_id[:8]}",
                work_item_id=item.id,
                project_id=item.project_id,
                stage_role="brief",
                status="running",
            )
            session.add(run)
            await session.flush()
        reach = await tool_reach(session, run, project, SPEC)
        return set(reach.brokered)


async def test_a_task_step_reaches_a_restricted_connector_only_through_an_administrator_s_binding(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
) -> None:
    await _plugin(client)
    await _connector("news-feed", NEWS)
    assert (await _install(client, audience_groups=[AUDIENCE])).status_code == 201
    await _bind(client, "news", "news-feed")
    await _markets(client)
    assert (await _bind(client, "market_data", "markets")).json()["status"] == "ready"
    restricted = await client.patch(f"{ORG}/connectors/markets", json={"availability": "selected_projects"})
    assert restricted.status_code == 200, restricted.text

    mine = await _subscriber(client, app, "mine@northwind.dev")
    ran = await mine.post(f"{TASKS}/morning_brief/run")
    assert ran.status_code == 201, ran.text
    work_item_id = ran.json()["work_item_id"]

    # Bound while the connector was open to every project: the restriction set afterwards holds.
    assert not any(t.startswith("market_data__") for t in await _step_tools(work_item_id))

    # The administrator binds it again while it is restricted: the task's step in the subscriber's personal
    # space, which no administrator turned the connector on for, now reaches it through the binding.
    await as_admin(client)
    assert (await _bind(client, "market_data", "markets")).status_code == 200
    reached = await _step_tools(work_item_id)
    assert {"market_data__get_quote", "market_data__get_history"} <= reached, reached
