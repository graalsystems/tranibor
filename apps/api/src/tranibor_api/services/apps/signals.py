# SPDX-License-Identifier: Apache-2.0
"""What tells the people of an app that something changed, and what waits for them (S112-27, ADR 0391).

Two things, and neither carries any content of a work item or of a discussion:

- `changes`, the signals of an open screen: it hears the events of the installation's project and says which
  screens to read again. What they show is read by the routes of the screens, under their rules.
- `waiting`, for the messages sent to a person who is away: how much waits for them in one installation, by
  the very rule that draws the choices of a `decisions` block.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType, TraniborEvent
from tranibor_core import utcnow
from tranibor_core.plugins import app_cards

from ...app_sessions import AppContext, answers_for_of, in_project
from ...db.models import (
    AgentSessionRecord,
    AppGrant,
    AppInstallation,
    Organization,
    Project,
    User,
    UserSession,
)
from ...decision_session import APP_CREDENTIAL
from ...errors import ApiError
from ...events import get_bus
from ...logging import get_logger
from ...rbac import Principal
from .. import confidential
from . import cards

log = get_logger("tranibor.apps.signals")

#: At most one signal this far apart, in seconds: what happens meanwhile is said by the next one.
SIGNAL_EVERY_S: float = 1.0
#: How often a stream asks whether the grant and the session still hold.
CHECK_EVERY_S: float = 60.0
#: The comment line that keeps a proxy from closing an idle stream.
PING_EVERY_S: Final = 20

#: The events of a project that can change a card: a work item moved, was asked about or decided, or an
#: action waits for an approval or ended. A discussion answered is `conversation.answered`, apart.
_MOVES: Final = frozenset(
    str(kind)
    for kind in (
        EventType.WORKITEM_CREATED,
        EventType.WORKITEM_STATE_CHANGED,
        EventType.WORKITEM_CLOSED,
        EventType.WORKITEM_HUMAN_REQUESTED,
        EventType.WORKITEM_HUMAN_DECIDED,
        EventType.WORKITEM_WORKFLOW_FAILED,
        EventType.WORKITEM_MIGRATED,
        EventType.WORKITEM_MESSAGE_RECEIVED,
        EventType.ACTION_PROPOSED,
        EventType.ACTION_DECIDED,
        EventType.ACTION_SUCCEEDED,
        EventType.ACTION_FAILED,
        EventType.ACTION_SETTLED,
    )
)


@dataclass(frozen=True, slots=True)
class _Held:
    """What a stream was opened with, in plain values: the request's rows are gone once it streams."""

    installation_id: str
    digest: str


async def _still_holds(ctx: AppContext, opened: _Held) -> bool:
    """Whether the grant, the installation and the session are still those the stream was opened with. The
    session is read, never used: a stream keeps no session alive."""
    async with in_project(ctx) as session:
        installation = await session.get(AppInstallation, opened.installation_id)
        if (
            installation is None
            or installation.suspended_at is not None
            or installation.plugin_digest != opened.digest  # another version may show other screens
        ):
            return False
        role = (
            await session.execute(
                select(AppGrant.role).where(
                    AppGrant.installation_id == opened.installation_id,
                    AppGrant.user_id == ctx.principal.user_id,
                    AppGrant.ended_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if role != ctx.role:
            return False
        now = utcnow()
        if ctx.principal.session_id is None:  # an older console cookie, ended by the person's cut-off
            user = await session.get(User, ctx.principal.user_id)
            cutoff = user.sessions_not_before if user is not None else None
            return user is not None and (
                cutoff is None or (ctx.principal.authenticated_at or 0) >= app_cards.aware(cutoff).timestamp()
            )
        row = await session.get(UserSession, ctx.principal.session_id)
        if row is None or row.revoked_at is not None or app_cards.aware(row.expires_at) <= now:
            return False
        if ctx.principal.credential != APP_CREDENTIAL:
            return True
        return row.idle_expires_at is not None and app_cards.aware(row.idle_expires_at) > now


async def _is_theirs(ctx: AppContext, opened: _Held, conversation_id: str) -> bool:
    async with in_project(ctx) as session:
        found = await session.execute(
            select(AgentSessionRecord.id).where(
                AgentSessionRecord.id == conversation_id,
                AgentSessionRecord.user_id == ctx.principal.user_id,
                AgentSessionRecord.app_installation_id == opened.installation_id,
            )
        )
        return found.scalar_one_or_none() is not None


def _signal(screens: Sequence[str], conversation: str | None = None) -> dict[str, str]:
    said: dict[str, Any] = {"screens": list(screens)}
    if conversation is not None:
        said["conversation"] = conversation
    return {"event": "changed", "data": json.dumps(said)}


async def changes(ctx: AppContext, screens: Sequence[str]) -> AsyncIterator[dict[str, str]]:
    """The `changed` messages of one person of one installation, until the grant or the session ends.

    It holds no database session: what it asks, it asks in a session of its own, walled by `in_project`.
    `screens` are the ids the person's role opens: a signal says nothing else of what happened, and a
    discussion's id is said to its own person only."""
    opened = _Held(ctx.installation.id, ctx.installation.plugin_digest)
    loop = asyncio.get_running_loop()
    moved, answered = False, list[str]()
    may_send, check_at = loop.time(), loop.time() + CHECK_EVERY_S

    async def heard(event: TraniborEvent) -> None:
        nonlocal moved
        if str(event.type) in _MOVES:
            moved = True
        elif str(event.type) == str(EventType.CONVERSATION_ANSWERED):
            found = event.data.get("conversation_id")
            if isinstance(found, str) and found not in answered and await _is_theirs(ctx, opened, found):
                answered.append(found)

    # By the project's id: two organisations may each have a project of one slug.
    with get_bus().listen(f"project-id:{ctx.project_id}", size=200) as queue:
        while True:
            now = loop.time()
            if now >= check_at:
                if not await _still_holds(ctx, opened):
                    return
                check_at = now + CHECK_EVERY_S
            if (moved or answered) and now >= may_send:
                if answered:
                    conversation = answered.pop(0)
                    yield _signal(screens if moved else [], conversation)
                else:
                    yield _signal(screens)
                moved = False
                may_send = loop.time() + SIGNAL_EVERY_S
                continue
            until = min(check_at, may_send) if moved or answered else check_at
            with suppress(TimeoutError):
                await heard(await asyncio.wait_for(queue.get(), max(until - now, 0)))
            while not queue.empty():
                await heard(queue.get_nowait())


@dataclass(frozen=True, slots=True)
class Waiting:
    """What waits for one person in one installation: how many work items, 99 at most, and the request
    asked last among them."""

    count: int = 0
    newest: str | None = None
    newest_at: datetime | None = None


async def waiting(session: AsyncSession, installation: AppInstallation, person: User) -> Waiting:
    """What waits for `person` in `installation`, outside any request: the rules of the screens, under the
    person's grant and their role, and nothing of their console roles. Nothing without a live grant, on a
    suspended installation or for an app nobody can read."""
    if installation.suspended_at is not None:
        return Waiting()
    role = (
        await session.execute(
            select(AppGrant.role)
            .where(
                AppGrant.installation_id == installation.id,
                AppGrant.user_id == person.id,
                AppGrant.ended_at.is_(None),
            )
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    if role is None:
        return Waiting()
    project = await session.get(Project, installation.project_id)
    organisation = await session.get(Organization, installation.org_id)
    if project is None or organisation is None:
        return Waiting()
    ctx = AppContext(
        principal=Principal(
            user_id=person.id,
            email=person.email,
            display_name=person.display_name,
            kind="user",
            credential=APP_CREDENTIAL,
        ),
        installation=installation,
        project=project,
        org_slug=organisation.slug,
        project_id=project.id,
        app=installation.slug,
        role=role,
        answers_for=await answers_for_of(session, installation, role),
        client="browser",
    )
    try:
        found = await cards.reading(ctx, session)
    except ApiError:
        return Waiting()
    asked: dict[str, Any] = {}
    for screen in app_cards.screens_of(found.app, role):
        for block in screen["blocks"]:
            # Newest first: the request asked last is among the work items looked at.
            asked.update(await cards.asked_of(found, block, sort=app_cards.NEWEST_FIRST))
    if not asked:
        return Waiting()
    newest = max(asked.values(), key=lambda r: (app_cards.aware(r.requested_at), r.id))
    return Waiting(app_cards.waiting_most(asked), newest.id, app_cards.aware(newest.requested_at))
