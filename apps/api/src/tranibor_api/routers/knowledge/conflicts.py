# SPDX-License-Identifier: Apache-2.0
"""A knowledge base's conflicts (S88-08, ADR 0246 §7-8): who reads the base reads its register, who curates
it decides a conflict."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import Query, status
from tranibor_core import utcnow
from tranibor_core.temporal_connection import organisation_scope

from ...audit import record
from ...db.models import KnowledgeConflict
from ...deps import Db, Me
from ...errors import conflict as conflict_error
from ...errors import not_found
from ...knowledge import audit, conflicts
from ...knowledge.access import KnowledgeAction
from ...knowledge.index import is_indexed
from ...schemas.knowledge import (
    KnowledgeAuditEstimate,
    KnowledgeAuditRequest,
    KnowledgeBaseDto,
    KnowledgeConflictDecision,
    KnowledgeConflictDto,
    KnowledgeConflictPage,
)
from ...temporal import get_temporal, knowledge_audit_id
from ._common import _base, _dto, _member, _require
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


def _auditable(base: object, slug: str) -> None:
    if not is_indexed(base):
        raise conflict_error(f"knowledge base `{slug}` is not indexed: index it (`indexed`) to audit it")


@router.get(
    "/orgs/{org}/knowledge/{slug}/audit/estimate",
    response_model=KnowledgeAuditEstimate,
    operation_id="estimateKnowledgeAudit",
)
async def estimate_knowledge_audit(
    org: str, slug: Slug, session: Db, principal: Me
) -> KnowledgeAuditEstimate:
    """What an audit would judge and cost now, with no model call (S88-09, ADR 0246 §6)."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    _auditable(base, slug)
    return KnowledgeAuditEstimate.model_validate(await audit.estimate(session, base))


@router.post(
    "/orgs/{org}/knowledge/{slug}/audit",
    response_model=KnowledgeBaseDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="startKnowledgeAudit",
)
async def start_knowledge_audit(
    org: str, slug: Slug, body: KnowledgeAuditRequest, session: Db, principal: Me
) -> KnowledgeBaseDto:
    """Judges the base's pairs in the background and fills its conflict register (S88-09). Curators."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    _auditable(base, slug)
    if (base.audit or {}).get("status") == "running":
        raise conflict_error("an audit of this base is running")
    started_at = utcnow().isoformat()
    base.audit = {"status": "running", "requested_by": principal.email, "at": started_at}
    await record(
        session,
        principal,
        "knowledge.audit",
        org_id=base.org_id,
        target_type="knowledge_base",
        target_id=base.id,
        max_usd=body.max_usd,
    )
    dto = await _dto(session, principal, org, base)
    await session.commit()
    with organisation_scope(base.org_id):
        await get_temporal().start_knowledge_audit(
            knowledge_audit_id(base.id, started_at),
            {"org": org, "base_id": base.id, "requested_by": principal.email, "max_usd": body.max_usd},
        )
    return dto
