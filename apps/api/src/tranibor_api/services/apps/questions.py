# SPDX-License-Identifier: Apache-2.0
"""What an extension asks the people of a customer, in their app (S112-67, ADR 0396 §4,
`extensions.declare_app_questions`).

The core carries the question and the answer and knows nothing of what is asked. It holds three things:

- a question is answered only when the extension lists it, now, for this installation and this grant: an id
  taken from another customer, or one that expired, is not found;
- an extension that fails while listing loses its questions, not the account screen (the log says so);
- an answer that is refused, or an extension that fails while judging one, leaves nothing written."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware

from ... import audit
from ...app_sessions import AppContext
from ...db.models import AppGrant
from ...errors import conflict, not_found
from ...extensions import AppAnswerRefused, AppQuestion, AppQuestions, app_questions
from ...logging import get_logger

log = get_logger("tranibor.apps.questions")

#: What the contract takes: questions in one answer, and characters of each text.
MOST: Final = 20
_TEXTS: Final = {"title": 120, "text": 1000, "yes": 60, "no": 60}
_ID = re.compile(r"[A-Za-z0-9._@+-]{1,100}")
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _plain(name: str, asked: Any) -> dict[str, Any] | None:
    """One question as the contract takes it, its id prefixed; None for one that breaks a rule."""
    if not isinstance(asked, AppQuestion) or not isinstance(asked.id, str) or not _ID.fullmatch(asked.id):
        return None
    said: dict[str, Any] = {"id": f"{name}:{asked.id}"}
    for field, longest in _TEXTS.items():
        value = getattr(asked, field)
        value = _CONTROLS.sub("", value).strip() if isinstance(value, str) else ""
        if not 0 < len(value) <= longest:
            return None
        said[field] = value
    if not isinstance(asked.asked_at, datetime) or not isinstance(asked.expires_at, datetime | None):
        return None
    said["asked_at"], said["expires_at"] = aware(asked.asked_at), aware(asked.expires_at)
    return said


async def _grant(session: AsyncSession, ctx: AppContext) -> AppGrant:
    return (
        await session.execute(
            select(AppGrant).where(
                AppGrant.installation_id == ctx.installation.id,
                AppGrant.user_id == ctx.principal.user_id,
                AppGrant.ended_at.is_(None),
            )
        )
    ).scalar_one()


async def _of(
    session: AsyncSession, ctx: AppContext, name: str, provider: AppQuestions, grant: AppGrant
) -> list[dict[str, Any]]:
    """What one extension asks now, expired ones left out."""
    found = await provider.list(session, ctx.installation, grant)
    now, kept = utcnow(), []
    for asked in found:
        said = _plain(name, asked)
        if said is None:
            log.error("app.question.invalid", extension=name, installation=ctx.app)
        elif said["expires_at"] is None or said["expires_at"] > now:
            kept.append(said)
    return kept


async def listed(session: AsyncSession, ctx: AppContext) -> list[dict[str, Any]]:
    """Every extension's questions for this person of this customer, the oldest first."""
    providers = app_questions()
    if not providers:
        return []
    grant = await _grant(session, ctx)
    questions: list[dict[str, Any]] = []
    for name, provider in sorted(providers.items()):
        try:
            # A savepoint each: one that fails leaves the transaction usable and nothing of its writes.
            async with session.begin_nested():
                await session.refresh(ctx.installation)
                await session.refresh(grant)
                questions += await _of(session, ctx, name, provider, grant)
        except Exception:
            log.exception("app.questions.failed", extension=name)
    await session.refresh(ctx.installation)
    return sorted(questions, key=lambda q: (q["asked_at"], q["id"]))[:MOST]


async def answer(session: AsyncSession, ctx: AppContext, id: str, choice: str) -> None:
    """The person's `yes` or `no`, judged by the extension that asked, and audited. 404 for a question that
    is not asked of them now; 409 `question_refused` with the extension's sentence."""
    name = id.partition(":")[0]
    provider = app_questions().get(name)
    if provider is None:
        raise not_found("Question", id)
    grant = await _grant(session, ctx)
    if id not in {asked["id"] for asked in await _of(session, ctx, name, provider, grant)}:
        raise not_found("Question", id)
    try:
        await provider.answer(session, ctx.installation, grant, id.partition(":")[2], choice)
    except AppAnswerRefused as refused:
        raise conflict(str(refused), extra={"code": "question_refused"}) from refused
    await audit.record(
        session,
        ctx.principal,
        "app.question.answered",
        org_id=ctx.installation.org_id,
        target_type="app_installation",
        target_id=ctx.installation.id,
        question=id,
        choice=choice,
        role=ctx.role,
    )
