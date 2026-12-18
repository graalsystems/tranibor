# SPDX-License-Identifier: Apache-2.0
"""A merge the forge refuses on a conflict with the base branch follows the workflow (ADR 0315).

LEARNING-40 (17/12): GitHub answered 405 "Pull Request has merge conflicts" to the merge of an approved,
green pull request, and the error failed the work item's interpreter. The work item stood "dead" until a
person merged the base branch by hand and restarted it. The refusal is now typed (`MergeConflict`), the
conflict is written where the next step reads it (`merge_conflict`), and the interpreter judges it as a
failing `mergeable` guarantee: the work item follows its merge transition's `on_fail`.

Played on `FakeScm`, whose pull request is refused while it says it is not mergeable.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_testkit.interpreter import pr_ref as _pr_ref
from tranibor_testkit.interpreter import query_status, scripted, start
from tranibor_testkit.interpreter import ticket as _ticket
from tranibor_testkit.interpreter import wait_state as _wait_state
from tranibor_testkit.orchestrator import Fixture, stage_result
from tranibor_testkit.workers import worker_with

pytestmark = pytest.mark.asyncio

REPOSITORY = "northwind/billing-api"
BRANCH = "choregos/123"


def _ids(setup: Fixture) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id}


async def _open_pull_request(setup: Fixture) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    scm = setup.adapters.scm
    ref = await scm.open_pr(REPOSITORY, BRANCH, "main", "fix: credits", "body", False)
    scm.set_checks(ref, "success")
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.pr_url = ref.url
        item.state = "pr_open"
    return ref


async def test_a_conflicting_pull_request_is_a_typed_refusal_that_names_the_conflict(setup: Fixture) -> None:
    from tranibor_core.dsl.flow import MERGE_CONFLICT_DOCUMENT
    from tranibor_core.step_effects import MERGE_CONFLICT
    from tranibor_software_delivery.source_control import enqueue_merge

    scm = setup.adapters.scm
    ref = await _open_pull_request(setup)
    scm.prs[(REPOSITORY, ref.number)].mergeable = False

    with pytest.raises(ApplicationError) as refused:
        await enqueue_merge(_ids(setup))
    assert refused.value.type == MERGE_CONFLICT and refused.value.non_retryable
    assert "`main`" in str(refused.value) and "nothing was merged" in str(refused.value)
    assert scm.merged_at == {}

    written = ((await _ticket(setup)).documents or {})[MERGE_CONFLICT_DOCUMENT]
    assert ref.url in written and "`main`" in written
    assert "already merged into the work branch" in written

    # Resolved (the base branch merged into the work branch), it merges, and the conflict is erased.
    scm.prs[(REPOSITORY, ref.number)].mergeable = True
    merged = await enqueue_merge(_ids(setup))
    assert merged["enqueued"] is True
    assert MERGE_CONFLICT_DOCUMENT not in ((await _ticket(setup)).documents or {})


async def test_only_a_held_conflict_reaches_the_runner_as_an_input() -> None:
    """A step that declares `merge_conflict` merges the base branch only while a refused merge left one."""
    from tranibor_orchestrator.activities.stage import held_inputs

    declared = ["spec_markdown", "merge_conflict"]
    assert held_inputs(declared, {}) == ["spec_markdown"]
    assert held_inputs(declared, {"merge_conflict": ""}) == ["spec_markdown"]
    assert held_inputs(declared, {"merge_conflict": "conflicts with `main`"}) == declared


async def test_a_conflict_at_the_merge_follows_on_fail_instead_of_failing_the_work_item(
    setup: Fixture, temporal_env: Any
) -> None:
    """`default-simple` up to its merge, whose pull request conflicts with `main`: the interpreter does
    not fail. The work item follows `t-merge`'s `on_fail` (`in_progress`), its steps run again, and once
    the conflict is gone the pull request merges."""
    from tranibor_software_delivery.source_control import enqueue_merge

    scm = setup.adapters.scm
    asked: list[dict[str, Any]] = []
    from temporalio import activity

    @activity.defn(name="enqueue_merge")
    async def merge_that_conflicts_once(payload: dict[str, Any]) -> dict[str, Any]:
        """The first merge meets a conflict with `main`; the steps after `on_fail` resolve it."""
        asked.append(payload)
        pr = scm.prs[(REPOSITORY, _pr_ref(setup).number)]
        pr.mergeable = len(asked) > 1
        return await enqueue_merge(payload)

    scripted(
        setup.adapters,
        stage_result("spec written", outputs={"size": "M", "risk": "low", "spec_markdown": "## Spec"}),
        stage_result("implemented", artifacts={"branch": BRANCH, "commits": ["fix(orders): credits"]}),
        stage_result("verified"),
        # After the conflict: `in_progress` → `verifying` again, then the pull request is open again.
        stage_result("verified again"),
    )

    async def green_and_approved(handle: Any, round_: int) -> None:
        scm.set_checks(_pr_ref(setup), "success")
        scm.submit_review(_pr_ref(setup), "marie", "approved")
        for number, event in enumerate(("scm.check.completed", "scm.pr.review_submitted")):
            payload = {"conclusion": "success"} if number == 0 else {"state": "approved"}
            await handle.signal(
                "inbound",
                {
                    "type": event,
                    "source": "github",
                    "delivery_id": f"d{round_}-{number}",
                    "payload": payload,
                },
            )

    async with worker_with(temporal_env, {"enqueue_merge": merge_that_conflicts_once}):
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal(
            "human_decision", {"approved": True, "decided_by": "augustin", "kind": "approval"}
        )
        await _wait_state(handle, "pr_open")
        await green_and_approved(handle, 1)

        # The checks and the review stay green on the same head: the pull request merges at once.
        result = await asyncio.wait_for(handle.result(), timeout=120)
        status = await query_status(handle)

    assert result["state"] == "merged"
    assert status["attempts"]["t-merge"] == 2 and status["attempts"]["t-verify"] == 2, (
        "the work item went back through `on_fail` (`in_progress`), verified and merged again"
    )
    assert len(asked) == 2, "the conflict was not retried as an outage"
    assert scm.merged_at and list(scm.merged_at) == [(REPOSITORY, _pr_ref(setup).number)]
    item = await _ticket(setup)
    assert item.failure is None, "the interpreter never failed"
