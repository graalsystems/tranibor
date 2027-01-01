# SPDX-License-Identifier: Apache-2.0
"""A person's decision on a step is a permit for the one action that follows it (ADR 0391 point 7, S112-66).

The interpreter says which request's approval led directly to the step (`entered_by`, emptied by every other
move). `take` does not take its word for the rest: it reads the request again, when the action is proposed,
and spends it once.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import HumanActor, HumanRequestKind

from ..db.models import HumanRequest, User, WorkItem
from ..decision_session import APP_CREDENTIAL, PERSON_CREDENTIALS
from ..rbac import Principal
from .definitions import work_item_workflow, workflow_model
from .workflow_publications import versions_now

#: On a request's decision: it was taken in the person's own session. Written by `signed` alone.
SIGNED: Final = "in_session"
_APPROVABLE: Final = (HumanRequestKind.APPROVAL.value, HumanRequestKind.TASK.value)
_MISSING: Final = object()


def signed(principal: Principal) -> dict[str, Any]:
    """The mark of a decision a person took themselves. A token's decision (a deployment may let one decide,
    `TRANIBOR_LEGACY_DECISION_ROUTES`) carries none: a token releases no write."""
    person = principal.kind == "user" and principal.credential in PERSON_CREDENTIALS | {APP_CREDENTIAL}
    return {SIGNED: True} if person else {}


@dataclass(frozen=True, slots=True)
class Permit:
    """A decision that releases an action: who decided, on which step, when."""

    request_id: str
    email: str
    user_id: str
    step: str
    decided_at: datetime


def _same(a: Any, b: Any) -> bool:
    """The same JSON value: `1` is not `true`, nor `1.0`."""
    return a is not _MISSING and json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


async def _still_there(session: AsyncSession, item: WorkItem, decision: Mapping[str, Any]) -> bool:
    """What was decided is what the work item holds: the values of the form, the versions of the outputs."""
    fields = item.fields or {}
    if not all(_same(fields.get(k, _MISSING), v) for k, v in (decision.get("values") or {}).items()):
        return False
    approved = dict(decision.get("outputs") or {})
    return not approved or await versions_now(session, item.id, approved) == approved


async def take(
    session: AsyncSession,
    item: WorkItem,
    request_id: str,
    transition: str,
    action_id: str,
    *,
    files: Mapping[str, int] | None = None,
) -> Permit | None:
    """The permit of request `request_id` for the action `action_id` of the transition `transition`, spent
    on it; `None` unless everything holds: a request of this work item, approved by a person in their own
    session; the transition they took is a human one of the work item's workflow and arrives where
    `transition` leaves from; what they decided is unchanged; no other action has spent it. The same action
    asks again when its activity is replayed.

    `files`: the version of each output the action carries (ADR 0395). Each is one the decision names, at
    that version: a file they were not asked about, or another version of it, needs an approval."""
    request = (
        await session.execute(
            select(HumanRequest)
            .where(
                HumanRequest.id == request_id,
                HumanRequest.work_item_id == item.id,
                HumanRequest.project_id == item.project_id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if request is None or request.kind not in _APPROVABLE or request.decided_at is None:
        return None
    decision = dict(request.decision or {})
    if decision.get("approved") is not True or decision.get(SIGNED) is not True or not request.decided_by:
        return None
    email = request.decided_by
    person = (
        (await session.execute(select(User).where(func.lower(User.email) == email.lower()))).scalars().first()
    )
    stored = await work_item_workflow(session, item)
    if person is None or stored is None:
        return None
    workflow = workflow_model(stored)
    steps = {t.key: t for t in workflow.transitions}
    step = steps.get(str(decision.get("transition_id") or request.transition_id))
    leaving = steps.get(transition)
    if step is None or leaving is None or not isinstance(workflow.actor_of(step), HumanActor):
        return None
    if step.to != leaving.from_ or not await _still_there(session, item, decision):
        return None
    named = dict(decision.get("outputs") or {})
    if any(named.get(name) != version for name, version in (files or {}).items()):
        return None
    spent = await session.execute(
        update(HumanRequest)
        .where(
            HumanRequest.id == request.id,
            or_(HumanRequest.spent_by.is_(None), HumanRequest.spent_by == action_id),
        )
        .values(spent_by=action_id)
        .execution_options(synchronize_session=False)
    )
    if spent.rowcount != 1:  # type: ignore[attr-defined]
        return None
    return Permit(request.id, email, person.id, step.key, request.decided_at)
