# SPDX-License-Identifier: Apache-2.0
"""The messages that wait for a person's phone to send them (S112-52, ADR 0394).

A row is written once by the effect `phone.message` (`phone_effect.py`), claimed once by one phone of the
person who decided, and ends `sent`, `failed`, `expired` (no phone took it) or `in_doubt` (a phone took it
and did not say). **A message never goes back to `queued`**: nothing here gives it a second time, to another
phone or to the same one.

The row is the record; the action is told after the row is committed, and told again by the pass of every
minute for as long as it has not heard (a signal can be lost, a replica can die between the two).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import Select, and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ActionStatus, SystemActor, Workflow
from tranibor_core import utcnow
from tranibor_core.plugins.apps import PHONE_EFFECT
from tranibor_core.temporal_connection import organisation_scope

from ... import audit
from ...app_sessions import AppContext
from ...config import Settings
from ...db.models import Action, ActionEffect, AppDevice, AppGrant, AppPhoneMessage, UserSession
from ...db.session import after_commit, session_scope
from ...errors import ApiError, conflict, not_found
from ...logging import get_logger
from .. import actions
from . import devices

log = get_logger("tranibor.apps.outbox")

CLAIMED_AT_ONCE: Final = 5
LEASE: Final = timedelta(minutes=3)
#: A queued message this close to its action's deadline is given to no phone: it expires. The pass runs once
#: a minute, and a phone that woke in between would send what the platform is about to call unsent.
LAST_HOUR: Final = timedelta(hours=1)
#: When a report cannot be taken yet, in seconds.
RETRY_AFTER_S: Final = 30
#: The `code` of the 409 of a choice that sends a message while none of the person's phones sends.
PHONE_NEEDED: Final = "phone_needed"

_ENDED: Final = ("sent", "failed", "expired", "in_doubt")
#: An action that may still send or hear of a message.
_RUNNING: Final = (
    ActionStatus.APPROVED.value,
    ActionStatus.RUNNING.value,
    ActionStatus.AWAITING_EVIDENCE.value,
)
#: A system's error name. What a phone says is kept out of the action, the audit and the logs unless it is
#: one: a sentence could hold the message.
_CODE: Final = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


def sends_after(workflow: Workflow, transition_id: str) -> bool:
    """Whether a person's choice of `transition_id` lets a text message leave: the step it arrives at has a
    platform transition with the effect `phone.message`."""
    step = next((t for t in workflow.transitions if t.key == transition_id), None)
    if step is None:
        return False
    return any(
        t.from_ == step.to
        and t.action is not None
        and isinstance(workflow.actor_of(t), SystemActor)
        and any(effect.effect == PHONE_EFFECT for effect in t.action.effects)
        for t in workflow.transitions
    )


def _sending_phones(installation_id: str, user_id: str, now: datetime) -> Select[str, str]:
    """The phones of a person that may send now, as (device, session): sending switched on, a session that
    lives and a grant that holds. A session revoked elsewhere leaves its device's row."""
    return (
        select(AppDevice.id, AppDevice.session_id)
        .join(UserSession, UserSession.id == AppDevice.session_id)
        .where(
            AppDevice.installation_id == installation_id,
            AppDevice.user_id == user_id,
            AppDevice.sends.is_(True),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            UserSession.idle_expires_at > now,
            select(AppGrant.id)
            .where(
                AppGrant.installation_id == installation_id,
                AppGrant.user_id == user_id,
                AppGrant.ended_at.is_(None),
            )
            .exists(),
        )
    )


async def can_send(session: AsyncSession, ctx: AppContext) -> bool:
    """Whether the caller has a phone that sends."""
    found = await session.execute(
        _sending_phones(ctx.installation.id, ctx.principal.user_id, utcnow()).limit(1)
    )
    return found.first() is not None


async def to_send(session: AsyncSession, installation_id: str, user_id: str, sid: str) -> str | None:
    """The newest message that waits for the phone of the session `sid`; None when it has nothing to send,
    or is no phone that sends. What its push is about."""
    now = utcnow()
    phone = await session.execute(
        _sending_phones(installation_id, user_id, now).where(AppDevice.session_id == sid)
    )
    if phone.first() is None:
        return None
    newest = await session.execute(
        _claimable(installation_id, user_id, now)
        .order_by(AppPhoneMessage.created_at.desc(), AppPhoneMessage.id.desc())
        .limit(1)
    )
    row = newest.scalar_one_or_none()
    return row.id if row is not None else None


def _claimable(installation_id: str, user_id: str, now: datetime) -> Select[AppPhoneMessage]:
    return select(AppPhoneMessage).where(
        AppPhoneMessage.installation_id == installation_id,
        AppPhoneMessage.decided_by == user_id,
        AppPhoneMessage.status == "queued",
        AppPhoneMessage.expires_at > now + LAST_HOUR,
        # An action ended some other way sends nothing more.
        AppPhoneMessage.action_id.in_(select(Action.id).where(Action.status.in_(_RUNNING))),
    )


async def _device(session: AsyncSession, ctx: AppContext, sid: str) -> AppDevice:
    device = await devices.of_session(session, ctx, sid)
    if device is None:
        raise conflict("this phone is not registered: register it again", extra={"code": "no_device"})
    return device


async def claim(session: AsyncSession, ctx: AppContext, sid: str) -> list[AppPhoneMessage]:
    """The messages this phone is to send now, oldest first. Each is given to this device and to no other,
    ever: an answer the phone never gets ends in doubt, not in a second sending."""
    device = await _device(session, ctx, sid)
    now = utcnow()
    live = await session.execute(
        _sending_phones(ctx.installation.id, ctx.principal.user_id, now).where(AppDevice.id == device.id)
    )
    if live.first() is None:
        return []
    found = await session.execute(
        _claimable(ctx.installation.id, ctx.principal.user_id, now)
        .order_by(AppPhoneMessage.created_at, AppPhoneMessage.id)
        .limit(CLAIMED_AT_ONCE)
        .with_for_update(skip_locked=True)
    )
    ids = [row.id for row in found.scalars()]
    if not ids:
        return []
    # Compare and set: where rows are not locked (SQLite), of two claims one only moves each row.
    taken = await session.execute(
        update(AppPhoneMessage)
        .where(AppPhoneMessage.id.in_(ids), AppPhoneMessage.status == "queued")
        .values(status="claimed", device_id=device.id, lease_until=now + LEASE)
        .returning(AppPhoneMessage.id)
        .execution_options(synchronize_session=False)
    )
    won = list(taken.scalars())
    if not won:
        return []
    # Ids only: neither the number nor the text is written outside the message's own row.
    await audit.record(
        session,
        ctx.principal,
        "app.message.claim",
        org_id=ctx.installation.org_id,
        target_type="app_device",
        target_id=device.id,
        messages=won,
    )
    rows = await session.execute(
        select(AppPhoneMessage)
        .where(AppPhoneMessage.id.in_(won))
        .order_by(AppPhoneMessage.created_at, AppPhoneMessage.id)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars())


def _said(made: bool, detail: str | None) -> str:
    """What the action is told: the platform's words, and the system's error name when it is one."""
    if made:
        return "the phone sent it"
    code = f" ({detail})" if detail and _CODE.fullmatch(detail) else ""
    return f"the phone could not send it{code}"


async def _tell(org_id: str, action_id: str, position: int, ok: bool, detail: str, *, doubt: bool) -> None:
    """The evidence, to the action that waits for it. A failure is not raised: the pass tells it again."""
    try:
        with organisation_scope(org_id):
            await actions.signal_evidence(action_id, position, ok, detail, doubt=doubt)
    except Exception as failure:
        log.warning("apps.outbox.not_told", action=action_id, error=type(failure).__name__)


def _not_yet() -> ApiError:
    return ApiError(
        503,
        "Service Unavailable",
        "the action has not closed yet: keep this report and give it again",
        retry_after=RETRY_AFTER_S,
    )


async def report(
    session: AsyncSession, ctx: AppContext, sid: str, message_id: str, *, outcome: str, detail: str | None
) -> None:
    """What became of a message, said by the device that claimed it. The first report stands.

    A report that comes after the doubt settles it, by `phone:<device>`; while the action has not closed,
    503, and nothing is written: the phone gives it again."""
    device = await _device(session, ctx, sid)
    row = (
        await session.execute(
            select(AppPhoneMessage)
            .where(
                AppPhoneMessage.id == message_id,
                AppPhoneMessage.installation_id == ctx.installation.id,
                AppPhoneMessage.device_id == device.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Message", message_id)
    if row.reported_at is not None:
        return
    made = outcome == "sent"
    action = await session.get(Action, row.action_id, populate_existing=True)
    assert action is not None, "a message goes with its action (foreign key)"
    late = row.status == "in_doubt" or action.status == ActionStatus.IN_DOUBT.value
    if late:
        try:
            settled = await actions.settle_by_evidence(
                session,
                row.action_id,
                row.position,
                made=made,
                by=f"phone:{device.id}",
                detail=_said(made, detail),
            )
        except actions.NotClosedYet as waiting:
            raise _not_yet() from waiting
        if settled == "not_in_doubt" and action.status in _RUNNING:
            raise _not_yet()
    row.status, row.reported_at = outcome, utcnow()
    row.detail = None if made else detail
    await audit.record(
        session,
        ctx.principal,
        "app.message.report",
        org_id=row.org_id,
        target_type="app_phone_message",
        target_id=row.id,
        outcome=outcome,
    )
    await session.flush()
    if not late:
        org_id, action_id, position, said = row.org_id, row.action_id, row.position, _said(made, detail)

        async def tell() -> None:
            await _tell(org_id, action_id, position, made, said, doubt=False)

        after_commit(session, tell)


async def of_items(session: AsyncSession, ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """By work item, what became of the newest message one of its actions queued (`AppDelivery`)."""
    rows = await session.execute(
        select(Action.work_item_id, AppPhoneMessage.status, AppPhoneMessage.detail)
        .join(Action, Action.id == AppPhoneMessage.action_id)
        .where(Action.work_item_id.in_(ids))
        .order_by(AppPhoneMessage.created_at, AppPhoneMessage.id)
    )
    return {
        str(item_id): {"state": "sending" if status == "claimed" else status, "detail": detail}
        for item_id, status, detail in rows.all()
    }


async def _tell_actions() -> None:
    """Every action that has not heard what became of its message is told: one that still waits for its
    evidence, by the signal; one that closed in doubt before it heard, by settling the doubt."""
    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AppPhoneMessage, Action, ActionEffect)
            .join(Action, Action.id == AppPhoneMessage.action_id)
            .outerjoin(
                ActionEffect,
                and_(
                    ActionEffect.action_id == AppPhoneMessage.action_id,
                    ActionEffect.position == AppPhoneMessage.position,
                ),
            )
            .where(
                AppPhoneMessage.status.in_(_ENDED),
                or_(
                    Action.status == ActionStatus.AWAITING_EVIDENCE.value,
                    and_(
                        Action.status == ActionStatus.IN_DOUBT.value,
                        ActionEffect.status == ActionStatus.IN_DOUBT.value,
                        AppPhoneMessage.status != "in_doubt",
                    ),
                ),
            )
        )
        waiting = []
        closed = []
        for message, action, effect in rows.all():
            found = (message.org_id, message.action_id, message.position, message.status, message.detail)
            if action.status == ActionStatus.AWAITING_EVIDENCE.value:
                if ((action.result or {}).get("waiting") or {}).get("position") == message.position:
                    waiting.append(found)
            elif effect is not None and effect.settlement is None:
                closed.append(found)
    for org_id, action_id, position, status, detail in waiting:
        if status == "in_doubt":
            said = "the phone took it and did not say whether it left"
        elif status == "expired":
            said = "no phone took it in time: it did not leave"
        else:
            said = _said(status == "sent", detail)
        await _tell(org_id, action_id, position, status == "sent", said, doubt=status == "in_doubt")
    for org_id, action_id, position, status, detail in closed:
        try:
            async with session_scope(orgs="*") as session:
                with organisation_scope(org_id):
                    await actions.settle_by_evidence(
                        session,
                        action_id,
                        position,
                        made=status == "sent",
                        by="phone:outbox",
                        detail="it never left" if status == "expired" else _said(status == "sent", detail),
                    )
        except (actions.NotClosedYet, ApiError) as failure:
            log.warning("apps.outbox.not_settled", action=action_id, error=type(failure).__name__)


async def expire(settings: Settings, *, now: datetime) -> int:
    """A claimed message whose lease ended is in doubt; one never claimed, an hour before its deadline,
    expired: it never left, and its action is told before the deadline, which would call it a doubt.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it ended.
    """
    async with session_scope(orgs="*") as session:
        doubted = await session.execute(
            update(AppPhoneMessage)
            .where(AppPhoneMessage.status == "claimed", AppPhoneMessage.lease_until <= now)
            .values(status="in_doubt")
            .returning(AppPhoneMessage.id)
            .execution_options(synchronize_session=False)
        )
        expired = await session.execute(
            update(AppPhoneMessage)
            .where(AppPhoneMessage.status == "queued", AppPhoneMessage.expires_at <= now + LAST_HOUR)
            .values(status="expired")
            .returning(AppPhoneMessage.id)
            .execution_options(synchronize_session=False)
        )
        ended = len(doubted.all()) + len(expired.all())
    await _tell_actions()
    return ended
