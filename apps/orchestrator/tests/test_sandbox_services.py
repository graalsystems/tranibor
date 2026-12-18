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


async def _started(setup: Fixture) -> Any:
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
    await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": str(plan["run_id"]),
            "stage_input": plan["stage_input"],
        }
    )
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
