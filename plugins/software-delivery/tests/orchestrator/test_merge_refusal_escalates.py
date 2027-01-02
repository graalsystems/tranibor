# SPDX-License-Identifier: Apache-2.0
"""A merge refused as `HeadMoved` or `MergeUnpinned` escalates the work item (TRANIBOR-11, ADR TRANIBOR-11).

Both used to fail the interpreter and leave the work item dead until a person started it again. They
now escalate through the same machinery as the other typed refusals, behind `merge-refusal-escalates`.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError

pytestmark = pytest.mark.asyncio


async def test_the_wire_types_are_defined_once_and_keep_their_values() -> None:
    from tranibor_core import step_effects
    from tranibor_software_delivery import source_control

    assert source_control.HEAD_MOVED is step_effects.HEAD_MOVED
    assert source_control.MERGE_UNPINNED is step_effects.MERGE_UNPINNED
    # Wire values: they are in recorded histories.
    assert step_effects.HEAD_MOVED == "HeadMoved"
    assert step_effects.MERGE_UNPINNED == "MergeUnpinned"


# ───────────────────────── what the interpreter does with the refusal ─────────────────────────

REPOSITORY = "northwind/billing-api"
BRANCH = "tranibor/123"
#: A workflow whose merge has nowhere to escalate to: no `on_fail`, and no `on_question` default.
MERGE_WITHOUT_TARGET = """\
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: merge-without-target
  version: 1
  description: A pull request waits for its merge, which has nowhere to escalate to.
actors:
  owner: { type: human, group: product-owners, sla_hours: 24 }
  ci: { type: system }
states:
  inbox: { display: To triage, kind: wait, tracker: { status: Todo, label: "tranibor:inbox" } }
  pr_open: { display: PR open, kind: wait, tracker: { status: In review } }
  merged: { display: Merged, terminal: true, tracker: { status: Done } }
  abandoned: { display: Abandoned, terminal: true, tracker: { status: Cancelled } }
transitions:
  - id: t-hand-over
    from: inbox
    to: pr_open
    by: owner
  - id: t-merge
    from: pr_open
    to: merged
    by: ci
    gates: [ci_green]
    does: merge_pr
  - id: t-abandon
    from: inbox
    to: abandoned
    by: owner
    timeout_hours: 168
"""


def _refusing(asked: list[dict[str, Any]], error: Any) -> Any:
    """`enqueue_merge`, replaced: it records the ask, then raises `error()`."""
    from temporalio import activity

    @activity.defn(name="enqueue_merge")
    async def refused(payload: dict[str, Any]) -> dict[str, Any]:
        asked.append(payload)
        raise error()

    return refused


def _refusal(wire: str) -> Any:
    return lambda: ApplicationError(f"refused as {wire}: nothing was merged", type=wire, non_retryable=True)


def _script_to_the_pull_request(setup: Any) -> None:
    from tranibor_testkit.interpreter import scripted
    from tranibor_testkit.orchestrator import stage_result

    scripted(
        setup.adapters,
        stage_result("spec written", outputs={"size": "M", "risk": "low", "spec_markdown": "## Spec"}),
        stage_result("implemented", artifacts={"branch": BRANCH, "commits": ["fix(orders): credits"]}),
        stage_result("verified"),
    )
    setup.adapters.cd.set_health("billing-api", "Healthy")


async def _gates_pass(handle: Any, setup: Any) -> None:
    """`default-simple` from its spec to the merge: approved, the pull request open, green and reviewed."""
    from tranibor_testkit.interpreter import pr_ref, wait_state

    await wait_state(handle, "awaiting_spec_approval")
    await handle.signal("human_decision", {"approved": True, "decided_by": "augustin", "kind": "approval"})
    await wait_state(handle, "pr_open")
    setup.adapters.scm.set_checks(pr_ref(setup), "success")
    setup.adapters.scm.submit_review(pr_ref(setup), "marie", "approved")
    for number, event in enumerate(("scm.check.completed", "scm.pr.review_submitted")):
        payload = {"conclusion": "success"} if number == 0 else {"state": "approved"}
        await handle.signal(
            "inbound", {"type": event, "source": "github", "delivery_id": f"d{number}", "payload": payload}
        )


async def _requests(setup: Any, reason: str) -> list[Any]:
    from tranibor_testkit.escalation import requests_of

    return [r for r in await requests_of(setup) if (r.payload or {}).get("reason") == reason]


async def _parked(handle: Any) -> None:
    from tranibor_testkit.interpreter import wait_state, wait_until

    await wait_state(handle, "needs_human")
    await wait_until(handle, "the work item waits for a person", lambda s: s["pending_request"])
    description = await handle.describe()
    assert description.status is not None and description.status.name == "RUNNING", "parked, not failed"


async def _fails(handle: Any, setup: Any) -> Any:
    """The interpreter fails with the activity's error: the work item is not escalated, nothing asked."""
    from temporalio.client import WorkflowFailureError
    from tranibor_testkit.escalation import requests_of
    from tranibor_testkit.interpreter import ticket

    with pytest.raises(WorkflowFailureError):
        # Bounded: a work item that escalated would wait for a person, not end.
        await asyncio.wait_for(handle.result(), timeout=120)
    item = await ticket(setup)
    assert item.failure is not None and item.failure["activity"] == "enqueue_merge"
    # The spec approval earlier in the run is a request too: only an escalation carries a `reason`.
    assert [r for r in await requests_of(setup) if (r.payload or {}).get("reason")] == []
    assert setup.adapters.scm.merge_queue == [] and setup.adapters.scm.merged_at == {}
    return item


async def test_a_connector_that_cannot_name_a_commit_escalates_the_work_item(
    setup: Any, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`MergeUnpinned` from the real `enqueue_merge`: nothing merged, the interpreter does not fail, the
    work item waits in `needs_human` with a request whose reason is `merge_unpinned`."""
    from tranibor_testkit.interpreter import start

    scm = setup.adapters.scm
    monkeypatch.setattr(scm, "capabilities", frozenset())
    _script_to_the_pull_request(setup)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _gates_pass(handle, setup)
        await _parked(handle)
        assert scm.merge_queue == [] and scm.merged_at == {}
        refused = await _requests(setup, "merge_unpinned")
        assert len(refused) == 1 and refused[0].kind == "approval"
        question = refused[0].payload["question"]
        assert "merge_at_commit" in question and "Replay the stage" in question
        assert "mark_agent_ready" not in question
        await handle.signal("control", {"action": "stop"})
        await handle.result()


@pytest.mark.parametrize(
    ("wire", "reason"), [("HeadMoved", "head_moved"), ("MergeUnpinned", "merge_unpinned")]
)
async def test_each_typed_refusal_escalates_with_its_reason(
    setup: Any, temporal_env: Any, wire: str, reason: str
) -> None:
    """Whatever the cause (a pull request with no head commit raises `MergeUnpinned` too), the interpreter
    escalates on the wire type, once: the merge is not retried."""
    from tranibor_testkit.interpreter import start
    from tranibor_testkit.workers import worker_with

    asked: list[dict[str, Any]] = []
    _script_to_the_pull_request(setup)
    async with worker_with(temporal_env, {"enqueue_merge": _refusing(asked, _refusal(wire))}):
        handle = await start(temporal_env, setup)
        await _gates_pass(handle, setup)
        await _parked(handle)
        assert len(asked) == 1
        refused = await _requests(setup, reason)
        assert len(refused) == 1 and f"refused as {wire}" in refused[0].payload["question"]
        await handle.signal("control", {"action": "stop"})
        await handle.result()


@pytest.mark.parametrize("wire", ["HeadMoved", "MergeUnpinned"])
async def test_a_merge_with_nowhere_to_escalate_still_fails_the_interpreter(
    setup: Any, temporal_env: Any, wire: str
) -> None:
    """Escalating would land on the merge's own state, and the same refusal would come back forever: the
    interpreter fails with the activity's error, as before, and no request is created."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_testkit.interpreter import start
    from tranibor_testkit.workers import worker_with
    from tranibor_testkit.workflows import use_workflow

    await use_workflow(setup, MERGE_WITHOUT_TARGET)
    scm = setup.adapters.scm
    ref = await scm.open_pr(REPOSITORY, BRANCH, "main", "fix: credits", "body", False)
    scm.set_checks(ref, "success")
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.pr_url = ref.url
        item.state = "pr_open"
    asked: list[dict[str, Any]] = []
    async with worker_with(temporal_env, {"enqueue_merge": _refusing(asked, _refusal(wire))}):
        handle = await start(temporal_env, setup)
        item = await _fails(handle, setup)
    assert len(asked) == 1 and wire in str(item.failure)


@pytest.mark.parametrize(
    "error",
    [
        lambda: ApplicationError("a genuine bug", non_retryable=True),
        lambda: ApplicationError("another refusal", type="SomethingElse", non_retryable=True),
        lambda: ApplicationError("the forge answered 502", type="UpstreamError"),
    ],
    ids=["untyped", "another-type", "retryable"],
)
async def test_any_other_error_still_fails_the_interpreter(setup: Any, temporal_env: Any, error: Any) -> None:
    from tranibor_testkit.interpreter import start
    from tranibor_testkit.workers import worker_with

    asked: list[dict[str, Any]] = []
    _script_to_the_pull_request(setup)
    async with worker_with(temporal_env, {"enqueue_merge": _refusing(asked, error)}):
        handle = await start(temporal_env, setup)
        await _gates_pass(handle, setup)
        item = await _fails(handle, setup)
    assert item.state == "pr_open"


async def test_a_history_before_the_marker_still_fails(
    setup: Any, temporal_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run recorded before the marker answers no to `patched`: the refusal fails it, as then."""
    from tranibor_orchestrator.workflows import interpreter
    from tranibor_orchestrator.workflows.interpreter_parts.refusals import MERGE_REFUSAL_ESCALATES
    from tranibor_testkit.interpreter import start
    from tranibor_testkit.workers import worker_with

    assert MERGE_REFUSAL_ESCALATES == "merge-refusal-escalates"
    real = interpreter.workflow.patched
    monkeypatch.setattr(
        interpreter.workflow,
        "patched",
        lambda patch_id: False if patch_id == MERGE_REFUSAL_ESCALATES else real(patch_id),
    )
    asked: list[dict[str, Any]] = []
    _script_to_the_pull_request(setup)
    async with worker_with(temporal_env, {"enqueue_merge": _refusing(asked, _refusal("HeadMoved"))}):
        handle = await start(temporal_env, setup)
        await _gates_pass(handle, setup)
        item = await _fails(handle, setup)
    assert len(asked) == 1 and item.state == "pr_open"


def _activity_error(cause: BaseException) -> Any:
    from temporalio.exceptions import ActivityError

    error = ActivityError(
        "Activity task failed",
        scheduled_event_id=1,
        started_event_id=2,
        identity="worker",
        activity_type="enqueue_merge",
        activity_id="1",
        retry_state=None,
    )
    error.__cause__ = cause
    return error


async def test_only_the_two_typed_refusals_are_a_merge_refusal() -> None:
    from types import SimpleNamespace

    from tranibor_orchestrator.workflows.interpreter_parts.refusals import (
        MERGE_REFUSAL_ESCALATES,
        merge_refusal,
    )

    transition = SimpleNamespace(key="t-merge")
    for wire, kind in (("HeadMoved", "head_moved"), ("MergeUnpinned", "merge_unpinned")):
        refusal = merge_refusal(transition, _activity_error(_refusal(wire)()))
        assert refusal is not None
        assert refusal.types == frozenset({wire}) and refusal.kind == kind
        assert refusal.marker == MERGE_REFUSAL_ESCALATES
        assert f"refused as {wire}" in refusal.reason and "`t-merge`" in refusal.question
        assert "Replay the stage" in refusal.question and "mark_agent_ready" not in refusal.question
    for other in (
        ApplicationError("a bug", non_retryable=True),
        ApplicationError("elsewhere", type="MergeConflict", non_retryable=True),
        ApplicationError("partly", type="PartiallyMerged", non_retryable=True),
        RuntimeError("not even an application error"),
    ):
        assert merge_refusal(transition, _activity_error(other)) is None


async def test_the_workflow_without_a_target_publishes(setup: Any) -> None:
    from tranibor_testkit.workflows import use_workflow

    definition = await use_workflow(setup, MERGE_WITHOUT_TARGET)
    assert definition.name == "merge-without-target"
