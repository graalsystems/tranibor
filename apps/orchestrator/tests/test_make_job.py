"""A make (S97-08, ADR 0309 §5) is a job step in the `make` image: no model, no gateway key, a run token for
its own run, the task's budget, a bigger pod and an empty network, whatever the project or the organisation
opened. Another job keeps its network."""

from __future__ import annotations

import json
from typing import Any

import pytest
from tranibor_core.make import CPU, MEMORY
from tranibor_core.redaction import REDACTED
from tranibor_orchestrator.activities import stage as stage_activities

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

MAKE = "registry.example/tranibor-make@sha256:" + "b" * 64
OTHER = "registry.example/tranibor-quant@sha256:" + "c" * 64


def _plan(setup: Fixture, image: str) -> dict[str, Any]:
    return {
        "project_id": setup.project_id,
        "work_item_id": setup.work_item_id,
        "transition_id": f"t-make-{image}",
        "role": "make",
        "from_state": "inbox",
        "to_state": "done",
        "actor": "maker",
        "attempt": 1,
        "max_minutes": 10,
        "inputs": ["attachments"],
        "outputs": ["made"],
        "output_types": {"made": "json"},
        "job": {"command": ["tranibor-make"], "image": image},
    }


async def _rule(setup: Fixture, host: str, used_by: list[str]) -> None:
    """A host the organisation opened (`org_egress_rules`), for its runners when `used_by` says so."""
    from tranibor_api.db.models import OrgEgressRule, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        session.add(OrgEgressRule(org_id=project.org_id, host=host, used_by=used_by, status="allowed"))


@pytest.fixture
def images(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_orchestrator.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_JOB_IMAGES", json.dumps({"make": MAKE, "quant": OTHER}))
    reset_settings_cache()


async def _prepared_and_started(setup: Fixture, image: str) -> tuple[dict[str, Any], Any]:
    prepared = await stage_activities.prepare_stage(_plan(setup, image))
    await stage_activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "stage_input": prepared["stage_input"],
        }
    )
    return prepared["stage_input"], setup.adapters.executor.started[-1]


async def test_a_make_reaches_no_host_and_holds_no_key_in_a_bigger_pod(setup: Fixture, images: None) -> None:
    await _rule(setup, "a2a.example.test", ["runners"])
    stage_input, spec = await _prepared_and_started(setup, "make")

    permissions = stage_input["permissions"]
    assert permissions["allow_domains"] == [], "not the repository's host, not what the organisation opened"
    assert permissions["egress"] == "listed" and permissions["builtin_web_tools"] is False
    assert stage_input["job"]["image"] == MAKE and stage_input["gateway_key"] is None
    assert stage_input["budget"]["max_minutes"] == 10
    assert (spec.runner_image, spec.cpu, spec.memory) == (MAKE, CPU, MEMORY)
    assert spec.gateway_key is None and setup.adapters.gateway.keys == {}, "nothing in it calls a model"
    assert spec.run_token and spec.run_token != REDACTED, "its own run's token, to fetch inputs and report"


async def test_another_job_keeps_the_network_and_the_pod_it_had(setup: Fixture, images: None) -> None:
    await _rule(setup, "a2a.example.test", ["runners"])
    stage_input, spec = await _prepared_and_started(setup, "quant")

    assert "a2a.example.test" in stage_input["permissions"]["allow_domains"]
    assert (spec.runner_image, spec.cpu, spec.memory) == (OTHER, "1", "2Gi")


async def _with_fields(setup: Fixture, fields: dict[str, Any]) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.fields = fields


async def test_a_make_whose_recipe_names_tools_is_offered_the_bridge_and_nothing_else(
    setup: Fixture, images: None
) -> None:
    """ADR 0334 §2 (S102-02): the runner serves the bridge only to a `make` job whose recipe names tools; its
    network stays empty."""
    tools = [{"connector": "ledger", "operations": ["list_expenses"]}]
    await _with_fields(setup, {"question": "q", "script": "print(1)", "tools": tools})
    stage_input, _ = await _prepared_and_started(setup, "make")
    assert stage_input["tools"]["scripts"] == {"max_concurrent_calls": 4}
    assert stage_input["permissions"]["allow_domains"] == [] and stage_input["job"]["tools"] == {}


async def test_no_bridge_for_a_make_without_tools_nor_for_another_job(setup: Fixture, images: None) -> None:
    from tranibor_orchestrator.activities.job import recipe_bridge

    await _with_fields(setup, {"question": "q", "script": "print(1)"})
    stage_input, _ = await _prepared_and_started(setup, "make")
    assert (stage_input.get("tools") or {}).get("scripts") is None
    tools = [{"connector": "ledger", "operations": ["list_expenses"]}]
    assert recipe_bridge(False, {"tools": tools}).scripts is None, "another job is never offered it"
    assert recipe_bridge(True, {"tools": "ledger__list_expenses"}).scripts is None, "not a recipe's tools"
    assert recipe_bridge(True, {"tools": tools}).scripts is not None
