# SPDX-License-Identifier: Apache-2.0
"""The reconciliation loop reads a project's mailboxes (S112-63); what a read makes is the API's test."""

from __future__ import annotations

from typing import Any

import pytest
from temporalio import activity
from tranibor_orchestrator.activities import mailbox
from tranibor_orchestrator.activities import tracker as tracker_activities
from tranibor_orchestrator.testing import workers_by_queue
from tranibor_orchestrator.workflows.reconciliation import (
    ReconciliationInput,
    TrackerReconciliation,
    _place,
)

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


async def _trigger(setup: Fixture, **declared: Any) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get_one(Project, setup.project_id)
        project.config = {**project.config, "triggers": [{"name": "mail", "title": "{/subject}", **declared}]}


async def test_a_pass_says_the_project_has_a_connector_s_trigger(setup: Fixture) -> None:
    payload = {"project_slug": setup.project_slug}
    assert "mail" not in await tracker_activities.reconcile_tracker(payload)
    await _trigger(setup)
    assert "mail" not in await tracker_activities.reconcile_tracker(payload)
    await _trigger(setup, connector="desk-mail")

    assert (await tracker_activities.reconcile_tracker(payload))["mail"] is True
    # No such connector: the mail pass finds nothing to read.
    assert await mailbox.poll_mailboxes(payload) == {"triggers": {}}


@pytest.mark.parametrize("says_mail", [True, False])
async def test_the_loop_reads_mail_only_for_such_a_project(temporal_env: Any, says_mail: bool) -> None:
    read: list[dict[str, Any]] = []

    @activity.defn(name="fire_schedules")
    async def fire_schedules(payload: dict[str, Any]) -> dict[str, Any]:
        return {}

    @activity.defn(name="reconcile_tracker")
    async def reconcile_tracker(payload: dict[str, Any]) -> dict[str, Any]:
        return {"mail": True} if says_mail else {}

    @activity.defn(name="poll_mailboxes")
    async def poll_mailboxes(payload: dict[str, Any]) -> dict[str, Any]:
        read.append(payload)
        return {"triggers": {}}

    async with workers_by_queue(
        temporal_env.client,
        activities=[fire_schedules, reconcile_tracker, poll_mailboxes],
        workflows=[TrackerReconciliation],
        workflow_queue="mail",
    ):
        handle = await temporal_env.client.start_workflow(
            "TrackerReconciliation",
            {"project_slug": "desk", "interval_seconds": 60},
            id=f"reconcile-mail-{says_mail}",
            task_queue="mail",
        )
        await temporal_env.sleep(200)
        await handle.signal("stop")
        await handle.result()

    assert (len(read) >= 2) is says_mail and (says_mail or read == [])


async def test_each_project_has_its_place_in_the_minute() -> None:
    places = {_place(ReconciliationInput(project_slug=f"p{n}"), 60) for n in range(200)}

    assert len(places) > 40 and all(0 <= place < 60 for place in places)
