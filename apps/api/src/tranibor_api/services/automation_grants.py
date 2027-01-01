# SPDX-License-Identifier: Apache-2.0
"""An administrator grants a service connector's reads to named members' automations (ADR 0334 §10, S102-09).

A connector that answers under its own identity only (one organisation token, no person's mode: not
`user_consent`, not `user_exchange`, not `member_secret`) is never offered to Ask (ADR 0277, ADR 0135). An
organisation administrator may grant chosen **read** operations of it to named members or groups, for their
recipes only:

- **What a grant names**: the connector, its read operations (a write is refused when it is granted,
  `write_not_grantable`), each with an optional argument constraint in the grammar of ADR 0128 (a JSON
  Schema the call's arguments must also satisfy, naming only arguments the operation declares), the members
  (by address) and groups, an expiry at most a year away (required), and why. Journaled
  (`automation_grant.granted`, `automation_grant.revoked`) and revocable; a revocation keeps the row.
- **What it opens**: a recipe of a granted member may name those operations (`recipe_tools`, the person's
  reach in Ask together with their grants); each call is checked here (`authorize`) before it leaves, by hand
  and on the schedule alike, and made in the connector's own identity: the grant is the standing permission
  a scheduled run needs (ADR 0334 §3).
- **What refuses the next call**: arguments outside every live grant's constraint (`grant_constraint`), a
  grant past its expiry (`grant_expired`), a revoked grant, a member who left the group or the organisation,
  or no grant at all (`not_granted`). Nothing leaves.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.argument_grants import constraint_error, properties_named, violation

from ..audit import record as audit
from ..db.models import AutomationGrant, ConnectorOperation, Membership, Organization, OrgConnector, User
from ..errors import ApiError, not_found
from ..rbac import Principal
from ..schemas.automation_grants import AutomationGrant as AutomationGrantDto
from ..schemas.automation_grants import (
    AutomationGrantCreate,
    AutomationGrantList,
    AutomationGrantOperation,
    AutomationGrantState,
    GrantableConnector,
    GrantableOperation,
)
from .catalogue_rights import exclusive_refusal
from .connector_persons import groups_of_user
from .connector_view import title_of
from .connectors import held_back

#: The longest a grant lasts (ADR 0334 §10: an expiry of at most a year).
MAX_LIFETIME: Final = timedelta(days=365)
#: The refusals of a granted call (the tool error's `type`), all answered 403.
GRANT_CONSTRAINT: Final = "grant_constraint"
GRANT_EXPIRED: Final = "grant_expired"
NOT_GRANTED: Final = "not_granted"

RefusalCode = Literal["grant_constraint", "grant_expired", "not_granted"]


class GrantRefused(Exception):  # noqa: N818 - a refusal with a reason, answered as a typed tool error
    """A granted operation's call that no live grant allows: nothing leaves."""

    status = 403

    def __init__(self, code: RefusalCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def grantable(connector: OrgConnector) -> str | None:
    """Why `connector`'s reads cannot be granted to automations, or None: it must be an MCP server that
    answers under its own identity only (a person's mode is reached as the person, through Ask)."""
    from .ask_sources import reach_identity

    if connector.kind != "mcp":
        return "it is not an MCP server"
    if (mode := reach_identity(connector)) is not None:
        return (
            f"it is called as the person (`{mode}`): open it to Ask, and a member's recipe reaches it as them"
        )
    return None


def _utc(moment: datetime) -> datetime:
    """A timestamp made timezone-aware: SQLite returns naive values."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def state_of(grant: AutomationGrant, now: datetime | None = None) -> AutomationGrantState:
    if grant.revoked_at is not None:
        return "revoked"
    return "live" if _utc(grant.expires_at) > (now or utcnow()) else "expired"


def _problem(code: str, detail: str, loc: list[str | int] | None = None) -> ApiError:
    return ApiError(
        422,
        "Automation grant refused",
        detail,
        errors=[{"code": code, "loc": loc or ["body"], "msg": detail}],
        extra={"code": code},
    )


async def _connector(session: AsyncSession, organisation: Organization, name: str) -> OrgConnector:
    found = await session.scalar(
        select(OrgConnector).where(OrgConnector.org_id == organisation.id, OrgConnector.name == name)
    )
    if found is None:
        raise not_found("Connector", name)
    if found.exclusive_project_id is not None:  # an automation is a person's (ADR 0393)
        raise exclusive_refusal(name)
    return found


async def _operations(session: AsyncSession, connector: OrgConnector) -> dict[str, ConnectorOperation]:
    rows = (
        await session.execute(
            select(ConnectorOperation).where(ConnectorOperation.connector_id == connector.id)
        )
    ).scalars()
    return {operation.name: operation for operation in rows}


def _declared_arguments(operation: ConnectorOperation) -> list[str]:
    return sorted(((operation.input_schema or {}).get("properties") or {}).keys())


async def _members(session: AsyncSession, org_id: str, emails: list[str]) -> dict[str, str]:
    """address -> user id, for the addresses of members of the organisation."""
    if not emails:
        return {}
    rows = await session.execute(
        select(User.email, User.id)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.org_id == org_id, func.lower(User.email).in_([e.lower() for e in emails]))
    )
    return {email.lower(): user_id for email, user_id in rows.all()}


async def _addresses(session: AsyncSession, user_ids: list[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    rows = await session.execute(select(User.id, User.email).where(User.id.in_(user_ids)))
    return dict(rows.all())


def _dto(grant: AutomationGrant, connector: str, addresses: dict[str, str]) -> AutomationGrantDto:
    return AutomationGrantDto(
        id=grant.id,
        connector=connector,
        operations=[AutomationGrantOperation(**dict(o)) for o in grant.operations or []],
        members=sorted(addresses[u] for u in grant.user_ids or [] if u in addresses),
        groups=list(grant.groups or []),
        expires_at=_utc(grant.expires_at),
        reason=grant.reason,
        granted_by=grant.granted_by,
        created_at=_utc(grant.created_at),
        revoked_at=_utc(grant.revoked_at) if grant.revoked_at is not None else None,
        revoked_by=grant.revoked_by,
        state=state_of(grant),
    )


# -- the administrators' page -----------------------------------------------------------------------------


async def admin_view(
    session: AsyncSession, organisation: Organization, *, can_change: bool
) -> AutomationGrantList:
    """Every grant of the organisation, the newest first, and the connectors whose reads can be granted."""
    connectors = list(
        (
            await session.execute(
                select(OrgConnector).where(OrgConnector.org_id == organisation.id).order_by(OrgConnector.name)
            )
        ).scalars()
    )
    names = {c.id: c.name for c in connectors}
    grants = list(
        (
            await session.execute(
                select(AutomationGrant)
                .where(AutomationGrant.org_id == organisation.id)
                .order_by(AutomationGrant.created_at.desc(), AutomationGrant.id.desc())
            )
        ).scalars()
    )
    addresses = await _addresses(session, sorted({u for g in grants for u in g.user_ids or []}))
    offered: list[GrantableConnector] = []
    for connector in connectors:
        if connector.exclusive_project_id is not None or grantable(connector) is not None:
            continue
        operations = await _operations(session, connector)
        offered.append(
            GrantableConnector(
                name=connector.name,
                title=title_of(connector)[0],
                operations=[
                    GrantableOperation(
                        name=o.name, description=o.description, arguments=_declared_arguments(o)
                    )
                    for o in sorted(operations.values(), key=lambda o: o.name)
                    if o.access != "write" and held_back(connector, o) is None
                ],
            )
        )
    return AutomationGrantList(
        items=[_dto(g, names.get(g.connector_id, g.connector_id), addresses) for g in grants],
        grantable=offered,
        can_change=can_change,
    )


async def grant(
    session: AsyncSession, principal: Principal, organisation: Organization, body: AutomationGrantCreate
) -> AutomationGrantDto:
    """Grants `body`'s read operations of a connector in its own identity to its members and groups (the
    caller is the organisation's administrator: the router checks it). 422 with a `code` for a refusal."""
    connector = await _connector(session, organisation, body.connector)
    why = grantable(connector)
    if why is not None:
        raise _problem(
            "not_grantable", f"`{connector.name}` cannot be granted to automations: {why}", ["connector"]
        )
    declared = await _operations(session, connector)
    seen: set[str] = set()
    operations: list[dict[str, Any]] = []
    for index, wanted in enumerate(body.operations):
        loc: list[str | int] = ["operations", index]
        operation = declared.get(wanted.name)
        if operation is None or held_back(connector, operation) is not None:
            raise _problem("unknown_operation", f"`{connector.name}` has no operation `{wanted.name}`", loc)
        if operation.access == "write":
            raise _problem(
                "write_not_grantable",
                f"`{wanted.name}` writes: an automation's writes are proposed to its owner and played as "
                "them (ADR 0334 §4), and a write of a connector in its own identity is never granted",
                loc,
            )
        if wanted.name in seen:
            raise _problem(
                "operation_repeated", f"`{wanted.name}` is named twice: one entry per operation", loc
            )
        seen.add(wanted.name)
        if wanted.arguments is not None:
            problem = constraint_error(wanted.arguments)
            unknown = sorted(properties_named(wanted.arguments) - set(_declared_arguments(operation)))
            if problem is None and unknown:
                problem = f"it names {', '.join(unknown)}, which `{wanted.name}` does not declare"
            if problem is not None:
                raise _problem("grant_constraint_invalid", problem, [*loc, "arguments"])
        operations.append({"name": wanted.name, "arguments": wanted.arguments})
    members = await _members(session, organisation.id, body.members)
    unknown_members = [e for e in body.members if e.lower() not in members]
    if unknown_members:
        raise _problem(
            "unknown_member", f"not members of the organisation: {', '.join(unknown_members)}", ["members"]
        )
    groups = sorted({g.strip() for g in body.groups if g.strip()})
    if not members and not groups:
        raise _problem("nobody_granted", "a grant names at least one member or one group", ["members"])
    expires = _utc(body.expires_at)
    now = utcnow()
    if expires <= now or expires > now + MAX_LIFETIME:
        raise _problem(
            "grant_expiry",
            "a grant expires in the future and at most a year after it is granted",
            ["expires_at"],
        )
    row = AutomationGrant(
        org_id=organisation.id,
        connector_id=connector.id,
        operations=operations,
        user_ids=sorted(set(members.values())),
        groups=groups,
        expires_at=expires,
        reason=(body.reason or "").strip() or None,
        granted_by=principal.email,
    )
    session.add(row)
    await session.flush()
    await audit(
        session,
        principal,
        "automation_grant.granted",
        org_id=organisation.id,
        target_type="automation_grant",
        target_id=row.id,
        connector=connector.name,
        operations=operations,
        members=sorted(members),
        groups=groups,
        expires_at=expires.isoformat(),
        reason=row.reason,
    )
    return _dto(row, connector.name, {v: k for k, v in members.items()})


async def revoke(
    session: AsyncSession, principal: Principal, organisation: Organization, grant_id: str
) -> None:
    """Revokes a grant (idempotent): the next call it allowed is refused. 404 for a grant of another
    organisation or none."""
    row = await session.get(AutomationGrant, grant_id)
    if row is None or row.org_id != organisation.id:
        raise not_found("Automation grant", grant_id)
    if row.revoked_at is not None:
        return
    row.revoked_at, row.revoked_by = utcnow(), principal.email
    await session.flush()
    await audit(
        session,
        principal,
        "automation_grant.revoked",
        org_id=organisation.id,
        target_type="automation_grant",
        target_id=row.id,
    )


# -- what a member's recipe reaches, and each call ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Covering:
    """The grants of a connector that name an operation for a person, split by state."""

    live: list[AutomationGrant]
    expired: list[AutomationGrant]
    revoked: list[AutomationGrant]


def _covers(grant: AutomationGrant, operation: str, user_id: str, groups: frozenset[str] | None) -> bool:
    named = any(isinstance(o, dict) and o.get("name") == operation for o in grant.operations or [])
    who = user_id in (grant.user_ids or []) or bool(groups and groups & set(grant.groups or []))
    return named and who


async def covering(
    session: AsyncSession, org_id: str, user_id: str | None, connector: OrgConnector, operation: str
) -> Covering:
    """The grants of `connector` that name `operation` for the member `user_id` (by name, or by a group they
    carry now); a person who is no longer a member is covered by none."""
    found = Covering([], [], [])
    groups = await groups_of_user(session, org_id, user_id)
    if not user_id or groups is None:
        return found
    rows = (
        await session.execute(
            select(AutomationGrant).where(
                AutomationGrant.org_id == org_id, AutomationGrant.connector_id == connector.id
            )
        )
    ).scalars()
    now = utcnow()
    for row in rows:
        if _covers(row, operation, user_id, groups):
            state = state_of(row, now)
            (
                found.live if state == "live" else found.expired if state == "expired" else found.revoked
            ).append(row)
    return found


async def granted_names(
    session: AsyncSession, org_id: str, user_id: str | None, *, live_only: bool
) -> dict[str, set[str]]:
    """connector name -> the operations granted to the member `user_id` (by name or group): live ones only,
    or every one ever granted (so that a call of a revoked or expired one is refused with why)."""
    groups = await groups_of_user(session, org_id, user_id)
    if not user_id or groups is None:
        return {}
    rows = (
        await session.execute(
            select(AutomationGrant, OrgConnector)
            .join(OrgConnector, OrgConnector.id == AutomationGrant.connector_id)
            .where(AutomationGrant.org_id == org_id)
        )
    ).all()
    now = utcnow()
    found: dict[str, set[str]] = {}
    for row, connector in rows:
        if live_only and state_of(row, now) != "live":
            continue
        for operation in row.operations or []:
            name = str(operation.get("name") or "") if isinstance(operation, dict) else ""
            if name and _covers(row, name, user_id, groups):
                found.setdefault(connector.name, set()).add(name)
    return found


async def authorize(
    session: AsyncSession,
    org_id: str,
    user_id: str | None,
    connector: OrgConnector,
    operation: str,
    arguments: dict[str, Any],
) -> str:
    """The id of a live grant that allows this call (its constraint, if any, satisfied), or `GrantRefused`:
    `grant_constraint` when live grants name it but the arguments leave every one, `grant_expired` when only
    expired ones do, `not_granted` otherwise (revoked, no longer in the group, never granted)."""
    found = await covering(session, org_id, user_id, connector, operation)
    name = f"{connector.name}.{operation}"
    outside: tuple[str, str] | None = None
    for row in found.live:
        spec = next(
            (o for o in row.operations or [] if isinstance(o, dict) and o.get("name") == operation), {}
        )
        constraint = spec.get("arguments")
        miss = violation(constraint, arguments) if isinstance(constraint, dict) else None
        if miss is None:
            return row.id
        outside = outside or miss
    if outside is not None:
        path, message = outside
        raise GrantRefused(
            GRANT_CONSTRAINT,
            f"`{name}` was called with arguments outside what its grant allows, at {path}: {message}. "
            "Nothing was sent: an administrator granted this operation for narrower arguments",
        )
    if found.expired:
        raise GrantRefused(
            GRANT_EXPIRED,
            f"the grant of `{name}` to your automations expired: nothing was sent. Ask an administrator to "
            "grant it again",
        )
    raise GrantRefused(
        NOT_GRANTED,
        f"`{name}` is not granted to your automations (the grant was revoked, or you are no longer in its "
        "group): nothing was sent",
    )
