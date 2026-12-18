# SPDX-License-Identifier: Apache-2.0
"""The policy's diff bound by size reaches the guarantee and the agent (`delivery.scope.max_diff_*` as a
table by size, `delivery.scope.diff_exclude`, `delivery.diff_bound`).

Found in production: a work item approved at size L implemented its specification and was refused at
"3244 lines changed > 3000", 202 of them a regenerated `uv.lock`, after the work was done and paid for;
the agent had not been told the bound. Here the provider reads the bound for the work item's size, the
guarantee leaves the lock file out, and the step's stage input tells the agent the same bound."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts.delivery import RepoConfig
from tranibor_testkit.orchestrator import Fixture

pytestmark = pytest.mark.asyncio

REPOSITORY = "northwind/billing-api"
BRANCH = f"{RepoConfig.model_fields['branch_prefix'].default}123"  # the default prefix
CHANGE = [("src/orders/total.py", 1900, 300), ("tests/orders/test_total.py", 1080, 0), ("uv.lock", 150, 52)]
SIZED = {"max_diff_files": 60, "max_diff_lines": {"S": 800, "M": 1500, "L": 4000, "XL": 8000}}


async def _scene(setup: Fixture, scope: dict[str, Any], size: str | None) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy, policy_model
    from tranibor_contracts.delivery import DiffBounds

    async with session_scope() as session:
        row = await active_policy(session, setup.project_id)
        assert row is not None
        policy = policy_model(row)
        policy.delivery.scope = DiffBounds.model_validate(scope)
        row.json_doc = policy.model_dump(mode="json", exclude_none=True)
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.size = size
    setup.adapters.scm.set_diff(REPOSITORY, "main", BRANCH, CHANGE)


async def _size_verdict(setup: Fixture, params: dict[str, Any] | None = None) -> dict[str, Any]:
    from tranibor_orchestrator.activities.gates import evaluate_gates

    gate = {"name": "diff_size_max", **({"params": params} if params else {})}
    payload = {"project_id": setup.project_id, "work_item_id": setup.work_item_id, "gates": [gate]}
    [verdict] = await evaluate_gates(payload)
    return verdict


async def test_a_size_l_work_item_is_held_to_the_policy_s_bound_for_l(setup: Fixture) -> None:
    await _scene(setup, SIZED, "L")

    verdict = await _size_verdict(setup)

    assert verdict["passed"], verdict
    assert verdict["detail"] == (
        "2 files ≤ 60 / 3280 lines ≤ 4000 for size L (the policy's bound); "
        "202 lines of 1 generated file not counted: uv.lock"
    )


async def test_the_same_change_on_a_size_m_work_item_is_refused_naming_its_bound(setup: Fixture) -> None:
    await _scene(setup, SIZED, "M")

    verdict = await _size_verdict(setup)

    assert not verdict["passed"]
    assert verdict["detail"].startswith("3280 lines changed > 1500 for size M (the policy's bound)")


async def test_a_plain_policy_number_keeps_its_meaning_and_the_lock_file_is_still_left_out(
    setup: Fixture,
) -> None:
    await _scene(setup, {"max_diff_lines": 3000}, "L")

    verdict = await _size_verdict(setup)

    assert not verdict["passed"]
    assert verdict["detail"] == (
        "3280 lines changed > 3000 for size L (the policy's bound); "
        "202 lines of 1 generated file not counted: uv.lock"
    )


async def test_a_workflow_that_writes_its_numbers_is_named_with_the_policy_s(setup: Fixture) -> None:
    """The production case after the policy was raised: the declaration's 3000 holds, and says so."""
    await _scene(setup, SIZED, "L")

    verdict = await _size_verdict(setup, {"files": 60, "lines": 3000})

    assert not verdict["passed"]
    assert verdict["detail"].startswith(
        "3280 lines changed > 3000 for size L "
        "(the workflow's declaration; the policy says 60 files / 4000 lines)"
    )


async def test_the_implementing_step_is_told_the_bound_for_its_size(setup: Fixture) -> None:
    from tranibor_contracts.delivery import DEFAULT_DIFF_EXCLUDE
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _scene(setup, SIZED, "L")
    plan = {
        "project_id": setup.project_id,
        "work_item_id": setup.work_item_id,
        "transition_id": "t-implement",
        "role": "implement",
        "from_state": "ready",
        "to_state": "in_progress",
        "actor": "dev",
        "attempt": 1,
    }

    stage_input = (await prepare_stage(plan))["stage_input"]

    assert stage_input["delivery"]["diff_bound"] == {
        "files": 60,
        "lines": 4000,
        "size": "L",
        "exclude": list(DEFAULT_DIFF_EXCLUDE),
    }
