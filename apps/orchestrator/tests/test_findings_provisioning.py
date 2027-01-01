"""`FindingsTriage` and `ProjectProvisioning`: dedup, linked work item, resume after failure."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from tranibor_testkit.orchestrator import project_notices, with_a_notifier

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


async def _add_finding(setup: Fixture, title: str, evidence: str, **kwargs: Any) -> str:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = Finding(
            project_id=setup.project_id,
            origin_work_item_id=setup.work_item_id,
            title=title,
            type=kwargs.get("type", "perf"),
            severity=kwargs.get("severity", "medium"),
            evidence=evidence,
            suggested_fix=kwargs.get("suggested_fix"),
            estimate=kwargs.get("estimate", "S"),
            status="pending",
        )
        session.add(row)
        await session.flush()
        return row.id


async def _wait(handle: Any, predicate: Any, timeout: float = 30.0) -> dict[str, Any]:
    for _ in range(int(timeout * 10)):
        status = await handle.query("status")
        if predicate(status):
            return status
        await asyncio.sleep(0.1)
    raise AssertionError(f"condition never reached: {await handle.query('status')}")


async def test_finding_creates_linked_ticket(setup: Fixture, temporal_env: Any, worker_factory: Any) -> None:
    finding_id = await _add_finding(
        setup, "N+1 query on the lines", "src/orders/repository.py:88 — 1 + N queries"
    )
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "FindingsTriage",
            {"project_slug": setup.project_slug},
            id=f"findings-{setup.project_slug}",
            task_queue="test",
        )
        await handle.signal("finding", {"finding_id": finding_id, "project_id": setup.project_id})
        status = await _wait(handle, lambda s: s["processed"] >= 1)
        assert status["created"], "a work item was created for the finding"
        await handle.signal("stop", {})
        await handle.result()

    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(Finding, finding_id)
        assert row is not None and row.status == "created"
        assert row.created_work_item_id is not None
    created = setup.adapters.tracker.items
    assert any("[perf]" in item.title for item in created.values())
    assert setup.adapters.tracker.links, "the created work item is linked to its origin"


async def test_the_interpreter_of_a_finding_starts_under_the_name_the_activity_stored(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The workflow builds no name of its own any more (S112-03): the activity stores it and returns it."""
    from tranibor_api.db.models import Finding, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import interpreter_id

    finding_id = await _add_finding(setup, "A rounding error", "src/orders/total.py:12")
    async with session_scope() as session:
        # Found outside a work item, so that nothing holds its start.
        (await session.get(Finding, finding_id)).origin_work_item_id = None  # type: ignore[union-attr]
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "FindingsTriage",
            {"project_slug": setup.project_slug},
            id=f"findings-northwind/{setup.project_slug}",
            task_queue="test",
        )
        await handle.signal("finding", {"finding_id": finding_id, "project_id": setup.project_id})
        await _wait(handle, lambda s: s["processed"] >= 1)
        await handle.signal("stop", {})
        await handle.result()

    async with session_scope() as session:
        row = await session.get(Finding, finding_id)
        assert row is not None and row.created_work_item_id
        item = await session.get(WorkItem, row.created_work_item_id)
        assert item is not None
    expected = interpreter_id("northwind", setup.project_slug, item.tracker_key)
    assert item.temporal_wf_id == expected
    child = await temporal_env.client.get_workflow_handle(expected).describe()
    assert child.workflow_type == "WorkflowInterpreter"


async def test_duplicate_finding_is_commented_not_recreated(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """An almost identical finding does not create a second work item: it increments the occurrence."""
    first = await _add_finding(setup, "N+1 query on the order lines", "src/orders/repository.py:88")
    second = await _add_finding(setup, "N+1 query on the order lines", "src/orders/repository.py:88")
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "FindingsTriage",
            {"project_slug": setup.project_slug},
            id=f"findings-{setup.project_slug}",
            task_queue="test",
        )
        await handle.signal("finding", {"finding_id": first, "project_id": setup.project_id})
        await _wait(handle, lambda s: s["processed"] >= 1)
        await handle.signal("finding", {"finding_id": second, "project_id": setup.project_id})
        status = await _wait(handle, lambda s: s["processed"] >= 2)
        assert status["duplicates"] == 1, status
        assert len(status["created"]) == 1
        await handle.signal("stop", {})
        await handle.result()


async def test_provisioning_runs_steps_and_resumes(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Provisioning runs the template's steps, and a resume does not replay what exists."""
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "ProjectProvisioning",
            {
                "project_id": setup.project_id,
                "project_slug": setup.project_slug,
                "org": "northwind",
                "template_ref": "github-tekton-argo-k8s@1.0.0",
            },
            id=f"prov-{setup.project_slug}",
            task_queue="test",
        )
        result = await handle.result()

    assert result["status"] in {"succeeded", "failed"}
    assert result["completed"], "at least one step executed"

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        steps = project.provision_state["steps"]
        assert all(step["status"] in {"succeeded", "failed", "skipped"} for step in steps)

    # Relaunch: the steps that already succeeded are skipped
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "ProjectProvisioning",
            {
                "project_id": setup.project_id,
                "project_slug": setup.project_slug,
                "template_ref": "github-tekton-argo-k8s@1.0.0",
                "resume": True,
            },
            id=f"prov-{setup.project_slug}-2",
            task_queue="test",
        )
        second = await handle.result()
    assert second["status"] == result["status"]


async def test_provisioning_dry_run_lists_steps(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "ProjectProvisioning",
            {
                "project_id": setup.project_id,
                "project_slug": setup.project_slug,
                "template_ref": "github-tekton-argo-k8s@1.0.0",
                "dry_run": True,
            },
            id=f"prov-dry-{setup.project_slug}",
            task_queue="test",
        )
        result = await handle.result()
    assert result["dry_run"] is True
    assert isinstance(result["steps"], list)


# ──────── a notifier failure never undoes a finding (#497) ────────


async def test_a_critical_finding_without_a_notifier_is_still_filed(setup: Fixture) -> None:
    """Raising from the notification rolled back the finding after its ticket was created."""
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    finding_id = await _add_finding(
        setup, "Secret in a log line", "src/auth/login.py:12 — token logged", severity="critical"
    )

    outcome = await findings_activities.triage_finding(
        {"project_slug": setup.project_slug, "finding_id": finding_id}
    )

    assert outcome["status"] == "created", outcome
    assert outcome["notified"] is False, "the silence must be said, not guessed"
    async with session_scope() as session:
        row = await session.get(Finding, finding_id)
        assert row is not None and row.status == "created"


async def test_the_false_positive_alert_without_a_notifier_still_answers(setup: Fixture) -> None:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    for index in range(3):
        finding_id = await _add_finding(setup, f"Noise {index}", "nothing to act on")
        async with session_scope() as session:
            row = await session.get(Finding, finding_id)
            assert row is not None
            row.relevant = False

    outcome = await findings_activities.finding_quality_ratio({"project_slug": setup.project_slug})

    assert outcome["alert"] is True, outcome
    assert outcome["notified"] is False, outcome


async def test_a_finding_s_notice_carries_no_evidence(setup: Fixture) -> None:
    """Queued beside the ticket, once, with the title and the link (ADR 0294 §8)."""
    from tranibor_orchestrator.activities import findings as findings_activities

    await with_a_notifier(setup.project_id)
    evidence = "src/auth/login.py:12 — token logged"
    finding_id = await _add_finding(setup, "Secret in a log line", evidence, severity="critical")
    triage = {"project_slug": setup.project_slug, "finding_id": finding_id}

    assert (await findings_activities.triage_finding(triage))["notified"] is True
    await findings_activities.triage_finding(triage)  # replayed

    (notice,) = await project_notices(setup.project_id)
    assert (notice.event, notice.reference, notice.status) == ("finding.recorded", finding_id, "queued")
    assert notice.payload["line"] == "Secret in a log line"
    assert notice.payload["url"].endswith("/p/billing-api/findings")
    assert "login.py" not in str(notice.payload)
    assert setup.adapters.notify.sent == [], "nothing leaves from the activity"


# ──────── a memory failure never files a finding twice (S22-35b) ────────


async def test_a_memory_timeout_does_not_undo_a_filed_finding(setup: Fixture) -> None:
    """The memory's `ReadTimeout` rolled back the finding after its ticket was created, and the
    activity's retry filed the same ticket again (dev tenant, 2026-10-18)."""
    import httpx
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    async def timeout(*args: Any, **kwargs: Any) -> None:
        raise httpx.ReadTimeout("memory did not answer")

    setup.adapters.memory.write_fact = timeout  # type: ignore[method-assign]
    tracker = setup.adapters.tracker

    def tickets() -> int:
        return sum(1 for name, _ in tracker.calls if name == "create_item")

    created_before = tickets()
    finding_id = await _add_finding(setup, "Typecheck target runs no checker", "Makefile:20 prints a message")
    payload = {"project_slug": setup.project_slug, "finding_id": finding_id}

    outcome = await findings_activities.triage_finding(payload)
    assert outcome["status"] == "created", outcome
    assert outcome["remembered"] is False, "the silence must be said, not guessed"
    async with session_scope() as session:
        row = await session.get(Finding, finding_id)
        assert row is not None and row.status == "created"

    # What Temporal does after a failed attempt: the same payload once more.
    again = await findings_activities.triage_finding(payload)
    assert again.get("reused") is True, again
    assert tickets() == created_before + 1, "one finding, one ticket"


async def test_a_failure_after_the_ticket_is_filed_files_it_once(setup: Fixture) -> None:
    """A tracker error after `create_item` rolled the finding back to `pending`, and each retry
    filed one more ticket (#744). The retry now answers with the ticket the first attempt filed."""
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    async def unreachable(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("tracker 502 on link")

    tracker = setup.adapters.tracker
    tracker.link = unreachable  # type: ignore[method-assign]

    def tickets() -> int:
        return sum(1 for name, _ in tracker.calls if name == "create_item")

    created_before = tickets()
    finding_id = await _add_finding(setup, "Lint target skips the tests folder", "Makefile:12 lists src only")
    payload = {"project_slug": setup.project_slug, "finding_id": finding_id}

    outcome = await findings_activities.triage_finding(payload)
    assert outcome["status"] == "created", outcome
    assert outcome["linked"] is False, "the missing link must be said, not guessed"
    async with session_scope() as session:
        row = await session.get(Finding, finding_id)
        assert row is not None and row.status == "created"

    again = await findings_activities.triage_finding(payload)
    assert again["reused"] is True, again
    assert tickets() == created_before + 1, "one finding, one ticket"
    # FindingsTriage reads these keys to start the new work item: a bare `created` stalled it.
    assert again["status"] == "created"
    assert again["work_item_key"] == outcome["work_item_key"]
    assert again["work_item_id"] == outcome["work_item_id"]
    assert again["agent_ready"] == outcome["agent_ready"]


async def test_a_finding_from_a_fan_out_child_writes_nothing_on_the_child_in_an_external_tracker(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """ADR 0199: the child is held in the platform, the external tracker never heard of it — the finding is
    filed, and nothing is linked to or commented on the child's key there."""
    from tranibor_api.db.models import Finding, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        child = await session.get(WorkItem, setup.work_item_id)
        assert child is not None
        child.documents = {**(child.documents or {}), "parent": {"key": "northwind/billing-api#1"}}
        child_key = child.tracker_key
    finding_id = await _add_finding(setup, "N+1 query on the lines", "src/orders/repository.py:88")
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "FindingsTriage",
            {"project_slug": setup.project_slug},
            id=f"findings-{setup.project_slug}",
            task_queue="test",
        )
        await handle.signal("finding", {"finding_id": finding_id, "project_id": setup.project_id})
        await _wait(handle, lambda s: s["processed"] >= 1)
        await handle.signal("stop", {})
        await handle.result()
    async with session_scope() as session:
        row = await session.get(Finding, finding_id)
        assert row is not None and row.status == "created"
    tracker = setup.adapters.tracker
    assert not tracker.links, "nothing linked to a key the tracker never heard of"
    assert not [c for c in tracker.calls if c[0] == "comment" and c[1] == child_key]


async def test_a_finding_waits_for_the_open_work_item_it_was_found_in(setup: Fixture) -> None:
    """A finding pointed at code only its origin's branch held; started at once, its
    agent read a main without that code and asked a person where to read it. Its work item now waits for the
    origin (ADR 0308 §8): held, the start remembered as the platform's, never started by `FindingsTriage`."""
    from sqlalchemy import select
    from tranibor_api.db.models import WorkItem, WorkItemDependency
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    finding_id = await _add_finding(setup, "Disk error read as a bad archive", "src/upload.py:27")
    payload = {"project_slug": setup.project_slug, "finding_id": finding_id}
    outcome = await findings_activities.triage_finding(payload)
    assert outcome["status"] == "created", outcome
    async with session_scope() as session:
        origin = await session.get(WorkItem, setup.work_item_id)
        assert origin is not None and origin.closed_at is None
        assert outcome["waits_for"] == origin.tracker_key
        assert outcome["agent_ready"] is False, "the platform starts it once its origin closes"
        created = await session.get(WorkItem, outcome["work_item_id"])
        assert created is not None and created.start_held is True
        assert created.start_when_unblocked is not None and created.start_when_unblocked["by"] == "platform"
        edges = (
            (
                await session.execute(
                    select(WorkItemDependency.blocked_by_id).where(
                        WorkItemDependency.work_item_id == created.id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert list(edges) == [origin.id]

    again = await findings_activities.triage_finding(payload)
    assert again["reused"] is True and again["agent_ready"] is False, again
