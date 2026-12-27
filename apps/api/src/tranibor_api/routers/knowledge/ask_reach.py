# SPDX-License-Identifier: Apache-2.0
"""What Ask can read (S63-71): each base, its real audience, and whether Ask is kept off it."""

from __future__ import annotations

from sqlalchemy import select

from ...db.models import KnowledgeBase
from ...deps import Db, Me
from ...knowledge.access import is_personal
from ...schemas.knowledge import AskKnowledge, AskKnowledgeBase
from ...services.confidential import hidden_slugs
from ...services.conversation_knowledge import MAX_SEARCHED_BASES, house_assistant_reach
from ...services.organisations import organisation_by_slug
from ._common import _grant_dtos, _grants_of, _manage, _member, _members_of
from ._router import router


@router.get(
    "/orgs/{org}/ask/knowledge",
    response_model=AskKnowledge,
    operation_id="getAskKnowledge",
)
async def get_ask_knowledge(org: str, session: Db, principal: Me) -> AskKnowledge:
    """Administrators only: the audience of every base, which is per base and never per document."""
    _member(principal, org)
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    bases = [
        base
        for base in (
            await session.execute(
                select(KnowledgeBase)
                .where(KnowledgeBase.org_id == organisation.id, KnowledgeBase.status != "archived")
                .order_by(KnowledgeBase.slug)
            )
        ).scalars()
        if not is_personal(base)
    ]
    grants = await _grants_of(session, [base.id for base in bases])
    # S63-89: a base is searched only when the house assistant declares `reach: person`; a base it is not
    # offered was shown as searched while every discussion said `knowledge_search` was not available.
    installation, reaches = await house_assistant_reach(session, organisation.id)
    members = await _members_of(session, organisation)
    untold = hidden_slugs(principal, org)
    shown: list[AskKnowledgeBase] = []
    for base in bases:
        shown.append(
            AskKnowledgeBase(
                slug=base.slug,
                name=base.name,
                scope=base.scope,
                serving_mode=base.serving_mode,
                restricted=base.restricted,
                hidden_from_ask=base.hidden_from_ask,
                groups=list(base.groups or []),
                projects=[slug for slug in base.projects or [] if slug not in untold],
                grants=await _grant_dtos(session, base, grants[base.id], members, untold=untold),
                searched_by_ask=reaches and not base.hidden_from_ask,
            )
        )
    return AskKnowledge(max_bases_per_search=MAX_SEARCHED_BASES, bases=shown, ask_installation=installation)
