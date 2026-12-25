"""No key is minted for a model the organisation opens to another project (S106-41, ADR 0384).

`prepare_stage` resolves the model for the project's row, and `mint_run_key` reads the grants again: one
removed between the two stops the run before a key exists.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import delete
from temporalio.exceptions import ApplicationError

from .conftest import Fixture
from .kits.stage_start import _prepare, _start

pytestmark = pytest.mark.asyncio

MODEL = "platform/standard"


async def _closed_model(setup: Fixture, *granted: str) -> None:
    """`platform/standard` not enabled, granted to the projects named (`here`, `elsewhere`); the project
    names it in a profile of its own, which a grant serves (a tier never does)."""
    from tranibor_api.db.models import ModelCatalogueRow, Project
    from tranibor_api.db.models.gateway import ModelCatalogueGrantRow
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        other = Project(org_id=project.org_id, slug="other-api", name="Other", config={})
        session.add(other)
        row = ModelCatalogueRow(
            org_id=project.org_id,
            model_name=MODEL,
            display_name=MODEL,
            source="gateway",
            enabled=False,
            allowed_roles=[],
            usages=["agent"],
            notes="",
            gateway_facts={"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002},
        )
        session.add(row)
        await session.flush()
        ids = {"here": project.id, "elsewhere": other.id}
        for where in granted:
            session.add(
                ModelCatalogueGrantRow(
                    org_id=project.org_id,
                    entry_id=row.id,
                    project_id=ids[where],
                    granted_by="ada",
                    granted_at=utcnow(),
                )
            )
        profiles = {"profiles": {"standard": {"litellm_model": MODEL}}}
        project.config = {**project.config, "models": profiles}


async def test_a_model_granted_to_another_project_stops_the_stage_without_a_key(setup: Fixture) -> None:
    await _closed_model(setup, "elsewhere")
    with pytest.raises(ApplicationError) as refused:
        await _prepare(setup)
    assert refused.value.non_retryable
    assert "enabled for other projects only" in str(refused.value)
    assert setup.adapters.gateway.keys == {}, "no key was minted"


async def test_a_model_granted_to_this_project_runs_under_one_key(setup: Fixture) -> None:
    await _closed_model(setup, "here")
    plan: dict[str, Any] = await _prepare(setup)
    await _start(setup, plan)
    (key,) = setup.adapters.gateway.keys.values()
    assert key.models == [MODEL]


async def test_a_grant_removed_after_the_step_was_prepared_mints_nothing(setup: Fixture) -> None:
    from tranibor_api.db.models.gateway import ModelCatalogueGrantRow
    from tranibor_api.db.session import session_scope

    await _closed_model(setup, "here")
    plan = await _prepare(setup)
    async with session_scope(orgs="*") as session:
        await session.execute(delete(ModelCatalogueGrantRow))
    with pytest.raises(ApplicationError) as refused:
        await _start(setup, plan)
    assert "is disabled" in str(refused.value)
    assert setup.adapters.gateway.keys == {}, "no key was minted"
