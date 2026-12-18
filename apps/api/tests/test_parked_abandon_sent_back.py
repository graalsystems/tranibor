"""The abandon step of a work item a failed step parked: it says why, and sending it back replays that step.

On prod, 2026-12-18 (LEARNING-53): the triage of a security finding failed twice, its gateway key expired
while the run waited in a blocked queue. Its attempts spent, the step escalated to `needs_human`, which left
one open request: the abandon step's, "Approve the move to Abandoned?", with nothing to say why. Sending it
back went to the workflow as it is (no `on_reject`): the work item stayed where it stood and the same
request came back. Approving abandoned a valid finding. Only "Replay the stage", elsewhere on the page,
did what the person meant.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .test_escalation_decisions import WORKFLOW, _open, _signals

FAILURE = (
    "`result.json` is missing: write it before you finish. — the gateway answers the run's key 401: "
    "expired_key: Authentication Error - Expired Key."
)


async def _parked_by_a_failure(
    client: AsyncClient, project: dict[str, Any], *, says_where_it_resumes: bool = True
) -> tuple[str, str]:
    """A work item whose `t-implement` failed until it escalated: its failed run, the `state_changed` event
    of its arrival in `needs_human` (with where it resumes, as the interpreter writes it since S22-41), and
    the abandon step's request, the only one open."""
    from tranibor_api.db.models import HumanRequest, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import persist_event
    from tranibor_contracts import EventType
    from tranibor_core import utcnow

    pid = project["id"]
    saved = await client.put(f"/api/v1/projects/{pid}/workflows/escalating", json={"yaml": WORKFLOW})
    assert saved.status_code == 200, saved.text
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "Bound the zip's central directory", "workflow": "escalating"},
    )
    assert created.status_code == 201, created.text
    item_id = str(created.json()["id"])
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        item.state = "needs_human"
        session.add(
            Run(id=f"{item_id}-t-implement-2", work_item_id=item_id, project_id=pid, stage_role="implementer",
                attempt=2, status="failed", transition_id="t-implement",
                result={"status": "failed", "summary": FAILURE, "reason": "invalid_result"})
        )  # fmt: skip
        parked = {"parked": ["needs_human", "implementing", "t-implement"]} if says_where_it_resumes else {}
        await persist_event(
            session,
            EventType.WORKITEM_STATE_CHANGED,
            project_id=pid,
            work_item_id=item_id,
            subject=item.tracker_key,
            project_slug=project["slug"],
            **{"from": "implementing", "to": "needs_human", "reason": "invalid_result", **parked},
        )
        abandon = HumanRequest(
            work_item_id=item_id,
            project_id=pid,
            transition_id="t-abandon",
            kind="approval",
            payload={"summary": "Approve the move to Abandoned?", "gives_up": True},
            requested_at=utcnow(),
        )
        session.add(abandon)
        await session.flush()
        return item_id, str(abandon.id)


async def _documents(item_id: str) -> dict[str, Any]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        return dict(item.documents or {})


async def test_sending_back_the_abandon_step_replays_the_step_that_parked_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, abandon = await _parked_by_a_failure(client, project)

    sent = await client.post(
        f"/api/v1/work-items/{item_id}/decisions",
        json={"kind": "reject", "request_id": abandon, "reason": "the key expired in the queue, try again"},
    )

    assert sent.status_code == 202, sent.text
    signals = _signals()
    assert [name for name, _ in signals] == ["control"], "the send-back never reaches the abandon step"
    assert signals[0][1]["action"] == "rerun_stage"
    assert await _open(item_id) == []
    answer = (await _documents(item_id))["human_answer"]
    assert "the key expired in the queue, try again" in answer
    assert "expired_key" in answer, "the replayed agent reads what failed, not only the person's words"


async def test_a_send_back_without_a_reason_replays_without_an_answer(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, abandon = await _parked_by_a_failure(client, project)

    sent = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "reject", "request_id": abandon}
    )

    assert sent.status_code == 202, sent.text
    assert [p["action"] for name, p in _signals() if name == "control"] == ["rerun_stage"]
    assert "human_answer" not in await _documents(item_id)


async def test_approving_still_abandons(client: AsyncClient, project: dict[str, Any]) -> None:
    item_id, abandon = await _parked_by_a_failure(client, project)

    approved = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": abandon}
    )

    assert approved.status_code == 202, approved.text
    signals = _signals()
    assert [name for name, _ in signals] == ["human_decision"]
    assert signals[0][1]["approved"] is True


async def test_a_work_item_nothing_parked_is_sent_back_as_before(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """Moved to `needs_human` by a person, or before escalations said where they resume: there is no step to
    replay, and the send-back goes to the workflow as it always did."""
    item_id, abandon = await _parked_by_a_failure(client, project, says_where_it_resumes=False)

    sent = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "reject", "request_id": abandon}
    )

    assert sent.status_code == 202, sent.text
    assert [name for name, _ in _signals()] == ["human_decision"]


async def test_the_parked_step_is_read_with_its_failure(client: AsyncClient, project: dict[str, Any]) -> None:
    """What the abandon step's request carries (`parked`), for the screen to say why the work item waits."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import work_item_workflow, workflow_model
    from tranibor_api.services.pending_requests import parked_stage

    item_id, _ = await _parked_by_a_failure(client, project)
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        parked = await parked_stage(session, item, workflow_model(await work_item_workflow(session, item)))

    assert parked is not None
    assert parked.payload() == {
        "transition": "t-implement",
        "stage": "Implementing → Done",
        "reason": "invalid_result",
        "run_id": f"{item_id}-t-implement-2",
        "summary": FAILURE,
    }
