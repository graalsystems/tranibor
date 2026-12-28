# SPDX-License-Identifier: Apache-2.0
"""The standing delegation of a task (ADR 0137 points 3-4, S63-14).

A person agrees, once, that a `delegation: read_only` task reads on their behalf while they are away. The
agreement is the EXACT list of needs (with their operations) the manifest's task declares: `POST` without
`agree_to` equal to it is a 409 that shows it. Read-only only: a task that lists a write need cannot be
delegated, and a write attempted under a delegation is a typed refusal (`write_under_delegation`): a task
has no conversation to confirm in, so there is no proposal to make (S63-10's `conversation_actions` belong
to a conversation).

What a delegation holds: the needs, the expiry (90 days by default, capped by the installation's
`policy_overrides.delegation.max_days`), the digest of the task's needs in the manifest installed at
agreement, and, when a `user_exchange` need is read, an OFFLINE token of the identity provider
(`offline_access`) sealed at `user/<id>/delegation/<delegation id>`. A delegated read draws a token from it
per call exactly as a conversation's does (`identity_exchange`), a `user_consent` need uses the person's
connected account, and each read is journaled with the delegation's id.

A delegation that holds an offline token ends at the sooner of the days agreed and of how long the identity
provider lets an offline session live (`TRANIBOR_OFFLINE_SESSION_MAX_DAYS`, ADR 0356 §8): `end_of` alone says
when, and which of the two bounds it is.

Where the offline token comes from (ADR 0137, amendment of 2026-12-19): the provider is asked for it by
token exchange, and when it refuses, as Keycloak always does, `POST` answers 409 `offline_consent_required`
with a `consent_url`. That URL starts the console's own sign-in (`/auth/login?consent=…`) asking
`offline_access`; the callback checks it is the same person and grants the delegation with the offline
token of that code exchange (`grant(consented=…)`). The pending agreement travels signed (`consent_ticket`),
for ten minutes, and serves once: a delegation of the task granted since it was issued refuses it.

A provider such as Keycloak keeps ONE offline session per person and client, which all of the person's
offline tokens share: revoking one at the provider ends every one. So a revocation tells the provider only
when no other live delegation of the person still holds an offline token; the sealed copy is deleted in
every case.

`check` is the one place a delegation is judged, at every read and every scheduled run, from the clock and
from the rows: revoked, expired, the person left the audience or the organisation, or the digest of the
task's needs changed (a new agreement is then needed) all refuse it and mark it `suspended`, with the
reason. Nothing is cached.

A delegation may cover an automation instead of a task (S102-12, ADR 0338 §2): `artifact_id` and
`script_digest` name it, and `automation_delegations` grants it and reads under it. It shares this module's
consent round trip (its pending agreement names the artifact and the revision instead of the task), its
sealing, its revocation and the rule of the shared offline session, its reminder and `check`, whose last
conditions are then the automation's (`automation_delegations.reason_of`).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal
from urllib.parse import quote, urlencode

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core import utcnow
from tranibor_core.secrets import SecretNotFound

from ..audit import record as audit
from ..config import Settings, get_settings
from ..db.models import (
    AssistantInstallation,
    AssistantRead,
    AssistantToolBinding,
    ConnectedAccount,
    Delegation,
    Membership,
    Organization,
    OrgConnector,
    TaskSubscription,
    User,
)
from ..errors import ApiError, conflict, not_found, unprocessable
from ..rbac import Permission, Principal
from ..schemas.delegations import AutomationDelegationCreate, DelegationCreate, DelegationNeed
from ..schemas.delegations import Delegation as DelegationView
from ..secret_store import SecretStoreUnavailable, get_secret_store
from ..security import read_session, sign_session
from . import assistants, confidential
from .assistant_access import holds
from .assistant_conversations import audience_installation
from .assistant_erasure import USER_ERASERS
from .assistant_memory import subjects_in
from .connected_accounts import CONNECTED, connect_url, state_of
from .identity_exchange import (
    SERVICE,
    USER_CONSENT,
    USER_EXCHANGE,
    Acting,
    IdentityUnavailable,
    issue_offline_token,
    revoke_offline_token,
)
from .org_groups import groups_of

log = structlog.get_logger("choregos.assistant_delegations")

DEFAULT_DAYS: Final = 90
ACTIVE: Final = "active"
SUSPENDED: Final = "suspended"
REVOKED: Final = "revoked"
EXPIRED: Final = "expired"
#: The typed refusal of a `POST` whose offline token the provider would not issue by exchange: the problem
#: carries `consent_url`, where the person agrees at the provider instead (ADR 0137, amendment of 2026-12-19).
OFFLINE_CONSENT_REQUIRED: Final = "offline_consent_required"
CONSENT_PURPOSE: Final = "delegation-consent"
#: How long a pending agreement waits for the provider's answer: the sign-in handshake's ten minutes.
CONSENT_TTL_S: Final = 600


class DelegationRefused(ValueError):  # noqa: N818 - a named refusal, rendered as a typed reason
    """A delegated read or write the delegation does not allow. `code` is the typed reason, `status` the one a
    run's tool call answers with."""

    status: int = 403

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def secret_name(user_id: str, delegation_id: str) -> str:
    return f"user/{user_id}/delegation/{delegation_id}"


# -- the consent at the provider ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PendingConsent:
    """An agreement a person gave in the console, waiting for the provider's offline token: what `POST`
    received, the digest of the needs it showed, the person, and when it was asked (a delegation of the task
    granted since then has used it)."""

    user_id: str
    org: str
    assistant: str
    task: str
    agree_to: list[str]
    expires_in_days: int | None
    digest: str
    asked_at: float
    #: An automation's agreement (S102-12): its artifact and the version of the revision, instead of a task.
    artifact: str | None = None
    version: int | None = None

    def body(self) -> DelegationCreate:
        return DelegationCreate(
            org=self.org,
            assistant=self.assistant,
            task=self.task,
            agree_to=self.agree_to,
            expires_in_days=self.expires_in_days,
        )

    def automation_body(self) -> AutomationDelegationCreate:
        return AutomationDelegationCreate(
            version=self.version, agree_to=self.agree_to, expires_in_days=self.expires_in_days
        )

    def claims(self) -> dict[str, Any]:
        """What the sign-in's signed `state` carries."""
        claims: dict[str, Any] = {
            "u": self.user_id,
            "o": self.org,
            "a": self.assistant,
            "t": self.task,
            "g": self.agree_to,
            "e": self.expires_in_days,
            "h": self.digest,
            "s": self.asked_at,
        }
        if self.artifact is not None:
            claims |= {"r": self.artifact, "v": self.version}
        return claims

    @classmethod
    def of(cls, claims: object) -> PendingConsent | None:
        if not isinstance(claims, dict):
            return None
        try:
            agree_to = claims["g"]
            days = claims.get("e")
            artifact, version = claims.get("r"), claims.get("v")
            if not isinstance(agree_to, list) or not (days is None or isinstance(days, int)):
                return None
            if not (artifact is None or isinstance(artifact, str)) or not (
                version is None or isinstance(version, int)
            ):
                return None
            return cls(
                user_id=str(claims["u"]),
                org=str(claims["o"]),
                assistant=str(claims["a"]),
                task=str(claims["t"]),
                agree_to=[str(n) for n in agree_to],
                expires_in_days=days,
                digest=str(claims["h"]),
                asked_at=float(claims["s"]),
                artifact=artifact,
                version=version,
            )
        except (KeyError, TypeError, ValueError):
            return None

    def return_path(self) -> str:
        """The console page the person agreed on: the assistant's tasks, or the automation's page."""
        if self.artifact is not None:
            return f"/artifacts/{quote(self.artifact, safe='')}"
        return f"/assistants/{quote(self.org, safe='')}/{quote(self.assistant, safe='')}?tab=Tasks"


@dataclass(frozen=True)
class Consented:
    """The provider's answer to a consent: its offline token, for the agreement it was asked for."""

    pending: PendingConsent
    offline_token: str = field(repr=False)


def consent_ticket(pending: PendingConsent, settings: Settings | None = None) -> str:
    claims = pending.claims() | {"exp": int(time.time()) + CONSENT_TTL_S}
    return sign_session(claims, settings, purpose=CONSENT_PURPOSE)


def read_consent_ticket(ticket: str, settings: Settings | None = None) -> PendingConsent | None:
    """The pending agreement a ticket carries, or `None` when it is forged, expired or malformed."""
    return PendingConsent.of(read_session(ticket, settings, purpose=CONSENT_PURPOSE))


def consent_url(ticket: str) -> str:
    """Where the console sends the person to agree at the provider: its own sign-in, asked for the consent.
    Relative, as the console's sign-in link is: it starts on the host the person is on."""
    return f"/api/v1/auth/login?{urlencode({'consent': ticket})}"


# -- the agreement -----------------------------------------------------------------------------------------


def declared_task(document: dict[str, Any] | None, task: str) -> dict[str, Any] | None:
    return next(
        (t for t in (document or {}).get("tasks") or [] if isinstance(t, dict) and t.get("name") == task),
        None,
    )


def agreement_of(document: dict[str, Any], declared: dict[str, Any]) -> list[dict[str, Any]]:
    """The needs the task reads, each with its operations, access and identity, as the manifest says."""
    tools = {str(t["need"]): t for t in document.get("tools") or [] if isinstance(t, dict) and "need" in t}
    found: list[dict[str, Any]] = []
    for need in declared.get("needs") or []:
        tool = tools.get(str(need))
        if tool is None:
            raise unprocessable(f"the task lists the need `{need}`, which the assistant does not declare")
        found.append(
            {
                "need": str(need),
                "operations": [str(o) for o in tool.get("operations") or []],
                "access": str(tool.get("access") or "read"),
                "identity": str(tool.get("identity") or SERVICE),
            }
        )
    return found


async def readable_agreement(
    session: AsyncSession, row: AssistantInstallation, document: dict[str, Any], declared: dict[str, Any]
) -> list[dict[str, Any]]:
    """The needs a person agrees to: the task's needs, less an optional one that is not bound or is switched
    off. Such a need offers no tool, so the task cannot read it, and agreeing to it would agree to nothing;
    refusing the delegation for it would stop the task's scheduled runs for a source it does not have. Bound
    later, it changes the agreement's digest, and the person agrees again before a run reads it."""
    agreement = agreement_of(document, declared)
    optional = {
        str(t["need"])
        for t in document.get("tools") or []
        if isinstance(t, dict) and "need" in t and not t.get("required", True)
    }
    if not optional & {n["need"] for n in agreement}:
        return agreement
    bound = await _bound(session, row.id)
    return [
        n
        for n in agreement
        if n["need"] not in optional or (n["need"] in bound and bound[n["need"]][0].enabled)
    ]


def digest_of(task: str, agreement: list[dict[str, Any]]) -> str:
    """The digest of what a person agreed to: the task and its needs with operations, access and identity."""
    canonical = json.dumps(
        {"task": task, "needs": sorted(agreement, key=lambda n: n["need"])},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def max_days_of(row: AssistantInstallation) -> int:
    declared = ((row.policy_overrides or {}).get("delegation") or {}).get("max_days")
    if isinstance(declared, int) and not isinstance(declared, bool) and declared >= 1:
        return declared
    return DEFAULT_DAYS


def _utc(moment: datetime) -> datetime:
    """SQLite hands datetimes back naive: they were stored in UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


BoundedBy = Literal["agreement", "identity_provider"]


def end_of(row: Delegation) -> tuple[datetime, BoundedBy]:
    """When the delegation ends, and which bound says so (ADR 0356 §8). One that holds an offline token ends
    at the sooner of its `expires_at` and the provider's bound counted from the grant; judged here rather than
    written over the rows, so that it holds for a delegation granted before the setting. Without an offline
    token, the provider's bound does not concern it."""
    agreed = _utc(row.expires_at)
    days = get_settings().offline_session_max_days
    if days is None or not row.secret_ref:
        return agreed, "agreement"
    bound = _utc(row.granted_at) + timedelta(days=days)
    return (bound, "identity_provider") if bound <= agreed else (agreed, "agreement")


def status_of(row: Delegation, now: datetime) -> str:
    if row.revoked_at is not None or row.status == REVOKED:
        return REVOKED
    if end_of(row)[0] <= now:
        return EXPIRED
    return row.status


# -- grant -------------------------------------------------------------------------------------------------


async def _bound(session: AsyncSession, installation_id: str) -> dict[str, tuple[AssistantToolBinding, str]]:
    rows = await session.execute(
        select(AssistantToolBinding, OrgConnector.name)
        .join(OrgConnector, OrgConnector.id == AssistantToolBinding.connector_id)
        .where(AssistantToolBinding.installation_id == installation_id)
    )
    return {b.need: (b, name) for b, name in rows.all()}


async def _subscription(
    session: AsyncSession, row: AssistantInstallation, user_id: str, task: str
) -> TaskSubscription | None:
    return (
        await session.execute(
            select(TaskSubscription).where(
                TaskSubscription.installation_id == row.id,
                TaskSubscription.user_id == user_id,
                TaskSubscription.task == task,
            )
        )
    ).scalar_one_or_none()


def view_of(row: Delegation, org: str, assistant: str, now: datetime) -> DelegationView:
    return DelegationView(
        id=row.id,
        org=org,
        assistant=assistant,
        task=row.task,
        needs=[
            DelegationNeed(need=n["need"], operations=n["operations"], identity=n["identity"])
            for n in row.needs
        ],
        granted_at=row.granted_at,
        expires_at=end_of(row)[0],
        revoked_at=row.revoked_at,
        status=status_of(row, now),
        suspended_reason=row.suspended_reason,
        manifest_digest=row.manifest_digest,
        reminded_at=row.reminded_at,
        artifact=row.artifact_id,
        script_digest=row.script_digest,
    )


async def grant(
    session: AsyncSession,
    principal: Principal,
    body: DelegationCreate,
    *,
    now: datetime | None = None,
    consented: Consented | None = None,
) -> DelegationView:
    """`POST /me/delegations`. 404 outside the audience; 422 for a task that cannot be delegated; 409 with
    the needs when `agree_to` differs from them, when the installation is not ready, a need is unbound, a
    `user_consent` account is not connected, or the person has not subscribed to the task; 409
    `offline_consent_required` with its `consent_url` when the provider would not issue the offline token by
    exchange. An optional need that is not bound is not part of the agreement (`readable_agreement`).

    `consented`: the sign-in callback's, after the person agreed at the provider. Its offline token is sealed
    instead of asking for one; the needs must still be the ones the person was shown (their digest), and a
    delegation of the task granted since the consent was asked refuses it (it serves once)."""
    now = now or utcnow()
    organisation, row = await audience_installation(session, principal, body.org, body.assistant)
    document = await assistants.manifest(session, row)
    declared = declared_task(document, body.task)
    if document is None or declared is None:
        raise not_found("Task", body.task)
    if declared.get("delegation") != "read_only":
        raise unprocessable(f"the task `{body.task}` does not read under a delegation (`delegation: none`)")
    # A write need refuses the delegation even unbound: binding it later must not make the task a writer.
    writes = [n["need"] for n in agreement_of(document, declared) if n["access"] != "read"]
    if writes:
        raise unprocessable(
            f"a task that lists a write need cannot be delegated (a delegation is read-only): {writes}"
        )
    agreement = await readable_agreement(session, row, document, declared)
    wanted = [n["need"] for n in agreement]
    if sorted(body.agree_to) != sorted(wanted):
        raise conflict(
            f"a delegation of `{body.task}` is the agreement to exactly these needs: {wanted}; "
            "send them in `agree_to` to agree",
            extra={"needs": agreement, "agree_to": wanted},
        )
    status, _ = await assistants.refresh(session, row)
    if status != assistants.READY:
        raise conflict(f"`{body.assistant}` is {status}: it cannot be delegated until it is ready")
    sub = await _subscription(session, row, principal.user_id, body.task)
    if sub is None:
        raise conflict(
            f"subscribe to the task `{body.task}` first: a delegation is linked to the subscription"
        )
    await _require_bound_and_connected(session, row, organisation, principal.user_id, agreement)
    digest = digest_of(body.task, agreement)
    if consented is not None:
        await _require_fresh_consent(session, row, principal.user_id, consented.pending, digest)
    bound = await _bound(session, row.id)
    days = min(body.expires_in_days or DEFAULT_DAYS, max_days_of(row))
    delegation = Delegation(
        org_id=row.org_id,
        installation_id=row.id,
        user_id=principal.user_id,
        task=body.task,
        needs=[
            {
                "need": n["need"],
                "operations": n["operations"],
                "identity": n["identity"],
                # What the need was bound to when the person agreed: a re-binding is a new agreement.
                "connector": bound[n["need"]][1],
                "binding_identity": bound[n["need"]][0].identity,
            }
            for n in agreement
        ],
        granted_at=now,
        expires_at=now + timedelta(days=days),
        manifest_digest=digest,
        status=ACTIVE,
    )
    session.add(delegation)
    await session.flush()
    if any(n["identity"] == USER_EXCHANGE for n in agreement):
        if consented is not None:
            await _seal(session, row, delegation, consented.offline_token)
        else:
            pending = PendingConsent(
                user_id=principal.user_id,
                org=organisation.slug,
                assistant=row.slug,
                task=body.task,
                agree_to=wanted,
                expires_in_days=body.expires_in_days,
                digest=digest,
                asked_at=now.timestamp(),
            )
            await _seal_offline_token(session, row, delegation, pending)
    previous = list(
        (
            await session.execute(
                select(Delegation).where(
                    Delegation.installation_id == row.id,
                    Delegation.user_id == principal.user_id,
                    Delegation.task == body.task,
                    Delegation.artifact_id.is_(None),
                    Delegation.id != delegation.id,
                    Delegation.revoked_at.is_(None),
                )
            )
        ).scalars()
    )
    for old in previous:
        await _revoke(session, old, now)
    sub.delegation_id = delegation.id
    sub.last_refusal = None
    await audit(
        session,
        principal,
        "assistant.delegation.granted",
        org_id=row.org_id,
        target_type="delegation",
        target_id=delegation.id,
        organisation=organisation.slug,
        task=body.task,
        needs=wanted,
        expires_at=delegation.expires_at.isoformat(),
        offline_token="consented" if consented is not None else "exchanged",
    )
    return view_of(delegation, organisation.slug, row.slug, now)


async def _require_fresh_consent(
    session: AsyncSession, row: AssistantInstallation, user_id: str, pending: PendingConsent, digest: str
) -> None:
    """A consent serves once, for the needs it showed: a delegation of the task granted since it was asked
    used it (or replaced it), and needs that changed since are a new agreement."""
    if pending.digest != digest:
        raise conflict("the needs the task reads changed since you agreed: review them and agree again")
    asked = datetime.fromtimestamp(pending.asked_at, tz=UTC)
    granted = (
        await session.execute(
            select(Delegation.granted_at).where(
                Delegation.installation_id == row.id,
                Delegation.user_id == user_id,
                Delegation.task == pending.task,
                Delegation.artifact_id.is_(None),
            )
        )
    ).scalars()
    if any(_utc(moment) >= asked for moment in granted):
        raise conflict("this agreement was already given: a consent at the identity provider serves once")


async def _require_bound_and_connected(
    session: AsyncSession,
    row: AssistantInstallation,
    organisation: Organization,
    user_id: str,
    agreement: list[dict[str, Any]],
) -> None:
    bound = await _bound(session, row.id)
    for need in agreement:
        entry = bound.get(need["need"])
        if entry is None or not entry[0].enabled:
            raise conflict(f"the need `{need['need']}` is not bound: the task cannot read it")
        binding, connector = entry
        if binding.identity != USER_CONSENT:
            continue
        account = (
            await session.execute(
                select(ConnectedAccount).where(
                    ConnectedAccount.org_id == row.org_id,
                    ConnectedAccount.user_id == user_id,
                    ConnectedAccount.connector == connector,
                    ConnectedAccount.status == CONNECTED,
                )
            )
        ).scalar_one_or_none()
        if account is None or state_of(account) != CONNECTED:
            url = connect_url(organisation.slug, connector)
            raise conflict(
                f"connect your `{connector}` account first: open {url}",
                extra={"code": "account_not_connected", "connect_url": url},
            )


async def _seal_offline_token(
    session: AsyncSession, row: AssistantInstallation, delegation: Delegation, pending: PendingConsent
) -> None:
    """The offline token asked of the provider by exchange, sealed; when the provider will not issue it so
    (Keycloak never does), the 409 that sends the person to agree at the provider."""
    if not get_secret_store().available():
        raise conflict("the sealed secret store is not configured: an offline token cannot be kept")
    try:
        token = await issue_offline_token(session, row.org_id, delegation.user_id)
    except IdentityUnavailable as unavailable:
        url = consent_url(consent_ticket(pending))
        raise conflict(
            f"{unavailable}: agree at the identity provider, which then issues it here: open {url}",
            extra={"code": OFFLINE_CONSENT_REQUIRED, "consent_url": url},
        ) from unavailable
    await _seal(session, row, delegation, token)


async def _seal(
    session: AsyncSession, row: AssistantInstallation, delegation: Delegation, token: str
) -> None:
    store = get_secret_store()
    if not store.available():
        raise conflict("the sealed secret store is not configured: an offline token cannot be kept")
    delegation.secret_ref = secret_name(delegation.user_id, delegation.id)
    await store.put(session, row.org_id, delegation.secret_ref, token, delegation.user_id)
    delegation.expires_at = end_of(delegation)[0]  # it holds an offline token now: the provider's bound


# -- revoke ------------------------------------------------------------------------------------------------


async def _read_sealed(session: AsyncSession, delegation: Delegation) -> str | None:
    if not delegation.secret_ref:
        return None
    try:
        return (await get_secret_store().get_many(session, delegation.org_id, [delegation.secret_ref])).get(
            delegation.secret_ref
        )
    except (SecretNotFound, SecretStoreUnavailable):
        return None


async def _another_holds_an_offline_token(
    session: AsyncSession, delegation: Delegation, now: datetime
) -> bool:
    """Whether another live delegation of the person (not revoked, not expired) still holds a sealed offline
    token. Keycloak keeps one offline session per person and client, which all their offline tokens share:
    revoking any one of them at the provider would end the others too."""
    await session.flush()  # the session does not autoflush: a token sealed in this transaction counts
    others = (
        await session.execute(
            select(Delegation).where(
                Delegation.user_id == delegation.user_id,
                Delegation.id != delegation.id,
                Delegation.revoked_at.is_(None),
                Delegation.secret_ref.is_not(None),
            )
        )
    ).scalars()
    return any(end_of(other)[0] > now for other in others)


async def _revoke(session: AsyncSession, delegation: Delegation, now: datetime) -> bool:
    """Revoked at once: the sealed copy is deleted and the row says `revoked`; the offline token is revoked at
    the provider when it has an endpoint and no other live delegation of the person still holds an offline
    token (they share the provider's offline session). Returns whether the provider confirmed a revocation."""
    confirmed = False
    sealed = await _read_sealed(session, delegation)
    if sealed and not await _another_holds_an_offline_token(session, delegation, now):
        confirmed = await revoke_offline_token(sealed)
    elif sealed:
        log.info("delegation.provider_revocation_deferred", delegation=delegation.id)
    if delegation.secret_ref:
        try:
            await get_secret_store().delete(session, delegation.org_id, delegation.secret_ref)
        except SecretStoreUnavailable:
            log.warning("delegation.secret_not_deleted", delegation=delegation.id)
        delegation.secret_ref = None
    delegation.status = REVOKED
    delegation.revoked_at = now
    delegation.suspended_reason = None
    await session.flush()
    return confirmed


async def end_for_artifacts(session: AsyncSession, artifact_ids: list[str]) -> int:
    """Every delegation of these automations still standing is revoked (sealed token deleted, provider told
    when it may be), before their artifacts are erased (S102-12): the foreign key's cascade would leave the
    sealed token behind. Returns how many."""
    if not artifact_ids:
        return 0
    now = utcnow()
    rows = (
        (
            await session.execute(
                select(Delegation).where(
                    Delegation.artifact_id.in_(artifact_ids), Delegation.revoked_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    for delegation in rows:
        await _revoke(session, delegation, now)
    return len(rows)


async def end_all_of(session: AsyncSession, user_id: str, *, org_id: str | None = None) -> int:
    """Every delegation of one person still standing is revoked (sealed token deleted, provider told), by
    an administrator's gesture on the account: merging it into another (ADR 0325); with `org_id`, those of
    one organisation, when their space there freezes (ADR 0348 §10). Returns how many."""
    now = utcnow()
    where = [Delegation.user_id == user_id, Delegation.revoked_at.is_(None)]
    if org_id is not None:
        where.append(Delegation.org_id == org_id)
    rows = (await session.execute(select(Delegation).where(*where))).scalars().all()
    for delegation in rows:
        await _revoke(session, delegation, now)
    return len(rows)


async def revoke(
    session: AsyncSession, principal: Principal, delegation_id: str, *, now: datetime | None = None
) -> None:
    """`DELETE /me/delegations/{id}`: the person's own delegation only (404 otherwise, even for an
    administrator)."""
    now = now or utcnow()
    delegation = await session.get(Delegation, delegation_id)
    if delegation is None or delegation.user_id != principal.user_id:
        raise not_found("Delegation", delegation_id)
    if delegation.revoked_at is None:
        await _revoke(session, delegation, now)
        organisation = await session.get(Organization, delegation.org_id)
        await audit(
            session,
            principal,
            "assistant.delegation.revoked",
            org_id=delegation.org_id,
            target_type="delegation",
            target_id=delegation.id,
            organisation=organisation.slug if organisation is not None else "",
            task=delegation.task,
        )


async def mine(
    session: AsyncSession, principal: Principal, *, now: datetime | None = None
) -> list[DelegationView]:
    """`GET /me/delegations`: the caller's, most recent first, with their expiry."""
    now = now or utcnow()
    rows = (
        await session.execute(
            select(Delegation, Organization.slug, AssistantInstallation.slug)
            .join(Organization, Organization.id == Delegation.org_id)
            .join(AssistantInstallation, AssistantInstallation.id == Delegation.installation_id)
            .where(Delegation.user_id == principal.user_id)
            .order_by(Delegation.granted_at.desc(), Delegation.id)
        )
    ).all()
    return [view_of(d, org, slug, now) for d, org, slug in rows]


# -- judging a delegation ----------------------------------------------------------------------------------


async def check(session: AsyncSession, delegation: Delegation, *, now: datetime | None = None) -> str | None:
    """Why the delegation cannot be used now, or `None`. A refused delegation is marked `suspended` with the
    reason (`revoked` stays `revoked`); one that holds again (the person returned to the audience) is
    `active` again. Judged from the rows and the clock, at every read and every scheduled run."""
    now = now or utcnow()
    if delegation.revoked_at is not None or delegation.status == REVOKED:
        return "the delegation was revoked"
    reason = await _reason(session, delegation, now)
    if reason is None:
        if delegation.status != ACTIVE:
            delegation.status, delegation.suspended_reason = ACTIVE, None
        return None
    delegation.status, delegation.suspended_reason = SUSPENDED, reason
    await session.flush()
    return reason


async def _reason(session: AsyncSession, delegation: Delegation, now: datetime) -> str | None:
    ends, bounded_by = end_of(delegation)
    if ends <= now:
        if bounded_by == "identity_provider":
            return "the delegation has expired: your identity provider ended the session, agree to it again"
        return "the delegation has expired: agree to it again"
    organisation = await session.get(Organization, delegation.org_id)
    row = await session.get(AssistantInstallation, delegation.installation_id)
    user = await session.get(User, delegation.user_id)
    if organisation is None or row is None or user is None:
        return "the person or the assistant no longer exists"
    membership = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.org_id == organisation.id,
                Membership.project_id.is_(None),
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        return "the person is no longer a member of the organisation (disabled or removed)"
    principal = Principal(
        user_id=user.id,
        email=user.email,
        org_roles={organisation.slug: Role(membership.role)},
        confidential=await confidential.marked(session, {organisation.id: organisation.slug}),
        groups=await groups_of(session, user),
    )
    if not holds(principal, Permission.ASSISTANT_USE, organisation.slug, row):
        return "the person is no longer in the assistant's audience"
    if delegation.artifact_id is not None:
        from .automation_delegations import reason_of  # it reads this module's delegations

        return await reason_of(session, delegation, user)
    document = await assistants.manifest(session, row)
    declared = declared_task(document, delegation.task)
    if document is None or declared is None or declared.get("delegation") != "read_only":
        return "the task is no longer a delegated task of the assistant: agree to it again"
    try:
        digest = digest_of(delegation.task, await readable_agreement(session, row, document, declared))
    except ApiError:  # a need the manifest no longer declares is a changed agreement
        return "the needs the task reads changed since you agreed: agree to them again"
    if digest != delegation.manifest_digest:
        return "the needs the task reads changed since you agreed: agree to them again"
    bound = await _bound(session, row.id)
    for agreed in delegation.needs:
        entry = bound.get(agreed["need"])
        if (
            entry is None
            or not entry[0].enabled
            or entry[1] != agreed.get("connector")
            or entry[0].identity != agreed.get("binding_identity")
        ):
            return (
                f"the need `{agreed['need']}` is not bound as it was when you agreed (another source or "
                "another identity): agree to it again"
            )
    return None


# -- reading under it --------------------------------------------------------------------------------------


def acting_for(
    delegation: Delegation, row: AssistantInstallation, user: User, binding: AssistantToolBinding
) -> Acting | None:
    """Who a delegated read of this need is: `None` (the connector's own identity) for a `service` need, the
    person through the delegation's offline token for `user_exchange`, through their connected account for
    `user_consent`."""
    actor = f"assistant:{row.assistant_name}"
    subject = user.oidc_sub or user.id
    if binding.identity == USER_EXCHANGE:
        return Acting(
            USER_EXCHANGE,
            user_id=user.id,
            subject=subject,
            org_id=delegation.org_id,
            actor=actor,
            refresh_secret=delegation.secret_ref or "",
        )
    if binding.identity == USER_CONSENT:
        return Acting(USER_CONSENT, user_id=user.id, subject=subject, org_id=delegation.org_id, actor=actor)
    return None


async def guard_read(
    session: AsyncSession,
    delegation: Delegation,
    row: AssistantInstallation,
    *,
    need: str,
    access: str,
    binding: AssistantToolBinding,
    operation: str = "",
    now: datetime | None = None,
) -> Acting | None:
    """Everything a delegated read must satisfy before it reaches a source; the identity to call under.
    `DelegationRefused` says which rule refused it."""
    if access != "read":
        raise DelegationRefused(
            "write_under_delegation",
            "a delegation is read-only and a task has no conversation to confirm a write in: "
            "the write is not made",
        )
    reason = await check(session, delegation, now=now)
    if reason is not None:
        raise DelegationRefused("delegation_refused", reason)
    agreed = next((n for n in delegation.needs if n["need"] == need), None)
    if agreed is None:
        raise DelegationRefused("outside_agreement", f"the need `{need}` is not part of what you agreed to")
    if operation not in agreed["operations"]:
        raise DelegationRefused(
            "outside_agreement", f"the operation `{need}__{operation}` is not part of what you agreed to"
        )
    user = await session.get(User, delegation.user_id)
    if user is None:
        raise DelegationRefused("delegation_refused", "the person no longer exists")
    return acting_for(delegation, row, user, binding)


async def journal(
    session: AsyncSession,
    delegation: Delegation,
    *,
    need: str,
    operation: str,
    result: dict[str, Any],
    now: datetime | None = None,
) -> None:
    """One line of the reads journal for a delegated read: the need, the operation, the subject the result
    carries, the delegation's id; never the content."""
    found = subjects_in(result.get("structuredContent"))
    session.add(
        AssistantRead(
            org_id=delegation.org_id,
            installation_id=delegation.installation_id,
            user_id=delegation.user_id,
            need=need,
            operation=operation,
            subject_type=found[0]["type"] if found else None,
            subject_key=found[0]["key"] if found else None,
            delegation_id=delegation.id,
            at=now or utcnow(),
        )
    )


# -- the reminder before expiry ----------------------------------------------------------------------------

REMIND_DAYS: Final = 7


def remind_days_of(row: AssistantInstallation) -> int:
    """How many days before the end the person is told: `policy_overrides.delegation.remind_days`, else 7."""
    declared = ((row.policy_overrides or {}).get("delegation") or {}).get("remind_days")
    if isinstance(declared, int) and not isinstance(declared, bool) and declared >= 1:
        return declared
    return REMIND_DAYS


async def remind_expiring(session: AsyncSession, now: datetime | None = None) -> int:
    """Tells each person whose live delegation ends within `remind_days` (`end_of`), once per delegation; the
    number of reminders. A delegation that is revoked, expired or already reminded is left alone. Runs at the
    platform scope, as the scheduler pass does.

    A task's: through the installation's `email` notifier (`task_delivery`), and nothing without one (the
    console shows its expiry). An automation's, only while it has a schedule that is on, the one thing the
    agreement serves: a personal notice (`automation_agreement_ending`, ADR 0246) with the link to its page,
    and the installation's e-mail only when no connector of the person's channels can carry that notice, so
    that nobody is told twice."""
    now = now or utcnow()
    rows = (
        (
            await session.execute(
                select(Delegation).where(Delegation.revoked_at.is_(None), Delegation.reminded_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    sent = 0
    for delegation in rows:
        installation = await session.get(AssistantInstallation, delegation.installation_id)
        user = await session.get(User, delegation.user_id)
        ends, _ = end_of(delegation)
        if installation is None or user is None or ends <= now:
            continue
        if ends - now > timedelta(days=remind_days_of(installation)):
            continue
        remind = _remind_of_task if delegation.artifact_id is None else _remind_of_automation
        if await remind(session, delegation, installation, user):
            delegation.reminded_at = now
            sent += 1
    await session.flush()
    return sent


async def _remind_of_task(
    session: AsyncSession, delegation: Delegation, installation: AssistantInstallation, user: User
) -> bool:
    return await _email_reminder(
        delegation,
        installation,
        user,
        title=f"Your delegation of {delegation.task} ends soon",
        body=(
            f"The standing delegation that lets `{delegation.task}` of `{installation.slug}` "
            f"read on your behalf ends on {end_of(delegation)[0]:%Y-%m-%d}. Agree to it again to keep the "
            "task running while you are away."
        ),
        context={"task": delegation.task, "delegation": delegation.id},
    )


async def _remind_of_automation(
    session: AsyncSession, delegation: Delegation, installation: AssistantInstallation, user: User
) -> bool:
    from . import automations, personal_notices  # `automations` reads this module's delegations

    artifact = str(delegation.artifact_id)
    if not await automations.scheduled(session, artifact):
        return False
    if not await automations.tell_agreement_ending(session, delegation):
        return False  # not queued: tried again at the next pass
    from .task_delivery import notifier_for

    if notifier_for(installation, "email") is None or await personal_notices.carried_by_a_connector(
        session, delegation.org_id, user
    ):
        return True
    return await _email_reminder(
        delegation,
        installation,
        user,
        title="Your agreement to an automation's reads ends soon",
        body=(
            "The standing delegation that lets one of your automations read in your name on its "
            f"schedule ends on {end_of(delegation)[0]:%Y-%m-%d}. Renew it on its page to keep its schedule "
            "running."
        ),
        context={"artifact": artifact, "delegation": delegation.id},
    )


async def _email_reminder(
    delegation: Delegation,
    installation: AssistantInstallation,
    user: User,
    *,
    title: str,
    body: str,
    context: dict[str, str],
) -> bool:
    """Whether the reminder left by the installation's `email` notifier; False without one."""
    from tranibor_core.domain import Message

    from .task_delivery import notifier_for

    notifier = notifier_for(installation, "email")
    if notifier is None:
        return False
    try:
        await notifier.send(user.email, Message(title=title, body=body, context=context))
    except Exception as failure:  # a failed send is tried again at the next pass
        log.warning("delegation.reminder_failed", delegation=delegation.id, error=str(failure)[:200])
        return False
    return True


# -- erasure -----------------------------------------------------------------------------------------------


async def _erase(session: AsyncSession, installation: AssistantInstallation, user_id: str) -> int:
    """`DELETE /me/assistants/{org}/{slug}`: the person's delegations there, revoked then deleted."""
    rows = list(
        (
            await session.execute(
                select(Delegation).where(
                    Delegation.installation_id == installation.id, Delegation.user_id == user_id
                )
            )
        ).scalars()
    )
    for delegation in rows:
        if delegation.revoked_at is None:
            await _revoke(session, delegation, utcnow())
        linked = await session.execute(
            select(TaskSubscription).where(TaskSubscription.delegation_id == delegation.id)
        )
        for sub in linked.scalars():
            sub.delegation_id = None
        await session.delete(delegation)
    await session.flush()
    return len(rows)


USER_ERASERS["delegations"] = _erase
