# SPDX-License-Identifier: Apache-2.0
"""What a person of an app reads: `getMyApp`, `readAppScreen`, `readAppBlock`, `readAppItem`,
`readAppItemFile` (S112-25).

A request names a screen, a block, a work item or a file, and nothing else: what is read is what the version
of the app the installation pins declares (ADR 0391)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from sqlalchemy import select
from tranibor_adapters.storage.base import ObjectStoreError
from tranibor_core.app_settings import app_pages_of
from tranibor_core.plugins import app_cards

from ...app_sessions import AppCtx
from ...config import get_settings
from ...db.models import Organization
from ...deps import Db
from ...errors import not_found
from ...logging import get_logger
from ...object_store import object_store
from ...schemas.app_screens import AppBlock, AppCard, AppScreen, MyApp
from ...services.apps import cards, speech
from ...services.artifacts import ArtifactCorruptedError, content_headers, read_content

router = APIRouter(tags=["apps"])
log = get_logger("tranibor.apps.screens")

#: What is shown in the page; every other file is downloaded.
_INLINE = frozenset({"image/png", "image/jpeg", "application/pdf"})
_Id = Annotated[str, Query(max_length=63)]


@router.get("/me/apps/{org}/{app}", operation_id="getMyApp", response_model=MyApp)
async def get_my_app(ctx: AppCtx, session: Db) -> dict[str, Any]:
    found = await cards.reading(ctx, session)
    installation, document = ctx.installation, found.app
    organisation = (
        await session.execute(select(Organization).where(Organization.id == installation.org_id))
    ).scalar_one()
    dictation = await speech.transcription_on(session, organisation, ctx.project)
    settings = get_settings()
    features = [
        name
        for name, offered in (
            ("transcription", dictation),
            ("phone", "phone" in document),
            (
                "pages",
                settings.content_origin_declared is not None and app_pages_of(organisation.settings) == "on",
            ),
            ("push", bool(settings.web_push_vapid_private_key)),
        )
        if offered
    ]
    screens = app_cards.screens_of(document, ctx.role)
    waiting = await cards.waiting_of(found, screens)
    said: dict[str, Any] = {
        "org": ctx.org_slug,
        "slug": ctx.app,
        "name": found.words(document["metadata"]["display"]),
        "customer": installation.customer,
        "partner": organisation.name,
        "look": installation.look,
        "language": installation.language,
        "currency": document["metadata"].get("currency", "EUR"),
        "time_zone": installation.time_zone,
        "version": installation.plugin_version,
        "role": ctx.role,
        "features": features,
    }
    # What the shell must read again changes the digest; the counts of what waits do not.
    said["digest"] = app_cards.seen(
        {**said, "pinned": installation.plugin_digest, "settings": installation.settings},
        state="",
        request_id=None,
        revisions={},
        last_message=None,
    )
    said["screens"] = [
        {
            "id": screen["id"],
            "title": found.words(screen["title"]),
            "icon": screen.get("icon"),
            "tab": screen.get("tab", True),
            "page": "page" in screen,
            "waiting": waiting[screen["id"]],
        }
        for screen in screens
    ]
    return said


@router.get("/me/apps/{org}/{app}/screens/{screen}", operation_id="readAppScreen", response_model=AppScreen)
async def read_app_screen(screen: str, ctx: AppCtx, session: Db) -> dict[str, Any]:
    return await cards.read_screen(await cards.reading(ctx, session), screen)


@router.get(
    "/me/apps/{org}/{app}/screens/{screen}/blocks/{block}",
    operation_id="readAppBlock",
    response_model=AppBlock,
)
async def read_app_block(
    screen: str,
    block: str,
    ctx: AppCtx,
    session: Db,
    cursor: Annotated[str | None, Query(max_length=2000)] = None,
) -> dict[str, Any]:
    found = await cards.reading(ctx, session)
    return await cards.read_block(found, screen, cards.block_of(found, screen, block), cursor=cursor)


@router.get("/me/apps/{org}/{app}/items/{item}", operation_id="readAppItem", response_model=AppCard)
async def read_app_item(item: str, screen: _Id, block: _Id, ctx: AppCtx, session: Db) -> dict[str, Any]:
    found = await cards.reading(ctx, session)
    return (await cards.read_card(found, screen, block, item)).card


@router.get(
    "/me/apps/{org}/{app}/items/{item}/files/{file}",
    operation_id="readAppItemFile",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def read_app_item_file(
    item: str, file: str, screen: _Id, block: _Id, ctx: AppCtx, session: Db
) -> Response:
    found = await cards.reading(ctx, session)
    drawn = await cards.read_card(found, screen, block, item)
    row = await cards.stored_file(found, drawn, file)
    try:
        data = await read_content(object_store(), row)
    except (ArtifactCorruptedError, ObjectStoreError) as error:
        # Never served, and said to the person as any file that is not there.
        log.error("apps.screens.file_unreadable", work_item=item, name=row.name, error=str(error))
        raise not_found("File", file) from error
    headers = content_headers(row, download=row.media_type not in _INLINE)
    return Response(content=data, media_type=row.media_type, headers=headers)
