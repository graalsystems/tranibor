"""The run records the model and the effort a stage applied; the version's model wins (ADR 0127 §4, S91-21).

`prepare_stage` resolves the model and the effort once, writes them on the run row (`runs.model`,
`runs.effort`) and the console reads them back. Two rules are pinned here, at run time, where the console's
cards cannot see them: the agent version's model replaces the workflow actor's (ADR 0127 §4), and the step's
effort replaces the version's (ADR 0255 §2); an effort the model cannot take is recorded as `auto`.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture
from .kits.registry_agent import agent_stage_plan, install_agent

pytestmark = pytest.mark.asyncio


async def _version_sets(setup: Fixture, **spec: Any) -> None:
    """Replaces what the installed version sets: `model=None` drops its model (the kit writes one)."""
    from sqlalchemy import select
    from tranibor_api.db.models import AgentVersion
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        version = (await session.execute(select(AgentVersion))).scalars().one()
        merged = {**version.spec, **spec}
        version.spec = {k: v for k, v in merged.items() if v is not None}


async def _run_of(setup: Fixture, plan: dict[str, Any]) -> Any:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    prepared = await prepare_stage(plan)
    async with session_scope(orgs="*") as session:
        run = await session.get(Run, prepared["run_id"])
        assert run is not None
        return run


async def _prepared(setup: Fixture, *, version: dict[str, Any] | None = None, **plan: Any) -> Any:
    await install_agent(setup)
    await _version_sets(setup, **(version or {}))
    return await _run_of(setup, agent_stage_plan(setup, agent="coordinateur", **plan))


async def test_the_run_keeps_the_effort_the_version_asks_for(setup: Fixture) -> None:
    run = await _prepared(setup, version={"effort": "high"})
    assert run.effort == "high"


async def test_the_steps_effort_replaces_the_versions(setup: Fixture) -> None:
    run = await _prepared(setup, version={"effort": "high"}, effort="low")
    assert run.effort == "low"


async def test_a_run_that_asks_for_no_effort_records_auto(setup: Fixture) -> None:
    run = await _prepared(setup)
    assert run.effort == "auto"


async def test_a_model_that_cannot_reason_records_auto_not_what_was_asked(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_core.domain import GatewayModel
    from tranibor_orchestrator.activities import stage

    async def catalogue(bundle: Any) -> list[GatewayModel]:
        return [
            GatewayModel(
                model_name="platform/standard",
                litellm_model="anthropic/claude-sonnet-4-6",
                provider="anthropic",
                supports_tool_calling=True,
                supports_reasoning=False,
            )
        ]

    monkeypatch.setattr(stage, "_gateway_catalogue", catalogue)
    run = await _prepared(setup, version={"effort": "high"})
    assert run.effort == "auto", "the console must show what ran, not what was configured"


async def test_the_versions_model_replaces_the_actors(setup: Fixture) -> None:
    run = await _prepared(setup, version={"model": "profile:cheap"}, model_request="profile:strong")
    assert run.model == "platform/cheap"


async def test_the_actors_model_serves_a_version_that_names_none(setup: Fixture) -> None:
    run = await _prepared(setup, version={"model": None}, model_request="profile:strong")
    assert run.model == "platform/strong"


async def test_a_versions_by_size_yields_to_the_model_the_step_names(setup: Fixture) -> None:
    """#3208, ADR 0127 amended 2026-12-17: `profile:by_size` is the default rule, no choice of the version's,
    so a step that asks for `profile:cheap` runs on it, as with a version that names no model."""
    run = await _prepared(setup, version={"model": "profile:by_size"}, model_request="profile:cheap")
    assert run.model == "platform/cheap"


async def test_a_versions_by_size_serves_a_step_that_names_none(setup: Fixture) -> None:
    run = await _prepared(setup, version={"model": "profile:by_size"})
    assert run.model == "platform/standard", "an M item on the size rule"
