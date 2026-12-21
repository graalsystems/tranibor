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

A step that FAILED until its attempts were spent parks its work item without a request of its own: the abandon
step is then the only request, and it read "Approve the move to Abandoned?" with nothing to say why
(LEARNING-53: two triage runs lost to an expired gateway key). A third rule:

- the abandon step of a parked work item carries why it waits (`parked_stage`), and sending it back replays
  the step that parked it (`sends_back_to_the_parked_stage`): it used to leave the work item where it stood,
  and the same request came back.

Both requests stay open until the interpreter acts on the first decision, a few seconds later. A fourth rule:

- once one of them is decided, the other is not decided in that gap (`already_answered_here`). On prod,
  2026-12-18, a person answered COMPUTE-OFFLOAD-1's question and, six seconds later, approved its abandon: the
  answer replayed the step, the interpreter closed the abandon as superseded, and the approval the API had
  accepted moved nothing. The work item ran a job nobody wanted, and nobody was told.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType, HumanRequestKind, Transition, Workflow, wire
from tranibor_core import WorkflowEngine, utcnow

from ..db.models import Event, HumanRequest, Run, WorkItem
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


#: How much of the failed run's summary the abandon step carries: enough for the error, not a journal.
SUMMARY_CHARS = 600


@dataclass(frozen=True)
class ParkedStage:
    """The step that parked a work item where it stands: what it was, why it parked it, its last run."""

    transition: str
    display: str
    reason: str
    run_id: str | None
    summary: str

    def payload(self) -> dict[str, Any]:
        """What the abandon step's request carries, for the screen that shows it (`parked`)."""
        return {
            "transition": self.transition,
            "stage": self.display,
            "reason": self.reason,
            "run_id": self.run_id,
            "summary": self.summary,
        }


async def parked_stage(session: AsyncSession, item: WorkItem, workflow: Workflow) -> ParkedStage | None:
    """The step whose escalation parked `item` in the state it stands in, or None when nothing parked it there
    (a person moved it, or it arrived before escalations said where they resume, S22-41).

    Read from the `state_changed` event of its arrival, which says where it resumes (`parked`), as the
    interpreter reads it back after a restart (`escalation_context`); the summary is its latest run's on
    that step, which says what failed in words the reason code (`invalid_result`) does not."""
    events = (
        await session.execute(
            select(Event)
            .where(
                Event.work_item_id == item.id,
                Event.type.in_(wire.event_type_twins(EventType.WORKITEM_STATE_CHANGED)),
            )
            .order_by(Event.ts.desc())
            .limit(20)
        )
    ).scalars()
    arrival = next((e.payload or {} for e in events if (e.payload or {}).get("to") == item.state), None)
    parked = (arrival or {}).get("parked")
    if not (isinstance(parked, list) and len(parked) == 3 and parked[0] == item.state):
        return None
    key = str(parked[2])
    transition = _transition(workflow, key)
    run = (
        await session.execute(
            select(Run)
            .where(Run.work_item_id == item.id, Run.transition_id == key)
            .order_by(Run.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    summary = str(((run.result or {}).get("summary") if run is not None else "") or "").strip()
    return ParkedStage(
        transition=key,
        display=_step_name(workflow, transition) if transition is not None else key,
        reason=str((arrival or {}).get("reason") or ""),
        run_id=run.id if run is not None else None,
        summary=summary[:SUMMARY_CHARS],
    )


def _step_name(workflow: Workflow, transition: Transition) -> str:
    """A step as a person reads it on the board: the state it leaves and the one it leads to."""

    def name(state: str) -> str:
        found = workflow.states.get(state)
        return found.display if found is not None and found.display else state

    return f"{name(transition.from_)} → {name(transition.to)}"


def abandons_where_it_is_parked(workflow: Workflow, item: WorkItem, transition_id: str | None) -> bool:
    """The transition is the abandon step that waits where the work item stands."""
    abandon = WorkflowEngine(workflow).abandon_state()
    transition = _transition(workflow, transition_id)
    return (
        abandon is not None
        and transition is not None
        and transition.to == abandon
        and transition.from_ == item.state
    )


async def sends_back_to_the_parked_stage(
    session: AsyncSession, workflow: Workflow, item: WorkItem, row: HumanRequest
) -> ParkedStage | None:
    """The step a send-back of `row` replays: the abandon step of a work item a step parked, sent back, is
    "not abandoned: replay what parked it". None for any other request, or a work item nothing parked."""
    if row.decided_at is not None or not abandons_where_it_is_parked(workflow, item, row.transition_id):
        return None
    return await parked_stage(session, item, workflow)


async def open_requests(session: AsyncSession, work_item_id: str) -> list[HumanRequest]:
    """The work item's undecided requests, newest first."""
    query = (
        select(HumanRequest)
        .where(HumanRequest.work_item_id == work_item_id, HumanRequest.decided_at.is_(None))
        .order_by(HumanRequest.requested_at.desc(), HumanRequest.id.desc())
    )
    return list((await session.execute(query)).scalars())


def by_default(workflow: Workflow, newest_first: Sequence[HumanRequest]) -> HumanRequest | None:
    """The request a person sees and decides by default: the newest open one, the abandon step last.

    Of several open requests of one step and kind, the oldest: it is the one the interpreter waits for
    (`create_human_request` reuses it), and a decision on a newer one was dropped as stale (2026-12-19)."""
    oldest: dict[tuple[str | None, str], HumanRequest] = {}
    for row in newest_first:
        oldest[(row.transition_id, str(row.kind))] = row
    rows = [row for row in newest_first if oldest[(row.transition_id, str(row.kind))] is row]
    others = (row for row in rows if not leads_to_abandon(workflow, row))
    return next(others, rows[0] if rows else None)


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


async def already_answered_here(
    session: AsyncSession, workflow: Workflow, item: WorkItem, row: HumanRequest
) -> HumanRequest | None:
    """Another request of the work item, decided since `row` was opened, while the work item still stands
    in the question state: the interpreter has not acted on it yet, and will close `row` as moot when it does
    (an answer replays the step, an abandon ends the work item). A decision on `row` in that gap would be
    accepted here and do nothing there.

    Only a request the interpreter acts on in the question state counts: the parked step's approval or
    question, and the abandon step (`PARKING_KINDS`). A run's own request, a scope change its stage left open,
    moves nothing once the work item is parked: on prod, 2026-12-20, one was approved forty minutes after
    LEARNING-173 parked, and every decision of the work item was refused from then on, for eight hours."""
    question = WorkflowEngine(workflow).question_state()
    if question is None or item.state != question:
        return None
    decided = await session.execute(
        select(HumanRequest)
        .where(
            HumanRequest.work_item_id == item.id,
            HumanRequest.id != row.id,
            HumanRequest.kind.in_(PARKING_KINDS),
            HumanRequest.decided_at.is_not(None),
            HumanRequest.decided_at >= row.requested_at,
        )
        .order_by(HumanRequest.decided_at.desc())
        .limit(1)
    )
    return decided.scalar_one_or_none()
