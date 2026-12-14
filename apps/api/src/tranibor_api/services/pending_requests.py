# SPDX-License-Identifier: Apache-2.0
"""Which open request of a work item a person sees and decides (FON-319, FON-346).

A step that parks its work item in the question state leaves TWO open requests: its own, which carries its
question or says why it escalated, and, a moment later, the request of the transition that waits in that
state: in every template, `needs_human -> abandoned`, by a person. The console showed, and a decision
without `request_id` decided, the NEWEST: an "Approve" under a budget message abandoned a work item
(FON-319), and an agent's question was never shown, its answer typed as the reason for refusing to abandon,
which moved nothing (FON-346). Two rules here:

- the abandon step is never the default while another request is open (`by_default`);
- deciding the request of the step that parked the work item replays that step (`is_parking_request`).
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import HumanRequestKind, Transition, Workflow
from tranibor_core import WorkflowEngine, utcnow

from ..db.models import HumanRequest, WorkItem
from .definitions import work_item_workflow, workflow_model

#: What a step that parks its work item asks: its question, or an approval that says why it escalated.
PARKING_KINDS = frozenset({HumanRequestKind.APPROVAL.value, HumanRequestKind.QUESTION.value})


def _transition(workflow: Workflow, transition_id: str | None) -> Transition | None:
    return next((t for t in workflow.transitions if t.key == transition_id), None)


def leads_to_abandon(workflow: Workflow, row: HumanRequest) -> bool:
    """The request is the step that abandons the work item."""
    abandon = WorkflowEngine(workflow).abandon_state()
    transition = _transition(workflow, row.transition_id)
    return abandon is not None and transition is not None and transition.to == abandon


def is_parking_request(workflow: Workflow, item: WorkItem, row: HumanRequest) -> bool:
    """What the step that parked the work item asked: the work item stands in the question state, and the
    request belongs to an agent's or a job's step it left. Not to a transition that waits where it now
    stands, nor to a person's step left open elsewhere (the `pr_open` approval of #1795)."""
    if row.kind not in PARKING_KINDS or row.decided_at is not None:
        return False
    engine = WorkflowEngine(workflow)
    question = engine.question_state()
    transition = _transition(workflow, row.transition_id)
    return (
        question is not None
        and item.state == question
        and transition is not None
        and transition.from_ != item.state
        and engine.actor_kind(transition) in ("agent", "job")
    )


async def open_requests(session: AsyncSession, work_item_id: str) -> list[HumanRequest]:
    """The work item's undecided requests, newest first."""
    query = (
        select(HumanRequest)
        .where(HumanRequest.work_item_id == work_item_id, HumanRequest.decided_at.is_(None))
        .order_by(HumanRequest.requested_at.desc(), HumanRequest.id.desc())
    )
    return list((await session.execute(query)).scalars())


def by_default(workflow: Workflow, newest_first: Sequence[HumanRequest]) -> HumanRequest | None:
    """The request a person sees and decides by default: the newest open one, the abandon step last."""
    others = (row for row in newest_first if not leads_to_abandon(workflow, row))
    return next(others, newest_first[0] if newest_first else None)


async def pending_request(session: AsyncSession, item: WorkItem, workflow: Workflow) -> HumanRequest | None:
    """`by_default` of one work item."""
    return by_default(workflow, await open_requests(session, item.id))


async def supersede_parking_requests(session: AsyncSession, item: WorkItem, by: str) -> None:
    """ "Replay the stage" makes what the parked step asked moot. Left open, its question was shown again
    the next time the work item waited, and was handed back in place of the replayed step's new one
    (`create_human_request` reuses an open request of the same step and kind)."""
    workflow = workflow_model(await work_item_workflow(session, item))
    for row in await open_requests(session, item.id):
        if is_parking_request(workflow, item, row):
            row.decided_at = utcnow()
            row.decided_by = by
            row.decision = {"approved": False, "superseded": "the stage was replayed"}
