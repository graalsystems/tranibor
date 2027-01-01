# SPDX-License-Identifier: Apache-2.0
"""A partner's own page: `openAppPage` (S112-40)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel

from ...app_sessions import AppCtx
from ...deps import Config, Db
from ...origin_guard import console_of
from ...services.apps import pages

router = APIRouter(tags=["apps"])


class AppPageAddress(BaseModel):
    url: str
    expires_at: datetime
    #: The version of the page library this page loads; empty when it loads none.
    library: str


@router.post(
    "/me/apps/{org}/{app}/screens/{screen}/page",
    response_model=AppPageAddress,
    operation_id="openAppPage",
)
async def open_app_page(
    screen: Annotated[str, Path(max_length=63)],
    request: Request,
    ctx: AppCtx,
    session: Db,
    settings: Config,
) -> AppPageAddress:
    """The address the shell frames this screen's page at, for five minutes and this session."""
    url, expires_at, library = await pages.ask(
        session, ctx, screen, console=await console_of(request, settings)
    )
    return AppPageAddress(url=url, expires_at=expires_at, library=library)
