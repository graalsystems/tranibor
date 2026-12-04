# SPDX-License-Identifier: Apache-2.0
"""`GET /orgs/{org}/search` (OR-1204-23, ADR 0266): the console's search box, one request for every kind."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from ..deps import Db, Me
from ..errors import forbidden
from ..schemas.search import SearchResults
from ..services.agent_governance import is_member
from ..services.global_search import search
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["ui"])


@router.get("/orgs/{org}/search", response_model=SearchResults, operation_id="searchOrganisation")
async def search_organisation(
    org: str,
    session: Db,
    principal: Me,
    q: Annotated[str, Query(min_length=1, max_length=200, description="a part of a name, a key, a title")],
    limit: Annotated[int, Query(ge=1, le=20, description="the most items of each kind")] = 5,
) -> SearchResults:
    """What the caller may read in the organisation whose names contain `q`, grouped by kind, each kind read
    under the rule of its own list route and cut to `limit` (`more` says there are others)."""
    if not is_member(principal, org):
        # Before the lookup: an organisation's existence is not told to a stranger.
        raise forbidden(f"searching {org} requires being a member of it")
    organisation = await organisation_by_slug(session, org)
    return await search(session, principal, organisation, q, limit)
