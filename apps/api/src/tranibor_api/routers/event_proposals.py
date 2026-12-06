# SPDX-License-Identifier: Apache-2.0
"""An event proposal: `/me/event-proposals` (S89-67, ADR 0267 §11).

`/me/pending` lists it. It is read, confirmed or refused by its owner only, in the person's own session: an
API token is answered 403 `decision_requires_session`. Confirming also needs an authentication less than ten
minutes old (401 `step_up_required`) and the person's right to control items in the project at that moment
(403 `proposal_forbidden`); an expired proposal is a 409. Another person's proposal is a 404.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from ..decision_session import require_person_session
from ..deps import Db, Me
from ..schemas.event_proposals import EventProposalDto, EventProposalRefusal
from ..services import event_proposals as service

router = APIRouter(tags=["session"])
ProposalId = Annotated[str, Path(min_length=1, max_length=36)]


@router.get(
    "/me/event-proposals/{proposal_id}", response_model=EventProposalDto, operation_id="getMyEventProposal"
)
async def get_my_event_proposal(proposal_id: ProposalId, session: Db, principal: Me) -> EventProposalDto:
    """One of the caller's proposals, with what its rule took from the event and the event's link."""
    require_person_session(principal, "reading an event proposal")
    return await service.read(session, principal, proposal_id)


@router.post(
    "/me/event-proposals/{proposal_id}/confirm",
    response_model=EventProposalDto,
    operation_id="confirmMyEventProposal",
)
async def confirm_my_event_proposal(proposal_id: ProposalId, session: Db, principal: Me) -> EventProposalDto:
    """Files the work item as the caller. 403 for a token or for a person without the project right, 401 when
    the sign-in is older than ten minutes, 409 for a proposal expired or already decided, 422 for fields the
    workflow refuses (nothing is created in any of them)."""
    require_person_session(principal, "confirming an event proposal")
    return await service.confirm(session, principal, proposal_id)


@router.post(
    "/me/event-proposals/{proposal_id}/refuse",
    response_model=EventProposalDto,
    operation_id="refuseMyEventProposal",
)
async def refuse_my_event_proposal(
    proposal_id: ProposalId, body: EventProposalRefusal, session: Db, principal: Me
) -> EventProposalDto:
    """The caller refuses, and says why."""
    require_person_session(principal, "refusing an event proposal")
    return await service.refuse(session, principal, proposal_id, body.reason)
