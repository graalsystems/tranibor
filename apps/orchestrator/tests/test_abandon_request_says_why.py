"""The abandon step of a work item a failed step parked says which step and why (LEARNING-53).

A step that fails until its attempts are spent parks its work item in `needs_human` without a request of its
own: the abandon step's request is then all a person sees. It read "Approve the move to Abandoned?" and
nothing else, after two triage runs lost to a gateway key that expired in a blocked queue. It now carries
the step that parked the work item, the reason and the failed run's summary (`parked`).
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

FAILURE = "the gateway answers the run's key 401: expired_key"

WORKFLOW: dict[str, Any] = {
    "apiVersion": "tranibor/v1",
    "kind": "Workflow",
    "metadata": {"name": "triage", "version": 1},
    "initial": "inbox",
    "actors": {
        "triager": {"type": "agent", "role": "triager"},
        "maintainers": {"type": "human", "group": "maintainers"},
    },
    "states": {
        "inbox": {"display": "To start", "kind": "wait"},
        "triaged": {"display": "Triaged", "terminal": True},
        "needs_human": {"display": "Waits for a maintainer", "kind": "wait"},
        "abandoned": {"display": "Abandoned", "terminal": True},
    },
    "transitions": [
        {"id": "t-triage", "from": "inbox", "to": "triaged", "by": "triager"},
        {"id": "t-abandon", "from": "needs_human", "to": "abandoned", "by": "maintainers"},
    ],
    "defaults": {
        "from_any_agent_state": {"on_question": "needs_human"},
        "needs_human": {"on_answer": "resume", "on_abandon": "abandoned"},
    },
}


async def _parked(setup: Fixture, *, says_where_it_resumes: bool = True) -> None:
    from tranibor_api.db.models import Run, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import persist_event
    from tranibor_contracts import EventType, Workflow

    async with session_scope() as session:
        model = Workflow.model_validate(WORKFLOW)
        row = WorkflowDef(
            project_id=setup.project_id,
            name="triage",
            version=1,
            source="platform",
            yaml="",
            json_doc=model.model_dump(mode="json", by_alias=True, exclude_none=True),
            checksum="sha256:abandon-says-why",
            is_active=True,
        )
        session.add(row)
        await session.flush()
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id, item.state = row.id, "needs_human"
        session.add(
            Run(id="run-triage-2", work_item_id=item.id, project_id=setup.project_id, stage_role="triager",
                attempt=2, status="failed", transition_id="t-triage",
                result={"status": "failed", "summary": FAILURE, "reason": "invalid_result"})
        )  # fmt: skip
        parked = {"parked": ["needs_human", "inbox", "t-triage"]} if says_where_it_resumes else {}
        await persist_event(
            session,
            EventType.WORKITEM_STATE_CHANGED,
            project_id=setup.project_id,
            work_item_id=item.id,
            subject=item.tracker_key,
            project_slug=setup.project_slug,
            **{"from": "inbox", "to": "needs_human", "reason": "invalid_result", **parked},
        )


async def _ask_to_abandon(setup: Fixture) -> dict[str, Any]:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.tracker import create_human_request

    created = await create_human_request(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-abandon",
            "kind": "approval",
            "payload": {"summary": "Approve the move to Abandoned?", "gives_up": True},
        }
    )
    async with session_scope() as session:
        row = (
            await session.execute(select(HumanRequest).where(HumanRequest.id == created["request_id"]))
        ).scalar_one()
        return dict(row.payload or {})


async def test_the_abandon_step_names_the_step_that_parked_the_work_item_and_its_failure(
    setup: Fixture,
) -> None:
    await _parked(setup)

    payload = await _ask_to_abandon(setup)

    assert payload["summary"] == "Approve the move to Abandoned?" and payload["gives_up"] is True
    assert payload["parked"] == {
        "transition": "t-triage",
        "stage": "To start → Triaged",
        "reason": "invalid_result",
        "run_id": "run-triage-2",
        "summary": FAILURE,
    }


async def test_a_work_item_nothing_parked_gets_the_request_as_it_was(setup: Fixture) -> None:
    await _parked(setup, says_where_it_resumes=False)

    payload = await _ask_to_abandon(setup)

    assert "parked" not in payload
