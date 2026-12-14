# SPDX-License-Identifier: Apache-2.0
"""The model subscription a person lends to the platform's executors (ADR 0297, S89-91).

`GET /me/lent-subscriptions`, `PUT` and `DELETE /me/lent-subscriptions/{provider}`: the person says, in their
own account, that their own runs may run on the platform's executors with their own subscription, and takes
it back there. Where the operator did not turn it on (`TRANIBOR_LENT_SUBSCRIPTIONS`) lending answers 404
before it reads a body, and so do the two others, but for a person whose token is still sealed from a time
it was on: they are told so and may take it back (ADR 0297 §4). No route returns, logs or repeats the value, a
refusal included.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status

from ..decision_session import require_person_session
from ..deps import Db, Me
from ..freshness import require_fresh_authentication
from ..schemas.lent_subscriptions import LentSubscriptionValue, MyLentSubscription, MyLentSubscriptionList
from ..services import lent_subscriptions as service


def _served(principal: Me) -> None:
    """Asked of lending before its body is read: where the operator did not turn it on, a caller who is signed
    in is told 404 whatever they sent, a malformed body included, and never a 422 that would say a
    subscription can be lent here."""
    del principal
    service.require_served()


router = APIRouter(tags=["session"])

Provider = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
Org = Annotated[str, Query(min_length=1, max_length=63)]
LENDING = "lending your own subscription to the platform's executors"
WITHDRAWING = "withdrawing the subscription you lent"


def _aware(moment: datetime | None) -> datetime | None:
    """SQLite reads a date back without its zone: the answer says UTC either way, as the write's does."""
    return moment if moment is None or moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _state(state: service.LentState) -> MyLentSubscription:
    return MyLentSubscription(provider=state.provider, lent=state.lent, updated_at=_aware(state.updated_at))


@router.get(
    "/me/lent-subscriptions", response_model=MyLentSubscriptionList, operation_id="listMyLentSubscriptions"
)
async def list_my_lent_subscriptions(org: Org, session: Db, principal: Me) -> MyLentSubscriptionList:
    """Switched off, only what the caller still has sealed here, and 404 when that is nothing."""
    states = await service.mine(session, principal, org)
    return MyLentSubscriptionList(open=service.served(), items=[_state(state) for state in states])


@router.put(
    "/me/lent-subscriptions/{provider}",
    response_model=MyLentSubscription,
    operation_id="lendMySubscription",
    dependencies=[Depends(_served)],
)
async def lend_my_subscription(
    provider: Provider, org: Org, body: LentSubscriptionValue, session: Db, principal: Me
) -> MyLentSubscription:
    """The person's own gesture, recently authenticated: a subscription their runs are billed to must not be
    swapped from a workstation left open, and never by a token or a machine account (ADR 0297 §3)."""
    require_person_session(principal, LENDING)
    require_fresh_authentication(principal, service.FRESH_MINUTES, gesture=LENDING)
    return _state(await service.lend(session, principal, org, provider, body.value))


@router.delete(
    "/me/lent-subscriptions/{provider}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="withdrawMySubscription",
)
async def withdraw_my_subscription(provider: Provider, org: Org, session: Db, principal: Me) -> Response:
    """Whatever the switch says: what a person lent stays theirs to take back."""
    require_person_session(principal, WITHDRAWING)
    await service.withdraw(session, principal, org, provider)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
