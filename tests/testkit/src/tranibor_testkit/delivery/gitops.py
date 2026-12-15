# SPDX-License-Identifier: Apache-2.0
"""A scripted GitOps provider, as the plugin `gitops-argocd` answers (ADR 0302), and what a test does around
it: declare the connector, read the action that was proposed, settle it as a person does."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from tranibor_adapters.errors import AdapterError

from ..orchestrator import Fixture

DEPLOYED, MERGED, LATER = "a" * 40, "b" * 40, "c" * 40


class Provider:
    """One application, as the profile `gitops/gitops@1` shows it: what git holds, what runs."""

    def __init__(self) -> None:
        self.application = "billing-api"
        self.git, self.compared, self.deployed = MERGED, DEPLOYED, DEPLOYED
        self.health, self.auto_sync = "Healthy", False
        self.phase: str | None = "Succeeded"
        self.refuses: str | None = None
        #: How many reads a sync takes: the provider only says "requested".
        self.settles_after = 1
        self._pending: tuple[int, str] | None = None
        self.synced: list[dict[str, Any]] = []

    def refresh(self, _: dict[str, Any]) -> dict[str, Any]:
        self.compared = self.git
        return {"application": self.application, "refresh": "normal", "requested_at": "now"}

    def get(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if arguments["name"] != self.application:
            raise AdapterError("gitops", f"no application {arguments['name']}")
        if self._pending is not None:
            left, revision = self._pending
            self._pending = (left - 1, revision) if left else None
            if not left:
                self.phase = "Succeeded" if self.health != "Degraded" else "Failed"
                self.deployed = revision if self.phase == "Succeeded" else self.deployed
        return {
            "name": self.application,
            "sync_status": "Synced" if self.deployed == self.compared else "OutOfSync",
            "health": self.health,
            "auto_sync": self.auto_sync,
            "compared_revision": self.compared,
            "last_deployed_revision": self.deployed,
            "revision_moved": self.compared != self.deployed,
            "operation_in_progress": self._pending is not None,
            "operation_state": {"phase": self.phase, "message": "one or more hooks failed"},
        }

    def plan(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return {
            "application": arguments["name"],
            "would_create": [],
            "would_update": [f"Deployment/{self.application}"] if self.compared != self.deployed else [],
            "would_prune": [],
            "left_alone_without_prune": ["ConfigMap/old"],
            "blocked": [],
            "warnings": [],
        }

    def sync(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if self.refuses:
            raise AdapterError("gitops", self.refuses)
        self.synced.append(arguments)
        self._pending = (self.settles_after, arguments.get("revision") or self.git)
        return {"application": arguments["name"], "sync_requested": True, "already_applied": False}


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[Provider]:
    from tranibor_adapters.fakes.mcp import FakeMcpServer
    from tranibor_api.services import plugin_servers
    from tranibor_software_delivery.gitops_sync import declare_gitops_effect

    # A test of the actions may have left only the core's effects (`effects.reset`).
    declare_gitops_effect()
    scene = Provider()
    server = FakeMcpServer(
        gestures={
            "refresh_application": scene.refresh,
            "get_application": scene.get,
            "plan_sync": scene.plan,
            "sync_application": scene.sync,
        },
        token="cle",
    )
    monkeypatch.setitem(plugin_servers._OVERRIDES, "transport", server.transport())
    monkeypatch.setenv("CONNECTOR_TEST_CLE", "cle")
    yield scene


POLICIES = {
    "refresh_application": ("write", "allowed"),
    "get_application": ("read", "allowed"),
    "plan_sync": ("read", "allowed"),
    "sync_application": ("write", "approval"),
}


async def declare_provider(setup: Fixture, name: str = "argocd", **policies: str) -> None:
    from tranibor_api.db.models import ConnectorOperation, OrgConnector, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        row = OrgConnector(
            org_id=project.org_id,
            name=name,
            kind="mcp",
            type="mcp",
            config={"url": f"https://{name}.test/mcp"},
            secret_refs={"token": "env:CONNECTOR_TEST_CLE", "_server_token": "env:CONNECTOR_TEST_CLE"},
            plugin_server={
                "plugin": "gitops-argocd",
                "url": f"https://{name}.test/mcp",
                "implements": ["gitops/gitops@1"],
                "operations": {
                    op: {"access": access, "platform_arguments": ["action_key"] if "sync_a" in op else []}
                    for op, (access, _) in POLICIES.items()
                },
            },
        )
        session.add(row)
        await session.flush()
        for op, (access, policy) in POLICIES.items():
            session.add(
                ConnectorOperation(
                    org_id=project.org_id,
                    connector_id=row.id,
                    name=op,
                    access=access,
                    policy=policies.get(op, policy),
                )
            )


async def proposed_action(setup: Fixture, work_item_id: str | None = None) -> Any:
    """The action that waits for a person, on the fixture's work item unless another one is named."""
    from sqlalchemy import select
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    for _ in range(600):
        async with session_scope() as session:
            rows = await session.execute(
                select(Action).where(
                    Action.work_item_id == (work_item_id or setup.work_item_id),
                    Action.status == "pending_approval",
                )
            )
            found = rows.scalars().first()
        if found is not None:
            return found
        await asyncio.sleep(0.05)
    raise AssertionError("no action was proposed")


async def settle_action(temporal_env: Any, action: Any, decision: str) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import action_id as workflow_id_of

    async with session_scope() as session:
        row = await session.get(Action, action.id)
        assert row is not None
        row.status = "approved" if decision == "approve" else "rejected"
        row.decisions = [{"by": "cara@northwind.dev", "decision": decision}]
    if decision == "approve":
        await temporal_env.client.start_workflow(
            "ActionWorkflow", {"action_id": action.id}, id=workflow_id_of(action.id), task_queue="test"
        )
        return
    handle = temporal_env.client.get_workflow_handle(action.proposed_by["workflow_id"])
    await handle.signal("action_settled", {"action_id": action.id, "status": "rejected"})


async def approve_action(temporal_env: Any, setup: Fixture, work_item_id: str | None = None) -> Any:
    action = await proposed_action(setup, work_item_id)
    await settle_action(temporal_env, action, "approve")
    return action


__all__ = [
    "DEPLOYED",
    "LATER",
    "MERGED",
    "Provider",
    "approve_action",
    "declare_provider",
    "proposed_action",
    "provider",
    "settle_action",
]
