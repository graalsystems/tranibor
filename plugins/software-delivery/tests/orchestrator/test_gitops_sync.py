# SPDX-License-Identifier: Apache-2.0
"""Deploying with a GitOps provider, without an agent (ADR 0302): a real interpreter, a real
`ActionWorkflow`, and a scripted provider that answers as the plugin `gitops-argocd` does.

The plan is read when the action is proposed, the approver reads it, what runs is what they read (a commit
pushed in between is not deployed), and the work item reaches production once the applications run it."""

from __future__ import annotations

import asyncio
import json
import pathlib
from datetime import timedelta
from typing import Any

import pytest
from tranibor_testkit.delivery.gitops import (
    DEPLOYED,
    LATER,
    MERGED,
    Provider,
    declare_provider,
    proposed_action,
    settle_action,
)
from tranibor_testkit.orchestrator import Fixture, recording_history

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[4] / "tests" / "replay" / "histories"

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

    await declare_provider(setup)
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        action = await proposed_action(setup)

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
        await settle_action(temporal_env, action, "approve")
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

    await declare_provider(setup)
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        first = await proposed_action(setup)
        await settle_action(temporal_env, first, "approve")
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
        second = await proposed_action(setup)
        assert second.id != first.id
        await settle_action(temporal_env, second, "approve")
        assert (await asyncio.wait_for(handle.result(), timeout=60))["state"] == "live"
    assert [s["revision"] for s in provider.synced] == [MERGED, LATER]
    assert provider.deployed == LATER


async def test_a_sync_that_fails_hands_the_item_to_a_person_and_proposes_nothing_else(
    setup: Fixture, temporal_env: Any, worker_factory: Any, provider: Provider
) -> None:
    await declare_provider(setup)
    provider.health = "Degraded"
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        await settle_action(temporal_env, await proposed_action(setup), "approve")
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
    await declare_provider(setup)
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        await settle_action(temporal_env, await proposed_action(setup), "reject")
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

    await declare_provider(setup)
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
    await declare_provider(setup)
    provider.auto_sync = True  # Argo CD refuses a revision there
    action = await _propose(setup, applications=["billing-api"])
    assert "revision" not in action.effects[0]["with"]["arguments"]
    assert "the revision is not pinned (automated sync is on)" in action.justification


async def test_a_plan_made_without_reading_git_again_says_so(setup: Fixture, provider: Provider) -> None:
    await declare_provider(setup, refresh_application="approval")
    action = await _propose(setup, applications=["billing-api"])
    assert "git was not read again before this plan" in action.justification


async def test_what_cannot_be_planned_is_not_proposed(setup: Fixture, provider: Provider) -> None:
    assert "no GitOps provider" in await _refusal(setup, applications=["billing-api"])
    await declare_provider(setup)
    assert "no application elsewhere" in await _refusal(setup, applications=["elsewhere"])
    assert "`other` is no GitOps provider" in await _refusal(setup, connector="other")
    assert "unknown parameters app" in await _refusal(setup, app="billing-api")
    await declare_provider(setup, "argocd-eu")
    assert "several GitOps providers (argocd, argocd-eu)" in await _refusal(setup)
    assert provider.synced == []


async def test_a_read_the_project_must_approve_is_not_made_on_its_behalf(
    setup: Fixture, provider: Provider
) -> None:
    await declare_provider(setup, get_application="approval")
    assert "argocd/get_application needs an approval" in await _refusal(setup, applications=["billing-api"])


async def test_a_sync_the_project_forbids_is_not_proposed(setup: Fixture, provider: Provider) -> None:
    await declare_provider(setup, sync_application="forbidden")
    assert "forbidden" in await _refusal(setup, connector="argocd", applications=["billing-api"])
