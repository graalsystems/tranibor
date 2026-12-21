# SPDX-License-Identifier: Apache-2.0
"""A core template keeps its catalogue agents on a deployment with its own offline plugins.

A deployment that mounts its private plugins as `global.plugins.offline` (`TRANIBOR_PLUGINS_OFFLINE`)
replaced the directory the core's templates read their `catalogue:` names from: on an operator's dev,
`github-software-delivery` was refused with "`catalogue:triager`: the platform's catalogue has no such
agent". The names now resolve in the deployment's directory first, then in the plugins the core ships.

The templates that name `catalogue:` agents (`github-software-delivery`, `software-delivery-governed`) are
the `software-delivery` plugin's to run: their workflows name its gates and step effects, and a deployment
without its extension refuses them (ADR 0181, round D). This test left `apps/api/tests` for the plugin's
suite, where the template installs.
"""

from __future__ import annotations

import pathlib

import pytest
from httpx import AsyncClient


@pytest.fixture
def private_offline(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """The deployment's offline directory holds none of the core's plugins."""
    directory = tmp_path / "plugins-offline"
    directory.mkdir()
    monkeypatch.setenv("TRANIBOR_PLUGINS_OFFLINE", str(directory))
    return directory


async def test_a_core_template_installs_on_a_deployment_with_its_own_offline_plugins(
    client: AsyncClient, admin: str, private_offline: pathlib.Path
) -> None:
    from tranibor_core.agent_catalogue import load

    assert load(private_offline).entry("triager") is None, "the deployment's directory lacks the agent"

    response = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={
            "slug": "delivery",
            "name": "Delivery",
            "template_ref": "github-software-delivery",
            "config": {
                "slug": "delivery",
                "org": "northwind",
                "delivery": {"repo": {"url": "https://github.com/northwind/billing-api.git"}},
            },
        },
    )

    assert response.status_code == 201, response.text
    agents = (await client.get("/api/v1/orgs/northwind/agents")).json()
    slugs = {agent["slug"] for agent in (agents.get("items") if isinstance(agents, dict) else agents)}
    assert {"triager", "developer", "reviewer"} <= slugs, "the template's catalogue agents are installed"
