# SPDX-License-Identifier: Apache-2.0
"""A connector that names no repository takes its project's (ADR 0298)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient


async def _put(
    client: AsyncClient, project: dict[str, Any], kind: str, type_: str, config: dict[str, Any]
) -> Any:
    url = f"/api/v1/projects/{project['id']}/connectors/{kind}"
    return await client.put(url, json={"type": type_, "config": config})


DELIVERY = {
    "repo": {"url": "https://github.com/northwind/billing.git", "default_branch": "main"},
    "repositories": [{"name": "agents", "url": "https://github.com/globex-inc/agents.git"}],
}


async def _declare(client: AsyncClient, project: dict[str, Any], delivery: dict[str, Any] | None) -> None:
    url = f"/api/v1/projects/{project['id']}"
    config = {k: v for k, v in (await client.get(url)).json()["config"].items() if k != "delivery"}
    body = {"config": {**config, **({"delivery": delivery} if delivery else {})}}
    saved = await client.patch(url, json=body)
    assert saved.status_code == 200, saved.text


class _Reached:
    """The adapter a connector builds, remembering the repositories it was tested on."""

    def __init__(self, seen: list[dict[str, Any]], config: dict[str, Any], broken: tuple[str, ...]) -> None:
        self.seen, self.config, self.broken = seen, config, broken

    async def test(self) -> dict[str, Any]:
        self.seen.append(self.config)
        if self.config.get("repo") in self.broken:
            raise RuntimeError("404 Not Found")
        return {"ok": True}


def _recorded(
    monkeypatch: pytest.MonkeyPatch, kind: str, type_name: str, broken: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    from tranibor_adapters.registry import _REGISTRY

    seen: list[dict[str, Any]] = []
    monkeypatch.setitem(_REGISTRY, (kind, type_name), lambda cfg: _Reached(seen, cfg, broken))
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    return seen


async def test_the_scm_reaches_every_repository_of_the_project_and_stores_none(
    client: AsyncClient, project: dict[str, Any], github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.add_installation(1, "northwind")
    github.add_installation(2, "globex-inc")
    await _declare(client, project, DELIVERY)
    seen = _recorded(monkeypatch, "scm", "github")
    saved = await _put(client, project, "scm", "github", {"merge_method": "SQUASH"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["config"] == {"merge_method": "SQUASH"}, "the project's repository is not copied"
    assert saved.json()["status"] == "ok", saved.text
    assert [c["repo"] for c in seen] == ["northwind/billing", "globex-inc/agents"]


async def test_a_repository_the_connector_cannot_reach_fails_its_test_by_name(
    client: AsyncClient, project: dict[str, Any], github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.add_installation(1, "northwind")
    github.add_installation(2, "globex-inc")
    await _declare(client, project, DELIVERY)
    _recorded(monkeypatch, "scm", "github", broken=("globex-inc/agents",))
    saved = await _put(client, project, "scm", "github", {})
    assert saved.json()["status"] == "error"
    assert "globex-inc/agents: 404 Not Found" in saved.json()["last_error"]
    tested = (await client.post(f"/api/v1/projects/{project['id']}/connectors/scm/test")).json()
    assert {c["name"]: c["ok"] for c in tested["checks"]} == {
        "construction": True,
        "connection": True,
        "globex-inc/agents": False,
    }


async def test_the_connector_follows_the_project_when_its_repository_changes(
    client: AsyncClient, project: dict[str, Any], github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.add_installation(1, "northwind")
    await _declare(client, project, {"repo": DELIVERY["repo"]})
    seen = _recorded(monkeypatch, "ci", "github-actions")
    assert (await _put(client, project, "ci", "github-actions", {})).status_code == 200
    await _declare(client, project, {"repo": {"url": "https://github.com/northwind/ledger"}})
    await client.post(f"/api/v1/projects/{project['id']}/connectors/ci/test")
    assert [c["repo"] for c in seen] == ["northwind/billing", "northwind/ledger"]


async def test_argo_cd_takes_the_gitops_repository_and_a_named_one_wins(
    client: AsyncClient, project: dict[str, Any], github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.add_installation(1, "northwind")
    gitops = {"repo_url": "https://github.com/northwind/gitops.git", "apps": ["billing"]}
    await _declare(client, project, {"repo": DELIVERY["repo"], "gitops": gitops})
    seen = _recorded(monkeypatch, "cd", "argocd")
    assert (await _put(client, project, "cd", "argocd", {})).status_code == 200
    assert (
        await _put(client, project, "cd", "argocd", {"gitops_repo": "northwind/other"})
    ).status_code == 200
    assert [c["gitops_repo"] for c in seen] == ["northwind/gitops", "northwind/other"]


async def test_the_projects_owner_must_have_the_app_as_a_typed_one_must(
    client: AsyncClient, project: dict[str, Any], github: Any
) -> None:
    github.add_installation(1, "northwind")
    await _declare(client, project, {"repo": {"url": "https://github.com/stranger/repo.git"}})
    refused = await _put(client, project, "scm", "github", {})
    assert refused.status_code == 422
    assert "not installed on `stranger`" in refused.text


async def test_no_repository_anywhere_is_refused_with_the_way_out(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _declare(client, project, None)
    refused = await _put(client, project, "scm", "github", {})
    assert refused.status_code == 422
    assert "Settings, General" in refused.text


async def test_another_organisations_installation_is_never_used_to_test_a_repository(
    client: AsyncClient, project: dict[str, Any], github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Declaring someone else's private repository in a project must not say whether it exists."""
    from sqlalchemy import select
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_testkit.github_app import add_organisation, claim_for

    async with session_scope(orgs="*") as session:
        mine = (await session.execute(select(Project.org_id).where(Project.id == project["id"]))).scalar_one()
    globex = await add_organisation("globex")
    github.add_installation(1, "northwind")
    github.add_installation(2, "globex-inc")
    await claim_for(1, "northwind", str(mine))
    await claim_for(2, "globex-inc", globex)
    await _declare(client, project, DELIVERY)
    seen = _recorded(monkeypatch, "scm", "github")
    from tranibor_api.services import github_app

    monkeypatch.setattr(github_app, "get_github_app", lambda: github)  # the recorder switched the fakes off
    saved = await _put(client, project, "scm", "github", {})
    assert [c["repo"] for c in seen] == ["northwind/billing"]
    assert "not installed on `globex-inc`" in saved.json()["last_error"]
