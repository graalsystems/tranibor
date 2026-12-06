# SPDX-License-Identifier: Apache-2.0
"""A knowledge base's health (S88-03, ADR 0246 §1): who reads the base reads its health."""

from __future__ import annotations

from tranibor_core import utcnow

from ...deps import Db, Me
from ...knowledge.health import report
from ...schemas.knowledge import KnowledgeHealth
from ._common import _base, _member
from ._router import Slug, router


@router.get(
    "/orgs/{org}/knowledge/{slug}/health",
    response_model=KnowledgeHealth,
    operation_id="getKnowledgeHealth",
)
async def get_knowledge_health(org: str, slug: Slug, session: Db, principal: Me) -> KnowledgeHealth:
    """What the platform can prove is wrong with a base, line by line, with no model call."""
    _member(principal, org)
    base = await _base(session, principal, org, slug)
    return KnowledgeHealth.model_validate(await report(session, base, utcnow()))
