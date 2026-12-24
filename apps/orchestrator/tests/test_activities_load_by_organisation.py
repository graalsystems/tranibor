"""#3422: a slug may name a project in two organisations (a personal space has one in each), which
`load_project` refuses as `ambiguous project`. The findings and evals activities, the memory report and
the findings workflow's interpreter load each organisation's own project."""

from __future__ import annotations

from typing import Any

import pytest
from temporalio import activity
from tranibor_orchestrator.activities import evals
from tranibor_orchestrator.activities import findings as finding_activities
from tranibor_orchestrator.activities import memory as memory_activities
from tranibor_orchestrator.activities.base import ProjectBundle

from .conftest import Fixture

TICKET = "py-add-endpoint"


async def _twin(setup: Fixture) -> tuple[str, str, str, str]:
    """A second organisation holding a project of the same slug: (mine's org, twin's org, mine, twin)."""
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        mine = await session.get(Project, setup.project_id)
        assert mine is not None
        org_id, config = mine.org_id, dict(mine.config)
    async with session_scope() as session:
        other = Organization(slug="acme", name="Acme")
        session.add(other)
        await session.flush()
        twin = Project(org_id=other.id, slug=setup.project_slug, name="Twin", status="active", config=config)
        session.add(twin)
        await session.flush()
        return org_id, other.id, setup.project_id, twin.id


async def _finding(project_id: str, **kwargs: Any) -> str:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = Finding(
            project_id=project_id,
            title=kwargs.pop("title", "N+1 query on the lines"),
            type="perf",
            severity="medium",
            evidence="src/orders/repository.py:88",
            estimate="S",
            status=kwargs.pop("status", "pending"),
            **kwargs,
        )
        session.add(row)
        await session.flush()
        return row.id


@pytest.fixture
def loaded(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The ids of the projects the evals activities loaded, in order."""
    seen: list[str] = []
    real = evals.project_bundle

    async def spy(session: Any, key: str) -> ProjectBundle:
        bundle = await real(session, key)
        seen.append(bundle.project.id)
        return bundle

    monkeypatch.setattr(evals, "project_bundle", spy)
    return seen


async def test_each_organisation_s_finding_is_triaged_in_its_own_project(setup: Fixture) -> None:
    """The workflow is one per slug, so its payload names no organisation: the finding's row does."""
    from tranibor_api.db.models import Finding, WorkItem
    from tranibor_api.db.session import session_scope

    _, _, mine, twin = await _twin(setup)
    for project_id in (twin, mine):
        finding_id = await _finding(project_id)
        outcome = await finding_activities.triage_finding(
            {"project_slug": setup.project_slug, "finding_id": finding_id}
        )
        assert outcome["status"] == "created" and outcome["project_id"] == project_id, outcome
        async with session_scope(orgs="*") as session:
            row = await session.get(Finding, finding_id)
            assert row is not None
            item = await session.get(WorkItem, row.created_work_item_id)
            assert item is not None and item.project_id == project_id
        # A retry answers the same, project included (#744).
        again = await finding_activities.triage_finding(
            {"project_slug": setup.project_slug, "finding_id": finding_id}
        )
        assert again["reused"] and again["project_id"] == project_id, again


async def test_each_organisation_reads_its_own_findings_quality(setup: Fixture) -> None:
    org_id, twin_org_id, mine, twin = await _twin(setup)
    await _finding(mine, status="dismissed", relevant=False)
    for _ in range(2):
        await _finding(twin, status="created", relevant=True)

    for owner, expected in ((org_id, (1.0, 1)), (twin_org_id, (0.0, 2))):
        payload = {"project_slug": setup.project_slug, "project_org_id": owner}
        quality = await finding_activities.finding_quality_ratio(payload)
        assert (quality["ratio"], quality["sample"]) == expected, (owner, quality)


async def test_each_organisation_s_eval_loads_its_own_project(setup: Fixture, loaded: list[str]) -> None:
    org_id, twin_org_id, mine, twin = await _twin(setup)
    for owner, project_id in ((org_id, mine), (twin_org_id, twin)):
        base = {"project_slug": setup.project_slug, "project_org_id": owner}
        cell = {
            **base,
            "backend": "claude-code",
            "model": "platform/standard",
            "context": "none",
            "with_memory": False,
        }
        loaded.clear()
        await evals.run_eval_cell({**cell, "fixtures": [TICKET], "agent_cases": ["netops-ssh-exposure"]})
        await evals.seed_eval_ticket({**cell, "fixture": TICKET, "matrix_id": "m"})
        await evals.seed_eval_ticket(
            {**cell, "fixture": "netops-ssh-exposure", "agent_case": "netops-ssh-exposure", "matrix_id": "m"}
        )
        await evals.publish_matrix({**base, "results": []})
        assert loaded and set(loaded) == {project_id}, (owner, loaded)


async def test_the_memory_report_is_posted_by_the_organisation_that_asked(setup: Fixture) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _twin(setup)
    # One closed work item: the project is measured, so the report has a first project to post by.
    async with session_scope() as session:
        session.add(
            WorkItem(
                project_id=setup.project_id,
                tracker_key="northwind/billing-api#90",
                title="closed",
                state="deployed_prod",
                closed_at=utcnow(),
            )
        )

    report = await memory_activities.memory_ab_report({"org": "northwind", "weeks": 4, "notify": True})
    assert report["org"] == "northwind" and "notified" in report


async def test_the_interpreter_of_a_finding_is_started_in_the_project_the_triage_named() -> None:
    """The API's `finding` signal carries no `project_id`: the slug would be ambiguous for every activity
    of the work item's interpreter."""
    from temporalio.api.enums.v1 import EventType
    from tranibor_orchestrator.testing import workers_by_queue
    from tranibor_orchestrator.workflows.findings import FindingsTriage
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    @activity.defn(name="triage_finding")
    async def triage_finding(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "created",
            "work_item_key": "acme/app#41",
            "work_item_id": "wi-41",
            "project_id": "project-of-the-finding",
            "agent_ready": True,
        }

    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(
            environment.client, activities=[triage_finding], workflows=[FindingsTriage]
        ):
            handle = await environment.client.start_workflow(
                "FindingsTriage",
                {"project_slug": "personal-0a1b", "pending": [{"finding_id": "finding-1"}]},
                id="findings-personal-0a1b",
                task_queue="test",
            )
            for _ in range(300):
                if (await handle.query("status"))["processed"]:
                    break
            await handle.signal("stop", {})
            await handle.result()
            history = await handle.fetch_history()
    finally:
        await environment.shutdown()

    [child] = [
        event.start_child_workflow_execution_initiated_event_attributes
        for event in history.events
        if event.event_type == EventType.EVENT_TYPE_START_CHILD_WORKFLOW_EXECUTION_INITIATED
    ]
    assert b'"project_id":"project-of-the-finding"' in child.input.payloads[0].data


@pytest.mark.parametrize("live", [False, True])
async def test_the_matrix_hands_its_organisation_to_each_activity_that_loads_the_project(live: bool) -> None:
    from tranibor_orchestrator.testing import workers_by_queue
    from tranibor_orchestrator.workflows.evals import EvalMatrix
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    asked: dict[str, dict[str, Any]] = {}

    def stub(name: str, answer: Any) -> Any:
        @activity.defn(name=name)
        async def run(payload: dict[str, Any]) -> Any:
            asked[name] = payload
            return answer

        return run

    loaders = ["seed_eval_ticket" if live else "run_eval_cell", "publish_matrix"]
    activities = [
        stub("seed_eval_ticket", {"skipped": True, "reason": "npm"}),
        stub("summarize_eval_cell", {}),
        stub("run_eval_cell", {}),
        stub("publish_matrix", {}),
    ]
    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(
            environment.client, activities=activities, workflows=[EvalMatrix], workflow_queue="evals"
        ):
            await environment.client.execute_workflow(
                "EvalMatrix",
                {
                    "project_slug": "personal-0a1b",
                    "project_org_id": "org-7",
                    "with_memory": [False],
                    "fixtures": [TICKET],
                    "live": live,
                },
                id="evals-org",
                task_queue="evals",
            )
    finally:
        await environment.shutdown()
    assert [asked[name].get("project_org_id") for name in loaders] == ["org-7", "org-7"], asked
