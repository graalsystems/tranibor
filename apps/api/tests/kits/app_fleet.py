# SPDX-License-Identifier: Apache-2.0
"""Customers of `field-desk` and the versions they move between (S112-43).

1.0.0 is the fixture plugin with one agent that its `reminder` workflow names. 1.1.0 changes the `request`
workflow and the agent's instructions, and adds a setting with a default."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import yaml
from httpx import AsyncClient
from sqlalchemy import select

from ..agent_scopes_kit import add_member, as_user

ORG = "/api/v1/orgs/northwind"
APPS = f"{ORG}/apps"
ROLLOUTS = f"{ORG}/app-rollouts"
APP = "field-desk/field-desk"
FIXTURES = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "plugins"
ADMIN, SECOND = "admin@northwind.dev", "second-admin@northwind.dev"


def _edit(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def plugin(root: Path, version: str, app: Callable[[dict[str, Any]], None] | None = None) -> None:
    """One version of the plugin under `root`; `app` changes its app document."""
    target = root / "field-desk" / version
    shutil.copytree(FIXTURES / "field-desk", target)
    (target / "agents").mkdir()
    agent = yaml.safe_load((FIXTURES / "hello" / "agents" / "greeter.yaml").read_text(encoding="utf-8"))
    agent["catalogue"].update(role="drafter", summary="Drafts a reminder.")
    newer = version != "1.0.0"
    said = "Draft it, briefly." if newer else "Draft it."
    agent["agent"].update(slug="drafter", display_name="Drafter", spec={"instructions": said})
    (target / "agents" / "drafter.yaml").write_text(yaml.safe_dump(agent), encoding="utf-8")

    def manifest(document: dict[str, Any]) -> None:
        document["metadata"]["version"] = version
        document["contents"]["agents"] = ["agents/drafter.yaml"]

    _edit(target / "plugin.yaml", manifest)
    flows = target / "templates" / "field-desk" / "workflows"
    reminder = flows / "reminder.yaml"
    reminder.write_text(
        reminder.read_text(encoding="utf-8").replace(
            "{ type: agent, role: brief }", "{ type: agent, role: brief, agent: drafter }"
        ),
        encoding="utf-8",
    )
    if newer:
        request = flows / "request.yaml"
        request.write_text(
            request.read_text(encoding="utf-8")
            .replace(
                "handled: { display: Handled, terminal: true }",
                "answered: { display: Answered, terminal: true }",
            )
            .replace(
                "{ id: t-handle, from: open, to: handled, by: owner }",
                "{ id: t-answer, from: open, to: answered, by: owner }",
            ),
            encoding="utf-8",
        )

    def document(asked: dict[str, Any]) -> None:
        if newer:
            asked["settings"]["properties"]["sign_off"] = {"type": "string", "default": "Regards"}
        if app is not None:
            app(asked)

    _edit(target / "apps" / "field-desk.yaml", document)


@asynccontextmanager
async def fleet(client: AsyncClient, root: Path) -> AsyncIterator[AsyncClient]:
    """The organisation's administrator, `field-desk` 1.0.0 installed, 1.1.0 offered."""
    from tranibor_api import edition
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    plugin(root, "1.0.0")
    plugin(root, "1.1.0")
    use_plugin_supply(OfflineDirectory(root))
    edition.reset()
    await as_user(client, ADMIN)
    body = {"source": "offline", "name": "field-desk", "version": "1.0.0"}
    await _approved(client, await client.post(f"{ORG}/plugins/install", json=body), add=True)
    try:
        yield client
    finally:
        use_plugin_supply(None)
        edition.reset()


async def _approved(client: AsyncClient, asked: Any, *, add: bool = False) -> None:
    assert asked.status_code in {200, 201, 202}, asked.text
    if asked.status_code != 202:
        return
    if add:
        await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    await as_user(client, ADMIN)


async def upgrade(client: AsyncClient, version: str = "1.1.0") -> None:
    """The organisation takes another version of the plugin."""
    await _approved(client, await client.post(f"{ORG}/plugins/field-desk/upgrade", json={"version": version}))


def declare_fleet() -> None:
    from tranibor_api import edition

    edition.declare(edition.ENTERPRISE, features=frozenset({"app_fleet"}))


async def make(client: AsyncClient, slug: str, **more: Any) -> dict[str, Any]:
    body = {
        "plugin": "field-desk",
        "app": "field-desk",
        "slug": slug,
        "customer": slug.title(),
        "settings": {"trade_name": f"{slug} services"},
        **more,
    }
    response = await client.post(APPS, json=body, headers={"Idempotency-Key": f"key-for-{slug}"})
    assert response.status_code == 201, response.text
    return dict(response.json())


async def ask(client: AsyncClient, version: str = "1.1.0", **more: Any) -> Any:
    return await client.post(ROLLOUTS, json={"app": APP, "version": version, **more})


async def start(client: AsyncClient, version: str = "1.1.0", **more: Any) -> dict[str, Any]:
    response = await ask(client, version, **more)
    assert response.status_code == 202, response.text
    return dict(response.json())


async def read(client: AsyncClient, rollout_id: str) -> dict[str, Any]:
    response = await client.get(f"{ROLLOUTS}/{rollout_id}")
    assert response.status_code == 200, response.text
    return dict(response.json())


async def control(client: AsyncClient, rollout_id: str, action: str) -> Any:
    return await client.post(f"{ROLLOUTS}/{rollout_id}/control", json={"action": action})


def steps(rollout: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {step["installation"]: step for step in rollout["steps"]}


async def drive(rollout_id: str) -> str:
    """What the workflow does, without Temporal: wave after wave, until it waits or ends."""
    from tranibor_api.services import app_fleet

    for _ in range(100):
        state = await app_fleet.next_wave("northwind", rollout_id)
        if state["status"] != "running":
            return str(state["status"])
        for step in state["steps"]:
            await app_fleet.move_customer("northwind", rollout_id, step)
    raise AssertionError("the pass does not end")


async def held(slug: str) -> dict[str, Any]:
    """Everything a move writes, as the database holds it."""
    from tranibor_api.db.models import AppInstallation, PolicyDef, Project, ProjectAgent, WorkflowDef
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        installation = (
            await session.execute(select(AppInstallation).where(AppInstallation.slug == slug))
        ).scalar_one()
        project = await session.get(Project, installation.project_id)
        assert project is not None
        flows = await session.execute(
            select(WorkflowDef.name, WorkflowDef.yaml).where(
                WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True)
            )
        )
        policies = await session.execute(
            select(PolicyDef.yaml).where(PolicyDef.project_id == project.id, PolicyDef.is_active.is_(True))
        )
        pins = await session.execute(select(ProjectAgent).where(ProjectAgent.project_id == project.id))
        return {
            "version": installation.plugin_version,
            "digest": installation.plugin_digest,
            "settings": dict(installation.settings),
            "workflows": dict(flows.tuples().all()),
            "policy": list(policies.scalars()),
            "routing": list(project.workflow_routing or []),
            "default": project.default_workflow,
            "pins": sorted((p.agent_id, p.version) for p in pins.scalars()),
            "installation_pins": dict(installation.pins or {}),
        }
