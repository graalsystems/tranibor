# SPDX-License-Identifier: Apache-2.0
"""`POST /orgs/{org}/search` (OR-1204-23, ADR 0266): the console's search box, one request for every kind.

What is typed travels in the body, never in the address: the box searches while the person types, a question
meant for the assistant included, and an ingress or proxy keeps the query string of every request it logs.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..deps import Db, Me
from ..errors import forbidden
from ..schemas.search import SearchQuery, SearchResults
from ..services.agent_governance import is_member
from ..services.global_search import search
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["ui"])


@router.post("/orgs/{org}/search", response_model=SearchResults, operation_id="searchOrganisation")
async def search_organisation(org: str, body: SearchQuery, session: Db, principal: Me) -> SearchResults:
    """What the caller may read in the organisation whose names contain `q`, grouped by kind, each kind read
    under the rule of its own list route and cut to `limit` (`more` says there are others)."""
    if not is_member(principal, org):
        # Before the lookup: an organisation's existence is not told to a stranger.
        raise forbidden(f"searching {org} requires being a member of it")
    organisation = await organisation_by_slug(session, org)
    return await search(session, principal, organisation, body.q, body.limit)
