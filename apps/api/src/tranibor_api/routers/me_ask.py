# SPDX-License-Identifier: Apache-2.0
"""What the Ask home shows (S63-57, ADR 0236): `GET /me/suggestions` and `GET /me/waiting`.

Both are reads of the caller's own state, no model is called and nothing is written. Suggestions are
localisable keys with parameters; what waits is the merged "Needs your OK" list, with its count.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from ..deps import Db, Me
from ..schemas.ask_home import SuggestionList, WaitingList
from ..services.my_suggestions import suggestions_for
from ..services.my_waiting import waiting_for

router = APIRouter(tags=["agents"])


@router.get("/me/suggestions", response_model=SuggestionList, operation_id="listMySuggestions")
async def list_my_suggestions(
    session: Db,
    principal: Me,
    about: Annotated[str | None, Query(max_length=255)] = None,
    org: Annotated[str | None, Query(max_length=64)] = None,
) -> SuggestionList:
    """Up to four questions worth asking, computed from the caller's state with no model call. `about` is a
    work item's key or id, or `org:project`; absent is everything.
    A subject the caller cannot read is a 404."""
    return await suggestions_for(session, principal, about=about, org=org)


@router.get("/me/waiting", response_model=WaitingList, operation_id="listMyWaiting")
async def list_my_waiting(
    session: Db,
    principal: Me,
    org: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> WaitingList:
    """What needs the caller's OK: decisions asked of them and proposals of theirs not yet confirmed
    (`/me/pending`, merged), newest first, with the total `count`."""
    return await waiting_for(session, principal, org=org, limit=limit)
