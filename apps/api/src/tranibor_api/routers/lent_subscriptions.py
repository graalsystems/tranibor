# SPDX-License-Identifier: Apache-2.0
"""The model subscription a person lends to the platform's executors (ADR 0297, S89-91; ADR 0303, S89-93).

`GET /me/lent-subscriptions`, `PUT`, `PATCH` and `DELETE /me/lent-subscriptions/{provider}`: the person says,
in their own account, that their own runs may run on the platform's executors with their own subscription,
where it serves, what follows a run it stops, and takes it back there. `POST .../check` asks the vendor's CLI
whether it still answers (ADR 0306). Where the operator did not turn it on
(`TRANIBOR_LENT_SUBSCRIPTIONS`) lending and choosing answer 404 before they read a body, and so do the two
others, but for a person whose token is still sealed from a time it was on: they are told so and may take it
back (ADR 0297 §4). No route returns, logs or repeats the value, a refusal included.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status

from ..decision_session import require_person_session
from ..deps import Db, Me
from ..freshness import require_fresh_authentication
from ..schemas.lent_subscriptions import (
    LentSubscriptionCheck,
    LentSubscriptionChoice,
    LentSubscriptionProject,
    LentSubscriptionStop,
    LentSubscriptionUsage,
    LentSubscriptionValue,
    LentSubscriptionWindow,
    MyLentSubscription,
    MyLentSubscriptionList,
)
from ..services import lent_checks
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
CHECKING = "checking the subscription you lent"
CHOOSING = "choosing where the subscription you lent serves"
LENDING = "lending your own subscription to the platform's executors"
WITHDRAWING = "withdrawing the subscription you lent"


def _aware(moment: datetime | None) -> datetime | None:
    """SQLite reads a date back without its zone: the answer says UTC either way, as the write's does."""
    return moment if moment is None or moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _state(state: service.LentState) -> MyLentSubscription:
    stopped_at = _aware(state.stopped_at)
    return MyLentSubscription(
        provider=state.provider,
        lent=state.lent,
        updated_at=_aware(state.updated_at),
        choice=LentSubscriptionChoice(
            serves=state.serves,
            projects=list(state.projects),
            on_stop=state.on_stop,
            reserve_percent=state.reserve_percent,
            ask=state.ask,
        )
        if state.lent
        else None,
        stopped=LentSubscriptionStop.model_validate({"reason": state.stopped_reason, "at": stopped_at})
        if state.stopped_reason and stopped_at
        else None,
        usage=_usage(state.usage) if state.usage is not None else None,
        check=LentSubscriptionCheck.model_validate({"state": state.check_state, "at": state.checked_at})
        if state.check_state and state.checked_at
        else None,
    )


def _usage(usage: service.Usage) -> LentSubscriptionUsage:
    return LentSubscriptionUsage(
        measured_at=usage.measured_at,
        windows=[
            LentSubscriptionWindow.model_validate(
                {"window": name, "used_percent": round(used * 100, 1), "resets_at": resets_at}
            )
            for name, used, resets_at in usage.windows
        ],
        reserved_until=usage.reserved_until,
        days=service.USAGE_DAYS,
        runs=usage.runs,
        answers=usage.answers,
        tokens_in=usage.tokens_in,
        tokens_out=usage.tokens_out,
        tokens_cached=usage.tokens_cached,
    )


def _chosen(choice: LentSubscriptionChoice) -> service.Chosen:
    return service.Chosen(
        serves=choice.serves,
        projects=tuple(dict.fromkeys(choice.projects)),
        on_stop=choice.on_stop,
        reserve_percent=choice.reserve_percent,
        ask=choice.ask,
    )


@router.get(
    "/me/lent-subscriptions", response_model=MyLentSubscriptionList, operation_id="listMyLentSubscriptions"
)
async def list_my_lent_subscriptions(org: Org, session: Db, principal: Me) -> MyLentSubscriptionList:
    """Switched off, only what the caller still has sealed here, and 404 when that is nothing."""
    states = await service.mine(session, principal, org)
    switch, projects = await service.in_projects(session, principal, org)
    return MyLentSubscriptionList(
        open=service.served(),
        items=[_state(state) for state in states],
        in_projects=switch,
        projects=[
            LentSubscriptionProject.model_validate({"slug": p.slug, "name": p.name, "refused": p.refused})
            for p in projects
        ],
    )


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
    chosen = _chosen(body.choice) if body.choice is not None else None
    return _state(await service.lend(session, principal, org, provider, body.value, chosen))


@router.patch(
    "/me/lent-subscriptions/{provider}",
    response_model=MyLentSubscription,
    operation_id="chooseMyLentSubscription",
    dependencies=[Depends(_served)],
)
async def choose_my_lent_subscription(
    provider: Provider, org: Org, body: LentSubscriptionChoice, session: Db, principal: Me
) -> MyLentSubscription:
    """A person's session, as for lending; no fresh authentication: it changes which of their own runs their
    own subscription serves, and neither shows nor swaps the token."""
    require_person_session(principal, CHOOSING)
    return _state(await service.choose(session, principal, org, provider, _chosen(body)))


@router.post(
    "/me/lent-subscriptions/{provider}/check",
    response_model=MyLentSubscription,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="checkMyLentSubscription",
    dependencies=[Depends(_served)],
)
async def check_my_lent_subscription(
    provider: Provider, org: Org, session: Db, principal: Me
) -> MyLentSubscription:
    """A person's session: it spends a little of their own plan, and may open its five-hour window."""
    require_person_session(principal, CHECKING)
    return _state(await lent_checks.ask(session, principal, org, provider))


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
