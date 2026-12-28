# SPDX-License-Identifier: Apache-2.0
"""Runs that wait for their executor, and work items of several projects beside them (ADR 0371)."""

from __future__ import annotations

from typing import Any

from tranibor_adapters.fakes.executor import FakeExecutor
from tranibor_core.agent_isolation import SEPARATE_AGENT
from tranibor_core.domain import ExecRef, ExecStatus, StageJobSpec, WorkItemData

from ..conftest import Fixture, refine_result


class QueuedRuns(FakeExecutor):
    """An executor whose namespace is full for the projects of `waits_for`: their runs stay `pending`, and the
    others' end at once."""

    def __init__(self, waits_for: set[str] | None = None) -> None:
        super().__init__(handler=lambda _: refine_result(), capabilities=frozenset({SEPARATE_AGENT, "queue"}))
        self.waits_for = waits_for or set()

    async def start(self, spec: StageJobSpec) -> ExecRef:
        ref = await super().start(spec)
        if spec.project_slug in self.waits_for:
            self.results.pop(spec.run_id, None)
            self.statuses[spec.run_id] = ExecStatus(state="pending", message="2 of 2 agents run")
        return ref

    def admits(self, run_id: str) -> None:
        """The run gets its slot, and ends."""
        self.results[run_id] = refine_result()
        self.statuses[run_id] = ExecStatus(state="succeeded", exit_code=0)


async def another_work_item(setup: Fixture, number: int, project: str | None = None) -> Fixture:
    """A second work item of the scene, in its project or in another one (`project`, a slug) of the same
    organisation, made with the same configuration."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import ensure_defaults

    async with session_scope(orgs="*") as session:
        home = await session.get(Project, setup.project_id)
        assert home is not None
        if project is not None:
            other = Project(
                org_id=home.org_id,
                slug=project,
                name=project,
                status="active",
                config={**home.config, "slug": project},
            )
            session.add(other)
            await session.flush()
            await ensure_defaults(session, other)
            home = other
        item = WorkItem(
            project_id=home.id,
            tracker_key=f"northwind/{home.slug}#{number}",
            title=f"Work item {number}",
            state="inbox",
            size="M",
            risk="low",
        )
        session.add(item)
        await session.flush()
        made = Fixture(home.id, home.slug, item.id, item.tracker_key, setup.adapters)
    setup.adapters.tracker.items[made.tracker_key] = WorkItemData(
        key=made.tracker_key, title=item.title, state="Todo"
    )
    return made


async def interpreted(env: Any, item: Fixture, task_queue: str = "orchestrator") -> Any:
    """The work item's interpreter, started under an id of its own (`tranibor_testkit.interpreter.start` has
    one per project)."""
    return await env.client.start_workflow(
        "WorkflowInterpreter",
        {
            "project_id": item.project_id,
            "project_slug": item.project_slug,
            "work_item_id": item.work_item_id,
            "tracker_key": item.tracker_key,
        },
        id=f"wi-{item.tracker_key}",
        task_queue=task_queue,
    )


def scheduled_on(history: Any, activity: str) -> list[str]:
    """The queue of each `activity` a workflow's history scheduled, in order."""
    return [
        event.activity_task_scheduled_event_attributes.task_queue.name
        for event in history.events
        if event.activity_task_scheduled_event_attributes.activity_type.name == activity
    ]
