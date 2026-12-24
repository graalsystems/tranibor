# SPDX-License-Identifier: Apache-2.0
"""The second approval of a plugin that brings a server (ADR 0093 §4, ADR 0050, S43-05).

A plugin that brings a server runs code the organisation did not write, with the secrets an
administrator gives it: one administrator's word is not enough, as for a high-risk skill (S32-06). An
install or upgrade of such a plugin is therefore checked in full (the installer's `check`, nothing
written), then RECORDED here at the exact version and content digest that was checked, and the route
answers 202. Nothing is installed until an administrator other than the requester approves; the plugin
is then obtained again, and installed only if the source still serves the same digest.

A default plugin (S43-05's start-up reconcile) is requested by the platform (`requested_by` is `None`):
any administrator of the organisation is then the second person, the operator who listed it being the
first.

A request is for the plugin as it stood when it was asked: it is superseded, and leaves the console, once
it no longer moves anything. An install is superseded when the plugin is installed meanwhile; an upgrade
when the organisation already runs its version or a later one; and every request when a newer one is
recorded for the same plugin, so an administrator only ever sees the last gesture.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any, Final, Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.plugins import Plugin

from ..audit import record
from ..db.base import utcnow
from ..db.models import OrgPlugin, OrgPluginApproval
from ..errors import conflict, forbidden, not_found
from ..rbac import SYSTEM, Principal
from ..schemas.plugins import PluginApprovalDto, PluginGateReason
from .plugin_sources import structured_reasons
from .plugin_supply import semver_key
from .second_person import is_sole_admin

if TYPE_CHECKING:
    from .plugin_sources import PluginGate

#: What `plugin.install` and `plugin.upgrade` carry when the operator's `approval.single` stood for the second
#: person (ADR 0231 option A).
SOURCE_POLICY = "source_policy"
#: What they carry when the deployment turned the second approval off
#: (`TRANIBOR_PLUGIN_SECOND_APPROVAL=false`,
#: ADR 0322): one authorised administrator, person or token, stands for the second person.
DEPLOYMENT: Final = "deployment"

INSTALL = "install"
UPGRADE = "upgrade"
PENDING = "pending"
APPROVED = "approved"
#: A pending request a later gesture made moot (see the module's docstring): kept for the history.
SUPERSEDED = "superseded"
#: What `check_second_person` answers when the requester approves their own request.
SOLE_ADMIN: Final = "sole_admin"


async def request(
    session: AsyncSession,
    org_id: str,
    action: str,
    source: str,
    plugin: Plugin,
    reasons: tuple[str, ...],
    principal: Principal | None,
    *,
    default: bool = False,
) -> tuple[OrgPluginApproval, bool]:
    """The pending request for this plugin's content in this organisation, recorded once: asking again
    for the same digest answers the request already waiting. `(row, created)`."""
    found = (
        await session.execute(
            select(OrgPluginApproval).where(
                OrgPluginApproval.org_id == org_id,
                OrgPluginApproval.name == plugin.name,
                OrgPluginApproval.digest == plugin.digest,
                OrgPluginApproval.action == action,
                OrgPluginApproval.status == PENDING,
            )
        )
    ).scalar_one_or_none()
    if found is not None:
        return found, False
    row = OrgPluginApproval(
        org_id=org_id,
        action=action,
        source=source,
        name=plugin.name,
        version=plugin.version,
        digest=plugin.digest,
        reason="; ".join(reasons),
        reasons=structured_reasons(reasons),
        is_default=default,
        requested_by=principal.email if principal is not None else None,
        status=PENDING,
    )
    session.add(row)
    await session.flush()
    await record(session, principal or SYSTEM, "plugin.approval.request", org_id=org_id,
                 target_type="plugin", target_id=plugin.name, request=action, version=plugin.version,
                 digest=plugin.digest, reason=row.reason, default=default)  # fmt: skip
    await settle(session, org_id, plugin.name, principal, keep=row)
    return row, True


def superseded(row: OrgPluginApproval, installed: OrgPlugin | None) -> bool:
    """Whether a pending request no longer moves anything, given what the organisation runs: an install of a
    plugin installed meanwhile, an upgrade to the installed content, version or an earlier one."""
    if installed is None:
        return row.action == UPGRADE
    if row.action == INSTALL or row.digest == installed.digest:
        return True
    return semver_key(row.version) <= semver_key(installed.version)


def current(
    rows: Sequence[OrgPluginApproval], installed: Iterable[OrgPlugin]
) -> tuple[list[OrgPluginApproval], list[OrgPluginApproval]]:
    """`(kept, superseded)`: the requests as the console shows them, and the pending ones a later gesture made
    moot. Of a plugin's pending requests, only the last recorded is kept, and only if it still moves
    something; every decided request is kept, it is history."""
    by_name = {p.name: p for p in installed}
    last: dict[str, OrgPluginApproval] = {}
    for row in rows:
        if row.status == PENDING:
            seen = last.get(row.name)
            if seen is None or (row.created_at, row.id) > (seen.created_at, seen.id):
                last[row.name] = row
    kept: list[OrgPluginApproval] = []
    gone: list[OrgPluginApproval] = []
    for row in rows:
        moot = row.status == PENDING and (last[row.name] is not row or superseded(row, by_name.get(row.name)))
        if not moot:
            kept.append(row)
        else:
            gone.append(row)
    return kept, gone


async def _installed(session: AsyncSession, org_id: str, name: str | None = None) -> list[OrgPlugin]:
    query = select(OrgPlugin).where(OrgPlugin.org_id == org_id)
    if name is not None:
        query = query.where(OrgPlugin.name == name)
    return list((await session.execute(query)).scalars())


async def settle(
    session: AsyncSession,
    org_id: str,
    name: str,
    principal: Principal | None,
    *,
    keep: OrgPluginApproval | None = None,
) -> list[OrgPluginApproval]:
    """Marks `superseded` the pending requests for `name` that no longer move anything (see `current`), each
    audited; `keep`, the request just recorded, is the last gesture and stays. Called after a request is
    recorded and after the plugin is installed or upgraded, whatever the route."""
    rows = list(
        (
            await session.execute(
                select(OrgPluginApproval).where(
                    OrgPluginApproval.org_id == org_id,
                    OrgPluginApproval.name == name,
                    OrgPluginApproval.status == PENDING,
                )
            )
        ).scalars()
    )
    if keep is not None:
        gone = [r for r in rows if r is not keep]
    else:
        _, gone = current(rows, await _installed(session, org_id, name))
    for row in gone:
        row.status, row.decided_at = SUPERSEDED, utcnow()
        await record(session, principal or SYSTEM, "plugin.approval.superseded", org_id=org_id,
                     target_type="plugin", target_id=row.name, request=row.action, version=row.version,
                     digest=row.digest, requested_by=row.requested_by,
                     by=keep.version if keep is not None else "installed")  # fmt: skip
    if gone:
        await session.flush()
    return gone


async def pending_install(session: AsyncSession, org_id: str, name: str) -> OrgPluginApproval | None:
    """A request to install `name` still waiting, whatever its version."""
    return (
        (
            await session.execute(
                select(OrgPluginApproval).where(
                    OrgPluginApproval.org_id == org_id,
                    OrgPluginApproval.name == name,
                    OrgPluginApproval.action == INSTALL,
                    OrgPluginApproval.status == PENDING,
                )
            )
        )
        .scalars()
        .first()
    )


async def listed(session: AsyncSession, org_id: str) -> list[OrgPluginApproval]:
    """The requests, last first, without the pending ones a later gesture made moot: a request recorded
    before requests were superseded on write is left out here too, nothing is written by a read."""
    rows = await session.execute(
        select(OrgPluginApproval)
        .where(OrgPluginApproval.org_id == org_id, OrgPluginApproval.status != SUPERSEDED)
        .order_by(OrgPluginApproval.created_at.desc(), OrgPluginApproval.id)
        .limit(200)
    )
    kept, _ = current(list(rows.scalars()), await _installed(session, org_id))
    return kept


async def pending_one(session: AsyncSession, org_id: str, approval_id: str) -> OrgPluginApproval:
    row = (
        await session.execute(
            select(OrgPluginApproval).where(
                OrgPluginApproval.org_id == org_id, OrgPluginApproval.id == approval_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Plugin approval", approval_id)
    if row.status != PENDING:
        raise conflict(f"the request to {row.action} `{row.name}` {row.version} is already {row.status}")
    if (await settle(session, org_id, row.name, None)) and row.status == SUPERSEDED:
        installed = await _installed(session, org_id, row.name)
        now = f"{installed[0].version} is installed" if installed else "a later request replaced it"
        raise conflict(
            f"the request to {row.action} `{row.name}` {row.version} is superseded: {now}; ask again for "
            "the version you want"
        )
    return row


async def approves_own(
    session: AsyncSession, org_id: str, principal: Principal, *, required: bool = True
) -> Literal["deployment", "sole_admin"] | None:
    """What lets `principal` approve a request they made themselves, as `check_second_person` decides it:
    `deployment` when the deployment turned the second approval off (ADR 0322), `sole_admin` when they are
    the organisation's only administrator; `None` when another administrator approves it. The console words
    its note under the caller's own request from it."""
    if not required:
        return DEPLOYMENT
    if await is_sole_admin(session, org_id, principal):
        return SOLE_ADMIN
    return None


async def check_second_person(
    session: AsyncSession, row: OrgPluginApproval, principal: Principal, *, required: bool = True
) -> str | None:
    """The requester does not approve their own request (ADR 0050), unless they are the organisation's
    only administrator (`sole_admin`: there is nobody else to ask), or the deployment turned the second
    approval off (`required` False, ADR 0322: `deployment`), which also holds for a request recorded before
    it was. What stood for the second person is recorded in the audit; `None` when someone else approves."""
    if not (row.requested_by and row.requested_by.lower() == principal.email.lower()):
        return None
    if (alone := await approves_own(session, row.org_id, principal, required=required)) is not None:
        return alone
    raise forbidden(
        f"you asked to {row.action} `{row.name}` {row.version}: a second administrator approves a "
        "plugin that brings a server"
    )


async def mark_approved(
    session: AsyncSession, row: OrgPluginApproval, principal: Principal, *, waived: str | None = None
) -> None:
    """`waived`: what stood for the second person when the requester approved (`check_second_person`)."""
    row.status, row.decided_by, row.decided_at = APPROVED, principal.email, utcnow()
    await session.flush()
    extra: dict[str, Any] = {}
    if waived == SOLE_ADMIN:
        extra["sole_admin"] = True
    elif waived is not None:
        extra["approval"] = waived
    await record(session, principal, "plugin.approve", org_id=row.org_id, target_type="plugin",
                 target_id=row.name, request=row.action, version=row.version, digest=row.digest,
                 requested_by=row.requested_by, default=row.is_default, **extra)  # fmt: skip
    await settle(session, row.org_id, row.name, principal)


async def record_waiver(
    session: AsyncSession,
    principal: Principal | None,
    org_id: str,
    plugin: Plugin,
    gate: PluginGate,
    *,
    action: str,
    source: str = "",
    by: str = SOURCE_POLICY,
) -> None:
    """The second person was waived: by the source's `approval.single` (`by` = `source_policy`, ADR 0231) or
    because the deployment turned the second approval off (`by` = `deployment`, ADR 0322). Written in the
    install's transaction, before `plugin.install` or `plugin.upgrade`, with what was waived. Nothing is
    waived silently."""
    extra: dict[str, Any]
    if by == DEPLOYMENT:
        extra = {"source": source, "waived_by": "deployment setting TRANIBOR_PLUGIN_SECOND_APPROVAL=false"}
    else:
        assert gate.waived_for is not None
        extra = {"source": gate.waived_for[0], "signer": gate.waived_for[1],
                 "waived_by": "deployment configuration"}  # fmt: skip
    await record(session, principal or SYSTEM, "plugin.approval.waived", org_id=org_id, target_type="plugin",
                 target_id=plugin.name, request=action, version=plugin.version, digest=plugin.digest,
                 reasons=list(gate.waived), approval=by, **extra,
                 requested_by=principal.email if principal is not None else None)  # fmt: skip


async def forget(session: AsyncSession, org_id: str, name: str) -> None:
    """The requests still waiting for a plugin that is uninstalled: there is nothing left to upgrade."""
    await session.execute(
        delete(OrgPluginApproval).where(
            OrgPluginApproval.org_id == org_id,
            OrgPluginApproval.name == name,
            OrgPluginApproval.status == PENDING,
        )
    )


def to_dto(row: OrgPluginApproval) -> PluginApprovalDto:
    return PluginApprovalDto(
        id=row.id,
        action=row.action,
        source=row.source,
        name=row.name,
        version=row.version,
        digest=row.digest,
        reason=row.reason,
        reasons=_reasons(row),
        default=row.is_default,
        requested_by=row.requested_by,
        status=row.status,
        decided_by=row.decided_by,
        created_at=row.created_at,
        decided_at=row.decided_at,
    )


def _reasons(row: OrgPluginApproval) -> list[PluginGateReason] | None:
    """`None` for a request recorded before the reasons were kept structured: its `reason` says them."""
    if row.reasons is None:
        return None
    return [PluginGateReason.model_validate(r) for r in row.reasons]


def pending_body(
    row: OrgPluginApproval, also_installed: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    """The contract's `PluginInstallPending`; `also_installed`, the plugins it requires that the same gesture
    installed before asking (S102-20)."""
    body: dict[str, Any] = {"status": "pending_approval", "approval_id": row.id, "reason": row.reason}
    if row.reasons is not None:
        body["reasons"] = list(row.reasons)
    if also_installed:
        body["also_installed"] = also_installed
    return body


__all__ = [
    "APPROVED",
    "INSTALL",
    "PENDING",
    "SOLE_ADMIN",
    "SUPERSEDED",
    "UPGRADE",
    "approves_own",
    "check_second_person",
    "current",
    "forget",
    "listed",
    "mark_approved",
    "pending_body",
    "pending_install",
    "pending_one",
    "request",
    "settle",
    "superseded",
    "to_dto",
]
