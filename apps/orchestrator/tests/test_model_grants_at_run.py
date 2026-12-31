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
from .kits.catalogue import MODEL, catalogue_model
from .kits.stage_start import _prepare, _start

pytestmark = pytest.mark.asyncio


async def test_a_model_granted_to_another_project_stops_the_stage_without_a_key(setup: Fixture) -> None:
    await catalogue_model(setup, "elsewhere")
    with pytest.raises(ApplicationError) as refused:
        await _prepare(setup)
    assert refused.value.non_retryable
    assert "enabled for other projects only" in str(refused.value)
    assert setup.adapters.gateway.keys == {}, "no key was minted"


async def test_a_model_granted_to_this_project_runs_under_one_key(setup: Fixture) -> None:
    await catalogue_model(setup, "here")
    plan: dict[str, Any] = await _prepare(setup)
    await _start(setup, plan)
    (key,) = setup.adapters.gateway.keys.values()
    assert key.models == [MODEL]


async def test_a_grant_removed_after_the_step_was_prepared_mints_nothing(setup: Fixture) -> None:
    from tranibor_api.db.models.gateway import ModelCatalogueGrantRow
    from tranibor_api.db.session import session_scope

    await catalogue_model(setup, "here")
    plan = await _prepare(setup)
    async with session_scope(orgs="*") as session:
        await session.execute(delete(ModelCatalogueGrantRow))
    with pytest.raises(ApplicationError) as refused:
        await _start(setup, plan)
    assert "is disabled" in str(refused.value)
    assert setup.adapters.gateway.keys == {}, "no key was minted"
