# SPDX-License-Identifier: Apache-2.0
"""The two gestures of a person of an app that change something (S112-26, ADR 0391, ADR 0392).

A decision is taken by `human_decisions.decide`, on the card rebuilt as `cards` draws it now, with the
principal of the app unchanged: its credential is what lets the one action that follows leave (S112-66). This
module approves no action. A start opens a work item with the files sent for it, in one transaction.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.plugins import app_cards

from ...app_sessions import AppContext
from ...config import Settings
from ...db.models import HumanRequest
from ...errors import ApiError, conflict, not_found, unprocessable
from ...object_store import object_store
from ...schemas import DecisionRequest, WorkItemCreate
from ...schemas.app_gestures import AppDecision, AppStart
from ...schemas.app_screens import AppCard
from .. import human_decisions, tickets
from ..definitions import work_item_workflow, workflow_model
from ..handed_files import HandedFile, hand_files, refuse_start_below_min
from . import cards, outbox, personal, queries, uploads

#: The `code` of the 409 of a card that no longer shows what the person read.
CHANGED_SINCE = "changed_since"
#: The `code` of the 401 of a step the organisation wants a recent sign-in for.
CODE_REQUIRED = "code_required"


def _card(card: Mapping[str, Any]) -> dict[str, Any]:
    return AppCard.model_validate(card).model_dump(mode="json")


def _already_decided() -> ApiError:
    return conflict("this request has already been decided", extra={"code": human_decisions.ALREADY_DECIDED})


def _changed(card: Mapping[str, Any]) -> ApiError:
    return conflict(
        "this changed since you read it: nothing was decided",
        extra={"code": CHANGED_SINCE, "card": _card(card)},
    )


def _outside(values: Mapping[str, Any], form: Mapping[str, Any] | None) -> None:
    """422 for a value the form on the screen does not ask."""
    if outside := sorted(set(values) - set((form or {}).get("properties") or {})):
        raise unprocessable(
            f"not in the form: {', '.join(outside)}",
            [{"loc": ["values", name], "msg": "not in the form"} for name in outside],
        )


def _defaults(form: Mapping[str, Any]) -> dict[str, Any]:
    return {
        name: declared["default"]
        for name, declared in (form.get("properties") or {}).items()
        if isinstance(declared, Mapping) and "default" in declared
    }


def _to_send(
    form: Mapping[str, Any],
    fields: Mapping[str, Any],
    defaults: Mapping[str, Any],
    card: Mapping[str, Any],
    typed: Mapping[str, Any],
) -> dict[str, Any]:
    """The values of a task done in an app. The whole form of the task is validated at the completion, so it
    is filled from the form, the work item and the request, then by what the card showed, then by what the
    person changed."""
    names = set(form.get("properties") or {})
    held = {
        name: value.isoformat() if isinstance(value, datetime) else value
        for source in (fields, defaults)
        for name, value in source.items()
        if name in names and app_cards.is_set(value)
    }
    return {**_defaults(form), **held, **card, **typed}


async def decide(
    session: AsyncSession, ctx: AppContext, item_id: str, body: AppDecision, *, settings: Settings
) -> dict[str, Any]:
    """Takes one choice of a card, and answers the card as it then is."""
    found = await cards.reading(ctx, session)
    block = cards.block_of(found, body.screen, body.block)
    # Locked before anything is read: of two taps, the second waits and reads what the first one did.
    named = await session.execute(
        select(HumanRequest)
        .where(
            HumanRequest.id == body.request_id,
            HumanRequest.work_item_id == item_id,
            HumanRequest.project_id == ctx.project_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    asked_before = named.scalar_one_or_none()
    # Said before the card is compared: a request decided may have taken the work item off the block.
    if asked_before is not None and asked_before.decided_at is not None and block.get("choices"):
        source = {"workflow": block["source"]["workflow"]}
        if await queries.shown_item(session, found.scope, source, item_id) is not None:
            raise _already_decided()
    drawn = await cards.read_card(found, body.screen, body.block, item_id)
    if drawn.card["seen"] != body.seen:
        raise _changed(drawn.card)
    choice = next((one for one in drawn.card["choices"] if one["id"] == body.choice), None)
    request = drawn.request
    if choice is None or request is None:
        raise unprocessable(f"this card does not offer `{body.choice}`")
    if request.id != body.request_id:
        raise _changed(drawn.card)
    _outside(body.values, choice.get("form"))
    transition = next(one["transition"] for one in block["choices"] if one["id"] == body.choice)
    payload = request.payload or {}
    offered = app_cards.offered(request.transition_id, payload)[transition]
    kind = "complete" if (offered.get("kind") or request.kind) == "task" else "approve"
    values: dict[str, Any] = {}
    if kind == "complete":
        values = _to_send(
            offered.get("form") or {},
            drawn.item.fields or {},
            payload.get("defaults") or {},
            choice.get("values") or {},
            body.values,
        )
    elif body.values:
        raise unprocessable("this choice takes no value")
    # A choice that sends a text message needs a phone that sends (ADR 0394): said before it is taken.
    model = workflow_model(await work_item_workflow(session, drawn.item))
    shown_fields = dict(drawn.item.fields or {})
    if outbox.sends_after(model, transition) and not await outbox.can_send(session, ctx):
        raise conflict("turn on sending on your phone", extra={"code": outbox.PHONE_NEEDED})
    try:
        await human_decisions.decide(
            session,
            ctx.principal,
            drawn.item,
            ctx.project,
            ctx.org_slug,
            DecisionRequest(
                request_id=request.id,
                transition_id=transition,
                kind=kind,
                values=values,
                reason=body.reason,
                attested=body.attested,
            ),
            settings=settings,
            channel="app",
            answers_for=ctx.answers_for,
            audit_extra={"drawn_by": body.drawn_by},
        )
    except ApiError as refused:
        if refused.status_code == 401:
            # The shell asks for a sign-in code: a new session, with a new time of authentication.
            raise ApiError(401, refused.title, refused.detail, extra={"code": CODE_REQUIRED}) from refused
        raise
    await session.flush()
    if ctx.project.app_person_id is not None and ctx.project.app_person_id == ctx.principal.user_id:
        await _keep_what_was_shown(session, ctx, body, request.id, choice, shown_fields, values)
    try:
        after = (await cards.read_card(found, body.screen, body.block, item_id)).card
    except ApiError as gone:
        if gone.status_code != 404:
            raise
        # What was decided took the work item off the block.
        after = {**drawn.card, "status": "working", "request_id": None, "choices": []}
    return {"card": _card(after)}


async def _keep_what_was_shown(
    session: AsyncSession,
    ctx: AppContext,
    body: AppDecision,
    request_id: str,
    choice: Mapping[str, Any],
    fields: Mapping[str, Any],
    values: Mapping[str, Any],
) -> None:
    """On the decision of a personal app's person: that they pressed in their app, and what they were shown
    (ADR 0401). Written in the transaction of the decision, which the interpreter's activity waits for."""
    row = (
        await session.execute(
            select(HumanRequest)
            .where(HumanRequest.id == request_id, HumanRequest.project_id == ctx.project_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    mark = personal.press_mark(
        person_id=ctx.principal.user_id,
        digest=ctx.installation.plugin_digest,
        screen=body.screen,
        block=body.block,
        choice=choice,
        fields=fields,
        stored=values,
        typed=body.values,
    )
    row.decision = {**(row.decision or {}), personal.PRESS: mark}
    await session.flush()


async def _screen_that_shows(found: cards.Reading, workflow: str, item_id: str) -> str | None:
    for screen in app_cards.screens_of(found.app, found.ctx.role):
        for block in screen["blocks"]:
            if block["type"] not in cards.CARDS or block["source"]["workflow"] != workflow:
                continue
            if await queries.shown_item(found.session, found.scope, block["source"], item_id):
                return str(screen["id"])
    return None


async def start(session: AsyncSession, ctx: AppContext, body: AppStart) -> dict[str, Any]:
    """Opens the work a `start` block declares, with the files sent for it."""
    found = await cards.reading(ctx, session)
    block = cards.block_of(found, body.screen, body.block)
    if block["type"] != "start":
        raise not_found("Block", body.block)
    shown = (await cards.read_block(found, body.screen, block)).get("start")
    if shown is None:
        raise conflict("this cannot be started here")
    declared = block["start"]
    workflow = str(declared["workflow"])
    form = shown["form"]
    _outside(body.values, form)
    values = {**_defaults(form), **body.values}
    if len(body.uploads) > shown["photos"]:
        raise unprocessable(
            f"{shown['photos']} photos at most may be added here",
            [{"loc": ["body", "uploads"], "msg": "too many"}],
        )
    # An app files nothing outside the platform: `installApp` refuses such a project, and so does a start.
    _connector, adapter = await tickets.project_tracker(session, ctx.project)
    if adapter is not None:
        raise conflict("this project files its work in an external tracker: an app starts nothing there")
    taken = await uploads.take(session, ctx, body.uploads)
    title = ""
    if "title" in declared:
        title = app_cards.phrase(found.words(declared["title"]), {"fields": values}, {})
    item = await tickets.create_work_item(
        session,
        ctx.principal,
        ctx.project,
        WorkItemCreate(
            title=(title or shown["label"])[:500],
            fields=values,
            workflow=workflow,
            start=not taken,
        ),
        canal="app",
    )
    if ctx.project.app_person_id == ctx.principal.user_id:
        item.app_person_id = ctx.principal.user_id  # their own gesture (ADR 0401)
    if taken:
        model = workflow_model(await work_item_workflow(session, item))
        # Numbered: a phone names every photo alike, and two of one name would be two versions of one file.
        files = [
            HandedFile(f"photo-{number}.{uploads.extension_of(one.row)}", one.data)
            for number, one in enumerate(taken, start=1)
        ]
        await hand_files(session, object_store(), ctx.principal, ctx.project, item, model, files)
        item.start_held = False
        await refuse_start_below_min(session, model, item)
        await tickets.start_work_item(ctx.project, item, session)
        for one in taken:
            one.row.used_by = item.id
    await session.flush()
    return {
        "item": item.id,
        "done": shown.get("done"),
        "screen": await _screen_that_shows(found, workflow, item.id),
    }
