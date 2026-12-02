# SPDX-License-Identifier: Apache-2.0
"""A knowledge base's conflicts (S88-08, ADR 0246 §7-8): who reads the base reads its register, who curates
it decides a conflict."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import Query
from tranibor_core import utcnow

from ...audit import record
from ...db.models import KnowledgeConflict
from ...deps import Db, Me
from ...errors import conflict as conflict_error
from ...errors import not_found
from ...knowledge import conflicts
from ...knowledge.access import KnowledgeAction
from ...schemas.knowledge import KnowledgeConflictDecision, KnowledgeConflictDto, KnowledgeConflictPage
from ._common import _base, _member, _require
from ._router import Slug, router

State = Literal["open", "dismissed", "accepted", "resolved"]


@router.get(
    "/orgs/{org}/knowledge/{slug}/conflicts",
    response_model=KnowledgeConflictPage,
    operation_id="listKnowledgeConflicts",
)
async def list_knowledge_conflicts(
    org: str, slug: Slug, session: Db, principal: Me, state: Annotated[State | None, Query()] = None
) -> KnowledgeConflictPage:
    """The base's conflicts, open ones first, with the count per state and the precision people see."""
    _member(principal, org)
    base = await _base(session, principal, org, slug)
    found = await conflicts.counts(session, base.id)
    return KnowledgeConflictPage(
        items=[
            KnowledgeConflictDto.model_validate(conflicts.as_dict(c))
            for c in await conflicts.listed(session, base.id, state)
        ],
        counts=found,
        precision=conflicts.precision(found),
    )


@router.post(
    "/orgs/{org}/knowledge/{slug}/conflicts/{conflict_id}/decision",
    response_model=KnowledgeConflictDto,
    operation_id="decideKnowledgeConflict",
)
async def decide_knowledge_conflict(
    org: str, slug: Slug, conflict_id: str, body: KnowledgeConflictDecision, session: Db, principal: Me
) -> KnowledgeConflictDto:
    """Dismiss (the judge was wrong) or accept (both stand) an open conflict, with a reason. Curators only."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    found = await session.get(KnowledgeConflict, conflict_id)
    if found is None or found.knowledge_base_id != base.id:
        raise not_found("Knowledge conflict", conflict_id)
    if found.state != "open":
        raise conflict_error(f"this conflict is already {found.state}")
    found.state, found.decision_reason = body.state, body.reason.strip()
    found.decided_by, found.decided_at = principal.email or principal.user_id, utcnow()
    await session.flush()
    await record(
        session,
        principal,
        "knowledge.conflict.decide",
        org_id=base.org_id,
        target_type="knowledge_conflict",
        target_id=found.id,
        state=body.state,
    )
    return KnowledgeConflictDto.model_validate(conflicts.as_dict(found))
