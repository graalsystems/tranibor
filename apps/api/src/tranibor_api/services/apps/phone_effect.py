# SPDX-License-Identifier: Apache-2.0
"""The effect `phone.message` (S112-52, ADR 0394): `to` and `text`, sent by the phone of the person who
decided.

Its policy is `after_person` (ADR 0391 point 7): the decision of a person on the step right before lets it
leave, once; a retry, a timeout, an agent or a workflow somebody edited waits for an approval. It adds no
rule of its own. It writes one row, once under the effect's key, and asks the action to wait for the
evidence: the phone's report. Silence is a doubt.

No refusal says the number or the text: they are read in errors and logs.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ActionStatus
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.plugins import app_cards
from tranibor_core.plugins.apps import PHONE_EFFECT

from ...db.models import Action, AppInstallation, AppPhoneMessage, User
from ...effects import EffectContext, EffectRefused, declare_effect
from .. import plugin_files

E164: Final = re.compile(r"\+[1-9][0-9]{5,14}")
MAX_TEXT: Final = 1000
#: The hours the action waits for the phone: `within_hours` may ask for fewer. Under two, the message would
#: expire before a phone could take it (`outbox.LAST_HOUR`).
LONGEST_HOURS: Final = 24
SHORTEST_HOURS: Final = 2

_RELEASED: Final = frozenset(
    {ActionStatus.APPROVED.value, ActionStatus.RUNNING.value, ActionStatus.AWAITING_EVIDENCE.value}
)


def _refused(why: str) -> EffectRefused:
    return EffectRefused(f"{PHONE_EFFECT}: {why}: nothing is sent")


async def _decided_by(session: AsyncSession, action: Action) -> str:
    """Whose phone sends it: the person whose decision released the action, or the last who approved it."""
    for decision in reversed(action.decisions or []):
        by = str(decision.get("by") or "")
        if decision.get("decision") != "approve" or not by or by == "policy":
            continue
        person = (
            (await session.execute(select(User.id).where(func.lower(User.email) == by.lower())))
            .scalars()
            .first()
        )
        if person is not None:
            return str(person)
        break
    raise _refused("no person decided it")


def _hours(said: Any) -> int:
    if said is None:
        return LONGEST_HOURS
    text = str(said).strip()
    if not (text.isdigit() and SHORTEST_HOURS <= int(text) <= LONGEST_HOURS):
        raise _refused(f"`within_hours` is a number from {SHORTEST_HOURS} to {LONGEST_HOURS}")
    return int(text)


async def _within_the_month(session: AsyncSession, installation: AppInstallation, now: datetime) -> None:
    """The customer's limit of the month, in their time zone. What failed or expired did not leave."""
    limit = installation.phone_messages_monthly
    if limit is None:
        return
    here = now.astimezone(app_cards.zone_of(installation.time_zone))
    start = here.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    queued = await session.execute(
        select(func.count())
        .select_from(AppPhoneMessage)
        .where(
            AppPhoneMessage.installation_id == installation.id,
            AppPhoneMessage.created_at >= start.astimezone(now.tzinfo),
            AppPhoneMessage.status.not_in(("failed", "expired")),
        )
    )
    if queued.scalar_one() >= limit:
        raise _refused("the month's limit of messages is reached")


def _waits(row: AppPhoneMessage) -> dict[str, Any]:
    until = aware(row.expires_at) or row.expires_at
    return {"message_id": row.id, "await_evidence": {"until": until.isoformat(), "silence": "doubt"}}


async def send_by_phone(ctx: EffectContext, params: dict[str, Any]) -> dict[str, Any]:
    """Queue one message for the phone of who decided. Played again, the row of the first time answers."""
    action, key = ctx.action, ctx.key
    if key is None or key.endswith(":compensation"):
        raise _refused("a message is sent by an action's effect only, never to undo one")
    if action.status not in _RELEASED:
        raise _refused(f"the action is {action.status}, not approved")
    session = ctx.session
    # Held until the commit: two attempts of one effect, or two messages at the month's limit, take turns.
    installation = (
        await session.execute(
            select(AppInstallation).where(AppInstallation.project_id == ctx.project.id).with_for_update()
        )
    ).scalar_one_or_none()
    if installation is None:
        raise _refused("this project has no app")
    queued = (
        await session.execute(select(AppPhoneMessage).where(AppPhoneMessage.effect_key == key))
    ).scalar_one_or_none()
    if queued is not None:
        return _waits(queued)
    if installation.suspended_at is not None:
        raise _refused("the app is suspended")
    files = await plugin_files.app_at(
        session, installation.org_id, installation.plugin_digest, installation.app_name
    )
    if files is None or not (files.document.get("phone") or {}).get("sends"):
        raise _refused("the app does not declare `sends`")
    to, text = params.get("to"), params.get("text")
    if not isinstance(to, str) or E164.fullmatch(to) is None:
        raise _refused("`to` is not a number in the international form (E.164)")
    if not isinstance(text, str) or not text.strip() or "\x00" in text:
        raise _refused("there is no text")
    if len(text) > MAX_TEXT:
        raise _refused(f"the text is over {MAX_TEXT} characters")
    hours = _hours(params.get("within_hours"))
    decided_by = await _decided_by(session, action)
    now = utcnow()
    await _within_the_month(session, installation, now)
    row = AppPhoneMessage(
        org_id=installation.org_id,
        project_id=installation.project_id,
        installation_id=installation.id,
        action_id=action.id,
        position=int(key.rsplit(":", 1)[1]),
        effect_key=key,
        decided_by=decided_by,
        to=to,
        text=text,
        status="queued",
        expires_at=now + timedelta(hours=hours),
    )
    session.add(row)
    await session.flush()
    return _waits(row)


def declare() -> None:
    """In every process that proposes or plays actions: the API and the workers."""
    declare_effect(PHONE_EFFECT, send_by_phone, policy="after_person")
