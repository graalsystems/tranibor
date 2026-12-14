# SPDX-License-Identifier: Apache-2.0
"""A project whose repositories the GitHub App reaches is created with its SCM connector (ADR 0298 §7)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient


async def _create(client: AsyncClient, url: str | None, others: tuple[str, ...] = ()) -> str:
    delivery = {
        "repo": {"url": url, "default_branch": "main"},
        "repositories": [{"name": f"r{i}", "url": u} for i, u in enumerate(others)],
    }
    config = {"slug": "ledger", "org": "northwind", **({"delivery": delivery} if url else {})}
    created = await client.post(
        "/api/v1/orgs/northwind/projects", json={"slug": "ledger", "name": "Ledger", "config": config}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _connectors(client: AsyncClient, project: str) -> dict[str, dict[str, Any]]:
    listed = await client.get(f"/api/v1/projects/{project}/connectors")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    return {c["kind"]: c for c in (body["items"] if isinstance(body, dict) else body)}


async def test_the_scm_connector_comes_with_the_project(client: AsyncClient, admin: str, github: Any) -> None:
    github.add_installation(1, "northwind")
    project = await _create(client, "https://github.com/northwind/ledger.git")
    scm = (await _connectors(client, project))["scm"]
    assert (scm["type"], scm["status"]) == ("github", "ok"), scm
    assert scm["config"] == {}, "the repository is the project's: not copied"


async def test_another_repository_without_the_app_shows_on_the_connector_not_on_the_creation(
    client: AsyncClient, admin: str, github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.registry import _REGISTRY

    class Broken:
        def __init__(self, config: dict[str, Any]) -> None:
            self.repo = config["repo"]

        async def test(self) -> dict[str, Any]:
            if self.repo == "globex-inc/agents":
                raise RuntimeError("404 Not Found")
            return {"ok": True}

    monkeypatch.setitem(_REGISTRY, ("scm", "github"), Broken)
    monkeypatch.setattr("tranibor_api.services.github_app.get_github_app", lambda: github)
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    github.add_installation(1, "northwind")
    project = await _create(
        client, "https://github.com/northwind/ledger.git", ("https://github.com/globex-inc/agents",)
    )
    scm = (await _connectors(client, project))["scm"]
    assert scm["status"] == "error"
    assert "globex-inc/agents" in scm["last_error"]


@pytest.mark.parametrize(
    "url", ["https://github.com/stranger/ledger.git", "https://gitlab.com/northwind/ledger.git", None]
)
async def test_a_repository_the_app_does_not_reach_gives_a_project_without_one(
    client: AsyncClient, admin: str, github: Any, url: str | None
) -> None:
    github.add_installation(1, "northwind")
    assert "scm" not in await _connectors(client, await _create(client, url))


async def test_a_deployment_without_an_app_creates_the_project_as_before(
    client: AsyncClient, admin: str
) -> None:
    project = await _create(client, "https://github.com/northwind/ledger.git")
    assert "scm" not in await _connectors(client, project)


async def test_another_organisations_installation_connects_nothing(
    client: AsyncClient, admin: str, github: Any
) -> None:
    from tranibor_testkit.github_app import add_organisation, claim_for

    globex = await add_organisation("globex")
    github.add_installation(2, "globex-inc")
    await claim_for(2, "globex-inc", globex)
    project = await _create(client, "https://github.com/globex-inc/agents.git")
    assert "scm" not in await _connectors(client, project)
