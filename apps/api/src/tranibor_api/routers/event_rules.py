# SPDX-License-Identifier: Apache-2.0
"""A person's event rules: `/me/event-rules` (S89-66, ADR 0271 §9 and §10).

Owner-only, and written, read and deleted in the person's own session: an API token is answered 403
`decision_requires_session`, because a rule spends the person's runner and subscription when an event
arrives. Another person's rule is a 404. `task` and `start` with `from: anyone` is a 422.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from ..db.models import Organization
from ..decision_session import require_person_session
from ..deps import Db, Me
from ..errors import not_found
from ..schemas.event_rules import EventRuleCreate, EventRuleDto, EventRuleList
from ..services import event_rules as service
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["session"])
GESTURE = "writing an event rule"


@router.get("/me/event-rules", response_model=EventRuleList, operation_id="listMyEventRules")
async def list_my_event_rules(
    session: Db, principal: Me, org: Annotated[str, Query(min_length=1, max_length=120)]
) -> EventRuleList:
    """The caller's rules in an organisation, in the order they are tried."""
    require_person_session(principal, "reading your event rules")
    organisation = await _organisation_of(session, principal, org)
    return EventRuleList(items=await service.list_rules(session, principal, organisation))


@router.post(
    "/me/event-rules",
    response_model=EventRuleDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createMyEventRule",
    response_model_by_alias=True,
)
async def create_my_event_rule(body: EventRuleCreate, session: Db, principal: Me) -> EventRuleDto:
    """Writes a rule. 403 for an API token; 422 for `task` or `start` with `from: anyone`, a target that does
    not fit its action, or a person's fifty-first rule."""
    require_person_session(principal, GESTURE)
    organisation = await _organisation_of(session, principal, body.org)
    return await service.create_rule(session, principal, organisation, body)


@router.delete(
    "/me/event-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, operation_id="deleteMyEventRule"
)
async def delete_my_event_rule(
    rule_id: Annotated[str, Path(min_length=1, max_length=36)], session: Db, principal: Me
) -> None:
    require_person_session(principal, "deleting an event rule")
    await service.delete_rule(session, principal, rule_id)


async def _organisation_of(session: Db, principal: Me, slug: str) -> Organization:
    """The organisation the caller belongs to; another's is a 404 (the existence is not told)."""
    if slug not in principal.org_roles:
        raise not_found("Organisation", slug)
    return await organisation_by_slug(session, slug)
