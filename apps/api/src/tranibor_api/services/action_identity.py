# SPDX-License-Identifier: Apache-2.0
"""Who a governed action calls a connector as, when its server answers a person only (ADR 0385).

A connector that declares `user_consent` or `user_exchange` and not `service` has no credential of its own
(ADR 0135): X, LinkedIn, a mailbox. An action's call to it goes out as the person whose approval released the
action, never under another identity:

- **`person_only`**: which connectors these are;
- **`called_as_the_approver`**: those an action calls, which its page names before the decision;
- **`refuse_without_an_account`**: the releasing approval is refused, with where to connect each account the
  approver lacks and the way back to the action: it stays pending instead of failing after the decision;
- **`acting_of_approver`**: the identity its effects are played under, read again at each call.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Action, Organization, OrgConnector, Project, User
from ..errors import conflict
from .changed_arguments import since_the_last_change
from .connected_accounts import CONNECTED, NOT_CONNECTED, account_ends_at, account_state, connect_url
from .identity_exchange import (
    SERVICE,
    USER_CONSENT,
    USER_EXCHANGE,
    Acting,
    IdentityUnavailable,
    supports_identity,
)
from .member_secrets import member_named

__all__ = [
    "acting_of_approver",
    "called_as_the_approver",
    "person_only",
    "refuse_without_an_account",
    "releasing_approver",
]

#: What `Acting.actor` says of such a call: a token exchange names it as the one who acts for the person.
ACTOR = "action"
#: The decision the policy writes on an action nobody had to approve (`actions.approved_by_policy`).
_POLICY = "policy"


def person_only(connector: OrgConnector) -> bool:
    """Whether the connector's server answers a person only: it declares a person's mode, and not its own."""
    return not supports_identity(connector, SERVICE) and (
        supports_identity(connector, USER_CONSENT) or supports_identity(connector, USER_EXCHANGE)
    )


async def called_as_the_approver(
    session: AsyncSession, org_id: str, effects: list[dict[str, Any]], params: dict[str, Any]
) -> list[OrgConnector]:
    """The person-only connectors these effects and their compensations call, by name.

    A call whose connector is not known before it leaves is refused when it is proposed
    (`action_gate.target`): there is none to name here."""
    from .action_gate import calls_of, target

    names = {
        named[0]
        for call, written in calls_of(effects)
        if (named := target(call, params, written=written)) is not None
    }
    if not names:
        return []
    rows = await session.execute(
        select(OrgConnector)
        .where(OrgConnector.org_id == org_id, OrgConnector.name.in_(names))
        .order_by(OrgConnector.name)
    )
    return [connector for connector in rows.scalars() if person_only(connector)]


async def refuse_without_an_account(
    session: AsyncSession,
    project: Project,
    user_id: str,
    action_id: str,
    effects: list[dict[str, Any]],
    params: dict[str, Any],
    *,
    until: datetime | None = None,
) -> None:
    """409 `account_not_connected` when the person about to release the action has no usable account at a
    connector it calls as them. Every missing account is named at once (`accounts`), each link coming back to
    the action. An exchanged identity is drawn at the call: nothing to check before it.

    `until`: the date the action leaves at (ADR 0398). An account that ends before it is asked again now."""
    missing: list[str] = []
    ending: dict[str, datetime] = {}
    for connector in await called_as_the_approver(session, project.org_id, effects, params):
        if not supports_identity(connector, USER_CONSENT):
            continue
        if await account_state(session, project.org_id, user_id, connector) == CONNECTED:
            ends = await account_ends_at(session, project.org_id, user_id, connector.name) if until else None
            if until is None or ends is None or ends > until:
                continue
            ending[connector.name] = ends
        missing.append(connector.name)
    if not missing:
        return
    org = await session.get(Organization, project.org_id)
    slug = org.slug if org is not None else ""
    back = f"/p/{project.slug}/actions/{action_id}"
    accounts = [{"connector": name, "connect_url": connect_url(slug, name, back=back)} for name in missing]
    if len(ending) == len(missing):
        raise conflict(
            "this action would leave after your account ends: "
            + ", ".join(f"`{name}` on {ends:%Y-%m-%d}" for name, ends in ending.items())
            + ". Connect it again at "
            + " and ".join(account["connect_url"] for account in accounts)
            + ", then approve, or choose an earlier date. Nothing was decided.",
            extra={"code": NOT_CONNECTED, **accounts[0], "accounts": accounts},
        )
    raise conflict(
        "approving this action calls "
        + ", ".join(f"`{name}`" for name in missing)
        + " as you, and you have no account connected there: open "
        + " and ".join(account["connect_url"] for account in accounts)
        + ", then approve. Nothing was decided.",
        extra={"code": NOT_CONNECTED, **accounts[0], "accounts": accounts},
    )


def releasing_approver(action: Action) -> str | None:
    """The address of the person whose approval released the action: the last one given to the call as it now
    stands. None when the policy approved it, or nobody has."""
    for decision in reversed(since_the_last_change(list(action.decisions or []))):
        if decision.get("decision") == "approve" and decision.get("by") != _POLICY:
            return str(decision.get("by") or "") or None
    return None


async def acting_of_approver(session: AsyncSession, action: Action, connector: OrgConnector) -> Acting | None:
    """Who a call of `connector` is made as for this action: its releasing approver when the connector is
    person-only, None for any other connector (its own identity, as ever). `IdentityUnavailable` when nobody
    approved the action, or the approver is no longer a member: never another person, never the connector."""
    if not person_only(connector):
        return None
    email = releasing_approver(action)
    user_id = await member_named(session, email, connector.org_id) if email else None
    user = await session.get(User, user_id) if user_id else None
    if user is None:
        raise IdentityUnavailable(
            f"`{connector.name}` answers a person only, and "
            + ("the person who approved this action is no longer a member" if email else "nobody approved it")
        )
    return Acting(
        USER_CONSENT if supports_identity(connector, USER_CONSENT) else USER_EXCHANGE,
        user_id=user.id,
        subject=user.oidc_sub or user.id,
        org_id=connector.org_id,
        actor=ACTOR,
    )
