# SPDX-License-Identifier: Apache-2.0
"""A run that proposes a pfSense rule change, which a person approves (S90-06, S90-11): shared by the tests of
what a repeated call answers and of what `get_action` reads."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
RUN = "run-proposal-outcome"
TOOL = f"/api/v1/internal/runs/{RUN}/tools/pfsense__update_firewall_rule"
CHANGE = {"tracker": "1700000102", "changes": {"destination_port": "9443"}}


def firewall_fixture(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.netops import FakePfSense

    fake = FakePfSense()
    monkeypatch.setattr(tranibor_adapters, "FAKE_NETOPS", {"pfsense": fake})
    monkeypatch.setenv("CONNECTOR_PROPOSAL_OUTCOME_PFSENSE_KEY", "-".join(("pfsense", "proposal", "outcome")))
    yield fake


async def headers(client: AsyncClient, project: dict[str, Any]) -> dict[str, str]:
    """The pfSense connector (its rule update needs a person), a netops agent and one of its runs."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    body = {"name": "pfsense", "type": "pfsense", "config": {"base_url": "https://fw.example.test"},
            "secret_refs": {"api_key": "env:CONNECTOR_PROPOSAL_OUTCOME_PFSENSE_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    spec = {"mcp_servers": [{"connector": "pfsense", "tools": ["update_firewall_rule"]}]}
    agent = await client.post(
        f"{ORG}/agents", json={"slug": "netops", "display_name": "Netops", "spec": spec}
    )
    assert agent.status_code == 201, agent.text
    async with session_scope() as session:
        item = WorkItem(
            project_id=project["id"], tracker_key="northwind/net#10", title="open 9443", state="ready"
        )
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id=RUN,
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="x",
                transition_id="t",
                status="running",
                agent_slug="netops",
                agent_version=1,
            )
        )
    token = mint_run_token(RUN, project_slug="billing-api", work_item_key="northwind/net#10", ttl_minutes=30)
    return {"Authorization": f"Bearer {token}"}


async def settle(action_id: str, **values: Any) -> None:
    """What a person's decision and the action's workflow leave on the row, written directly."""
    from sqlalchemy import update
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        await session.execute(update(Action).where(Action.id == action_id).values(**values))


async def propose(client: AsyncClient, headers: dict[str, str]) -> str:
    first = await client.post(TOOL, headers=headers, json=CHANGE)
    assert first.status_code == 200 and first.json()["status_code"] == 202, first.text
    assert first.json()["result"]["status"] == "pending_approval"
    return str(first.json()["result"]["action"])
