"""The memory is fed (S51-02).

`MemoryIngestion` was registered and never started, so no project's memory was ever ingested, and
`write_run_lesson` was never called, so no failed run left a lesson. Now: the worker starts one loop
per active project whose policy keeps memory, an activation starts the project's, and a failed run's
outcome writes its lesson once (`run:<id>`, the id the `run_lessons` source uses).
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_orchestrator.train_client import clear_fake_signals, fake_starts

from .conftest import Fixture


async def _disable_memory(setup: Fixture) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        row.json_doc = {
            **row.json_doc,
            "memory": {**dict(row.json_doc.get("memory") or {}), "enabled": False},
        }


async def _set_project(setup: Fixture, **fields: Any) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        for name, value in fields.items():
            setattr(project, name, value)


async def test_the_memory_loop_of_a_project_starts_once(setup: Fixture) -> None:
    from tranibor_orchestrator.train_client import start_memory_loop

    clear_fake_signals()
    assert await start_memory_loop("billing-api") is True
    assert await start_memory_loop("billing-api") is False, "one loop per project"
    assert fake_starts() == {"mem-billing-api": {"project_slug": "billing-api"}}, (
        "no organisation: the old id"
    )


async def test_the_memory_loop_carries_its_organisation(setup: Fixture) -> None:
    from tranibor_orchestrator.train_client import start_memory_loop

    clear_fake_signals()
    assert await start_memory_loop("billing-api", "org-1") is True
    assert fake_starts() == {
        "mem-org-1-billing-api": {"project_slug": "billing-api", "project_org_id": "org-1"}
    }


async def test_two_organisations_with_a_same_slug_project_get_two_memory_loops(setup: Fixture) -> None:
    from tranibor_orchestrator.train_client import start_memory_loop

    clear_fake_signals()
    assert await start_memory_loop("billing-api", "org-1") is True
    assert await start_memory_loop("billing-api", "org-2") is True, "not the first one's loop"
    assert await start_memory_loop("billing-api", "org-1") is False
    assert set(fake_starts()) == {"mem-org-1-billing-api", "mem-org-2-billing-api"}


async def test_the_worker_starts_a_loop_per_active_project_that_keeps_memory(
    setup: Fixture, monkeypatch: Any
) -> None:
    from tranibor_orchestrator import worker

    asked: list[tuple[str, str, bool]] = []

    async def capture(
        name: str, workflow_id: str, payload: dict[str, Any], *, relancer_si_echoue: bool = False
    ) -> bool:
        asked.append((name, workflow_id, relancer_si_echoue))
        assert payload.get("project_org_id"), "the loop is started with its organisation"
        return True

    monkeypatch.setattr("tranibor_orchestrator.train_client.start_workflow_once", capture)
    assert await worker.start_memory_loops() == ["billing-api"]
    assert [(n, i.startswith("mem-") and i.endswith("-billing-api"), r) for n, i, r in asked] == [
        ("MemoryIngestion", True, True)
    ], "a loop that died in failure restarts"
    assert asked[0][1] != "mem-billing-api", "its id carries the organisation"

    asked.clear()
    await _disable_memory(setup)
    assert await worker.start_memory_loops() == []
    assert asked == [], "a policy without memory gets no loop"


@pytest.mark.parametrize("memory", [True, False])
async def test_a_project_activated_by_its_provisioning_gets_its_memory_loop(
    setup: Fixture, memory: bool
) -> None:
    from tranibor_orchestrator.activities.provisioning import finish_provisioning

    clear_fake_signals()
    if not memory:
        await _disable_memory(setup)
    step = {"name": "github.ensure_labels", "status": "succeeded"}
    await _set_project(setup, status="provisioning", provision_state={"status": "running", "steps": [step]})

    await finish_provisioning({"project_id": setup.project_id})

    assert any(i.startswith("mem-") and i != "mem-billing-api" for i in fake_starts()) is memory


async def _failed_run(setup: Fixture, run_id: str = "run-failed") -> str:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                attempt=2,
                status="running",
            )
        )
    return run_id


async def _record_failure(run_id: str) -> dict[str, Any]:
    from tranibor_contracts import StageResult
    from tranibor_orchestrator.activities.outcome import record_run_outcome

    result = StageResult.failure("the tests did not pass", "tests")
    return await record_run_outcome(
        {"run_id": run_id, "result": result.model_dump(mode="json", by_alias=True)}
    )


async def test_a_failed_run_leaves_its_lesson_once(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.memory import ingest_sources

    run_id = await _failed_run(setup)
    assert (await _record_failure(run_id))["status"] == "failed"
    facts = setup.adapters.memory.facts["billing-api"]
    assert [(m.subject, m.content) for m in facts] == [
        ("run_lesson:billing-api:implement:run-failed", "The implement step failed (tests) — attempt 2.")
    ]
    assert facts[0].provenance["external_id"] == f"run:{run_id}"

    await _record_failure(run_id)  # a replayed activity
    await ingest_sources({"project_slug": "billing-api", "sources": ["run_lessons"]})  # the loop's source
    assert len(setup.adapters.memory.facts["billing-api"]) == 1, "the same lesson, kept once"


async def test_a_failed_run_leaves_no_lesson_under_a_policy_without_memory(setup: Fixture) -> None:
    await _disable_memory(setup)
    run_id = await _failed_run(setup)
    assert (await _record_failure(run_id))["status"] == "failed"
    assert not setup.adapters.memory.facts.get("billing-api")


async def test_a_lesson_that_cannot_be_written_does_not_fail_the_outcome(setup: Fixture) -> None:
    async def down(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("memory down")

    setup.adapters.memory.ingest_events = down
    run_id = await _failed_run(setup)
    assert (await _record_failure(run_id))["recorded"] is True, "memory never blocks a stage (ADR 0007)"


async def test_an_alert_is_not_kept_under_a_policy_without_memory(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.memory import ingest_alert

    await _disable_memory(setup)
    event = {"delivery_id": "f-1", "payload": {"labels": {"alertname": "ErrorBudget"}}}
    assert (await ingest_alert({"project_slug": "billing-api", "event": event}))["ingested"] is False
    assert not setup.adapters.memory.facts.get("billing-api")


async def _fail_runs(setup: Fixture, *run_ids: str) -> None:
    """Failed runs of the SAME stage with different outcomes (different attempts), as in prod."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        for attempt, run_id in enumerate(run_ids, start=1):
            session.add(
                Run(
                    id=run_id,
                    work_item_id=setup.work_item_id,
                    project_id=setup.project_id,
                    stage_role="implement",
                    attempt=attempt,
                    status="failed",
                    result={"reason": f"tests-{attempt}"},
                )
            )


async def test_the_loop_does_not_rewrite_the_lessons_of_failed_runs_on_every_pass(setup: Fixture) -> None:
    """Prod, 2026-11-18: runs of one stage shared a subject, Ecphoria superseded on each content change,
    so a few lessons were rewritten ~960 times (5,259 superseded against 27 active)."""
    from tranibor_orchestrator.activities.memory import ingest_sources

    await _fail_runs(setup, "run-a", "run-b", "run-c")
    request = {"project_slug": "billing-api", "sources": ["run_lessons"]}
    for _ in range(4):  # the loop's passes, with no cursor: a restarted loop, a requested re-import
        await ingest_sources(request)
    memory = setup.adapters.memory.facts["billing-api"]
    assert len(memory) == 3, f"one memory per failed run, never a new version: {len(memory)}"
    assert {m.status for m in memory} == {"active"}
    assert len({m.subject for m in memory}) == 3, "a lesson per run, none overwrites another"


async def test_the_run_lessons_cursor_sends_a_failed_run_only_once(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.memory import ingest_sources

    await _fail_runs(setup, "run-a", "run-b")
    first = await ingest_sources({"project_slug": "billing-api", "sources": ["run_lessons"]})
    assert first["facts"] == 2 and first["run_lessons_watermark"]
    again = await ingest_sources(
        {
            "project_slug": "billing-api",
            "sources": ["run_lessons"],
            "run_lessons_since": first["run_lessons_watermark"],
        }
    )
    assert again["facts"] == 0 and "run_lessons_watermark" not in again, "nothing new, nothing sent"

    await _fail_runs(setup, "run-c")
    newer = await ingest_sources(
        {
            "project_slug": "billing-api",
            "sources": ["run_lessons"],
            "run_lessons_since": first["run_lessons_watermark"],
        }
    )
    assert newer["facts"] == 1, "a run that failed after the watermark is picked up"
