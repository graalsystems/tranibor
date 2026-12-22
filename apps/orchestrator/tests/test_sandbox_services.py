"""A project declares the services its steps need, and the step's pod starts them (ADR 0312 §2, issue #3246).

A real work item's 66 PostgreSQL tests skipped in the sandbox, for want of a database its CI starts as a
sidecar. A project now says `sandbox.services: ["postgres:16"]`; when the deployment offers PostgreSQL from
its registry proxy, `start_run` asks the executor for the sidecar and tells the step where it is.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

PROXY = "harbor.example/dockerhub/library/postgres"


async def _declare(setup: Fixture, services: list[str]) -> None:
    from sqlalchemy.orm.attributes import flag_modified
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.config = {**project.config, "sandbox": {"services": services}}
        flag_modified(project, "config")


def _offer(monkeypatch: pytest.MonkeyPatch, images: dict[str, str]) -> None:
    import json

    from tranibor_orchestrator.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_SANDBOX_SERVICE_IMAGES", json.dumps(images))
    reset_settings_cache()


async def _started(setup: Fixture, step: list[str] | None = None) -> Any:
    from tranibor_orchestrator.activities import stage as activities

    plan = await activities.prepare_stage(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-implement",
            "role": "implement",
            "actor": "dev",
            "from_state": "ready",
            "to_state": "in_progress",
            "attempt": 1,
        }
    )
    start: dict[str, Any] = {
        "project_id": setup.project_id,
        "work_item_id": setup.work_item_id,
        "run_id": str(plan["run_id"]),
        "stage_input": plan["stage_input"],
    }
    if step is not None:
        start["services"] = step
    await activities.start_run(start)
    return setup.adapters.executor.started[-1]


async def test_a_declared_and_offered_service_is_started_and_named_to_the_step(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _declare(setup, ["postgres:16"])
    _offer(monkeypatch, {"postgres": PROXY})
    spec = await _started(setup)
    assert [(s.name, s.image) for s in spec.services] == [("postgres", f"{PROXY}:16")]
    assert spec.services[0].cpu == "500m" and spec.services[0].memory == "512Mi"
    assert spec.env["TEST_DATABASE_URL"] == "postgresql://postgres@127.0.0.1:5432/postgres"
    assert spec.env["PGHOST"] == "127.0.0.1" and spec.env["PGPORT"] == "5432"


async def test_a_service_the_deployment_does_not_offer_is_not_started(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _declare(setup, ["postgres:16"])
    _offer(monkeypatch, {})
    spec = await _started(setup)
    assert spec.services == []
    assert "TEST_DATABASE_URL" not in spec.env, "nothing tells the step of a database that is not there"


async def test_a_project_that_declares_nothing_starts_nothing(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    _offer(monkeypatch, {"postgres": PROXY})
    spec = await _started(setup)
    assert spec.services == [] and "TEST_DATABASE_URL" not in spec.env


@pytest.mark.parametrize(
    "images",
    [
        {"redis": "harbor.example/redis"},
        {"postgres": f"{PROXY}:16"},
        {"postgres": f"{PROXY}@sha256:{'a' * 64}"},
    ],
)
def test_an_offer_the_catalogue_cannot_honour_stops_the_worker(
    monkeypatch: pytest.MonkeyPatch, images: dict[str, str]
) -> None:
    import json

    from tranibor_orchestrator.config import OrchestratorSettings

    monkeypatch.setenv("TRANIBOR_SANDBOX_SERVICE_IMAGES", json.dumps(images))
    with pytest.raises(ValidationError, match="TRANIBOR_SANDBOX_SERVICE_IMAGES"):
        OrchestratorSettings()


# --- A step's own services (amendment of 2026-12-22) -------------------------------------------------------

BROWSER = "harbor.example/mcr/playwright"


async def test_a_step_s_own_browser_is_started_beside_it_alone(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    _offer(monkeypatch, {"playwright": BROWSER, "postgres": PROXY})
    spec = await _started(setup, step=["playwright:1.66.1"])
    assert [(s.name, s.image) for s in spec.services] == [("playwright", f"{BROWSER}:v1.66.1-noble")]
    assert spec.env["BROWSER_CDP_URL"] == "http://127.0.0.1:9222"
    assert "TEST_DATABASE_URL" not in spec.env, "the project declares no database"


async def test_a_step_s_services_join_its_project_s(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    await _declare(setup, ["postgres:16", "playwright:1.60.0"])
    _offer(monkeypatch, {"playwright": BROWSER, "postgres": PROXY})
    spec = await _started(setup, step=["playwright:1.66.1"])
    assert [(s.name, s.image) for s in spec.services] == [
        ("postgres", f"{PROXY}:16"),
        ("playwright", f"{BROWSER}:v1.66.1-noble"),
    ], "one browser, at the step's version"
    assert {"TEST_DATABASE_URL", "BROWSER_CDP_URL"} <= set(spec.env)


def test_the_interpreter_hands_start_run_the_services_its_step_declares() -> None:
    from tranibor_contracts.workflow import Workflow
    from tranibor_core import WorkflowEngine
    from tranibor_orchestrator.workflows.interpreter_parts.stages import _start_input

    workflow = Workflow.model_validate(
        {
            "apiVersion": "tranibor/v1",
            "kind": "Workflow",
            "metadata": {"name": "ui", "version": 1},
            "actors": {
                "dev": {"type": "agent", "role": "implement"},
                "looker": {"type": "agent", "role": "verify", "services": ["playwright:1.66.1"]},
            },
            "states": {"a": {"display": "A"}, "b": {"display": "B"}, "c": {"display": "C", "terminal": True}},
            "transitions": [
                {"id": "t-dev", "from": "a", "to": "b", "by": "dev"},
                {"id": "t-look", "from": "b", "to": "c", "by": "looker"},
            ],
        }
    )
    engine = WorkflowEngine(workflow)
    params = type("P", (), {"project_id": "p", "work_item_id": "w"})()
    prepared = {"stage_input": {"run_id": "r"}}
    dev, look = workflow.transitions
    assert "services" not in _start_input(params, engine, dev, prepared), "a recorded input does not change"
    assert _start_input(params, engine, look, prepared)["services"] == ["playwright:1.66.1"]
    assert engine.services_of(look) == ["playwright:1.66.1"] and engine.services_of(dev) == []
