# SPDX-License-Identifier: Apache-2.0
"""Deploying with a GitOps provider, without an agent (ADR 0302): a real interpreter, a real
`ActionWorkflow`, and a scripted provider that answers as the plugin `gitops-argocd` does.

The plan is read when the action is proposed, the approver reads it, what runs is what they read (a commit
pushed in between is not deployed), and the work item reaches production once the applications run it."""

from __future__ import annotations

import asyncio
import json
import pathlib
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from tranibor_adapters.errors import AdapterError
from tranibor_testkit.orchestrator import Fixture, recording_history

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[4] / "tests" / "replay" / "histories"
DEPLOYED, MERGED, LATER = "a" * 40, "b" * 40, "c" * 40

TO_PRODUCTION = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: to-production, version: 1 }
initial: merged
actors:
  platform: { type: system }
  ops: { type: human, group: ops, sla_hours: 8 }
states:
  merged: { display: Merged, kind: wait }
  live: { display: In production, terminal: true, production: true }
  turned_down: { display: Turned down, terminal: true, outcome: declined }
  needs_human: { display: Needs a human, kind: wait }
transitions:
  - id: t-deploy
    from: merged
    to: live
    by: platform
    action:
      kind: delivery.deploy
      title: "Deploy {{ work_item.key }}"
      justification: "The change is merged."
      effects:
        - effect: gitops.sync
          with: { applications: [billing-api] }
      approval: { approvers: [{ role: approver }] }
    gates: [applications_healthy]
    timeout_hours: 4
    on_reject: turned_down
    on_fail: { to: merged, max_attempts: 1, escalate_to: needs_human }
  - { id: t-again, from: needs_human, to: merged, by: ops }
"""


class Provider:
    """One application, as the profile `gitops/gitops@1` shows it: what git holds, what runs."""

    def __init__(self) -> None:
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
        return {"application": "billing-api", "refresh": "normal", "requested_at": "now"}

    def get(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if arguments["name"] != "billing-api":
            raise AdapterError("gitops", f"no application {arguments['name']}")
        if self._pending is not None:
            left, revision = self._pending
            self._pending = (left - 1, revision) if left else None
            if not left:
                self.phase = "Succeeded" if self.health != "Degraded" else "Failed"
                self.deployed = revision if self.phase == "Succeeded" else self.deployed
        return {
            "name": "billing-api",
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
            "would_update": ["Deployment/billing-api"] if self.compared != self.deployed else [],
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


async def _connector(setup: Fixture, name: str = "argocd", **policies: str) -> None:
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


async def _start(setup: Fixture, temporal_env: Any, text: str = TO_PRODUCTION) -> Any:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.temporal import interpreter_id

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        definition = await publish_workflow(session, SYSTEM, project, text)
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id, item.state = definition.id, "merged"
    return await temporal_env.client.start_workflow(
        "WorkflowInterpreter",
        {
            "project_id": setup.project_id,
            "project_slug": setup.project_slug,
            "work_item_id": setup.work_item_id,
            "tracker_key": setup.tracker_key,
        },
        id=interpreter_id(setup.project_slug, setup.tracker_key),
        task_queue="test",
    )


async def _proposed(setup: Fixture) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    for _ in range(600):
        async with session_scope() as session:
            rows = await session.execute(
                select(Action).where(
                    Action.work_item_id == setup.work_item_id, Action.status == "pending_approval"
                )
            )
            found = rows.scalars().first()
        if found is not None:
            return found
        await asyncio.sleep(0.05)
    raise AssertionError("no action was proposed")


async def _settle(temporal_env: Any, action: Any, decision: str) -> None:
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


async def _state(handle: Any, wanted: str) -> dict[str, Any]:
    for _ in range(600):
        status = await handle.query("status")
        if status["state"] == wanted:
            return dict(status)
        await asyncio.sleep(0.05)
    raise AssertionError(f"never in `{wanted}`: {await handle.query('status')}")


async def test_what_was_approved_is_what_runs_and_the_item_waits_until_it_does(
    setup: Fixture, temporal_env: Any, worker_factory: Any, provider: Provider
) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await _connector(setup)
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        action = await _proposed(setup)

        # What the approver reads: the platform had git read again (the commit just merged is in the plan),
        # and the effect is the concrete call, its revision written.
        assert action.effects == [
            {
                "effect": "connector.call",
                "with": {
                    "connector": "argocd",
                    "operation": "sync_application",
                    "arguments": {"name": "billing-api", "prune": False, "revision": MERGED},
                },
            }
        ]
        assert action.justification.startswith("The change is merged.")
        assert f"**billing-api**: `{DEPLOYED[:12]}` → `{MERGED[:12]}`" in action.justification
        assert "updates: Deployment/billing-api" in action.justification
        assert "no longer in git, left in place: ConfigMap/old" in action.justification
        assert provider.synced == [], "nothing is deployed before a person approved it"

        provider.git = LATER  # pushed while the approval waits
        provider.refresh({})
        await _settle(temporal_env, action, "approve")
        result = await asyncio.wait_for(handle.result(), timeout=60)
        history = await handle.fetch_history()

    assert result["state"] == "live"
    (sync,) = provider.synced
    assert sync["revision"] == MERGED, "the commit that was read and approved, not the one pushed since"
    assert sync["action_key"], "the platform's key: a retried call does not sync twice"
    assert provider.deployed == MERGED
    tracker = setup.adapters.tracker
    assert tracker.items[setup.tracker_key].closed_at is not None, "delivered: its issue does not stay open"
    comment = tracker.status_comment(setup.tracker_key, "<!-- tranibor:delivered -->")
    assert comment is not None and "Delivered to production" in comment
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        (HISTORIES / "wi-gitops-sync-S58-28.json").write_text(
            json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8"
        )


async def test_a_work_item_that_came_back_deploys_again(
    setup: Fixture, temporal_env: Any, worker_factory: Any, provider: Provider
) -> None:
    """Its second pass proposes its own action: it is not handed the first pass's, which already succeeded."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import reopen_work_item, restart_payload
    from tranibor_api.temporal import interpreter_id

    await _connector(setup)
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        first = await _proposed(setup)
        await _settle(temporal_env, first, "approve")
        assert (await asyncio.wait_for(handle.result(), timeout=60))["state"] == "live"

        provider.git = LATER
        async with session_scope() as session:
            project = await session.get(Project, setup.project_id)
            item = await session.get(WorkItem, setup.work_item_id)
            assert project is not None and item is not None
            assert await reopen_work_item(session, project, item, door="test", reason="still broken") == 1
        async with session_scope() as session:
            project = await session.get(Project, setup.project_id)
            item = await session.get(WorkItem, setup.work_item_id)
            payload = restart_payload(project, item)
        handle = await temporal_env.client.start_workflow(
            "WorkflowInterpreter",
            payload,
            id=interpreter_id(setup.project_slug, setup.tracker_key),
            task_queue="test",
        )
        second = await _proposed(setup)
        assert second.id != first.id
        await _settle(temporal_env, second, "approve")
        assert (await asyncio.wait_for(handle.result(), timeout=60))["state"] == "live"
    assert [s["revision"] for s in provider.synced] == [MERGED, LATER]
    assert provider.deployed == LATER


async def test_a_sync_that_fails_hands_the_item_to_a_person_and_proposes_nothing_else(
    setup: Fixture, temporal_env: Any, worker_factory: Any, provider: Provider
) -> None:
    await _connector(setup)
    provider.health = "Degraded"
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        await _settle(temporal_env, await _proposed(setup), "approve")
        for _ in range(100):  # the sync is asked before the time of the guarantee's next reading passes
            if provider.synced:
                break
            await asyncio.sleep(0.05)
        await temporal_env.sleep(timedelta(minutes=30))
        status = await _state(handle, "needs_human")
        await handle.cancel()
    assert len(provider.synced) == 1, "never deployed again, nor rolled back, without a person"
    assert provider.deployed == DEPLOYED
    assert status["state"] == "needs_human"


async def test_a_rejected_deployment_syncs_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, provider: Provider
) -> None:
    await _connector(setup)
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        await _settle(temporal_env, await _proposed(setup), "reject")
        result = await asyncio.wait_for(handle.result(), timeout=60)
    assert result["state"] == "turned_down"
    assert provider.synced == []
    assert setup.adapters.tracker.items[setup.tracker_key].closed_at is None, "nothing was delivered"


async def _propose(setup: Fixture, **asked: Any) -> Any:
    """The action of the transition, proposed outside a workflow."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        return await propose_for_transition(
            session,
            project,
            item,
            {
                "kind": "delivery.deploy",
                "title": "Deploy",
                "effects": [{"effect": "gitops.sync", "with": asked}],
                "approval": {"approvers": [{"role": "approver"}]},
            },
            transition="t-deploy",
            attempt=1,
            workflow_id="wi",
        )


async def _refusal(setup: Fixture, **asked: Any) -> str:
    from tranibor_api.errors import ApiError

    with pytest.raises(ApiError) as refused:
        await _propose(setup, **asked)
    return str(refused.value.detail)


async def test_without_names_the_project_s_own_applications_are_deployed(
    setup: Fixture, provider: Provider
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    await _connector(setup)
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        config = dict(project.config or {})
        delivery = dict(config.get("delivery") or {})
        project.config = {**config, "delivery": {**delivery, "gitops": {"apps": ["billing-api"]}}}
    action = await _propose(setup)
    assert [e["with"]["arguments"]["name"] for e in action.effects] == ["billing-api"]


async def test_an_application_under_automated_sync_is_not_pinned_and_the_approver_reads_it(
    setup: Fixture, provider: Provider
) -> None:
    await _connector(setup)
    provider.auto_sync = True  # Argo CD refuses a revision there
    action = await _propose(setup, applications=["billing-api"])
    assert "revision" not in action.effects[0]["with"]["arguments"]
    assert "the revision is not pinned (automated sync is on)" in action.justification


async def test_a_plan_made_without_reading_git_again_says_so(setup: Fixture, provider: Provider) -> None:
    await _connector(setup, refresh_application="approval")
    action = await _propose(setup, applications=["billing-api"])
    assert "git was not read again before this plan" in action.justification


async def test_what_cannot_be_planned_is_not_proposed(setup: Fixture, provider: Provider) -> None:
    assert "no GitOps provider" in await _refusal(setup, applications=["billing-api"])
    await _connector(setup)
    assert "no application elsewhere" in await _refusal(setup, applications=["elsewhere"])
    assert "`other` is no GitOps provider" in await _refusal(setup, connector="other")
    assert "unknown parameters app" in await _refusal(setup, app="billing-api")
    await _connector(setup, "argocd-eu")
    assert "several GitOps providers (argocd, argocd-eu)" in await _refusal(setup)
    assert provider.synced == []


async def test_a_read_the_project_must_approve_is_not_made_on_its_behalf(
    setup: Fixture, provider: Provider
) -> None:
    await _connector(setup, get_application="approval")
    assert "argocd/get_application needs an approval" in await _refusal(setup, applications=["billing-api"])


async def test_a_sync_the_project_forbids_is_not_proposed(setup: Fixture, provider: Provider) -> None:
    await _connector(setup, sync_application="forbidden")
    assert "forbidden" in await _refusal(setup, connector="argocd", applications=["billing-api"])
