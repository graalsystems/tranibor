# SPDX-License-Identifier: Apache-2.0
"""A partner's own page of a screen (ADR 0391 point 5, ADR 0392 §10, S112-40): the address it is framed at,
and what is read again when that address is opened.

**The page is hostile until proven otherwise.** It is served as the version the installation pins ships it,
under `tranibor_core.page_policy`: each of its scripts is named one by one, it reaches nothing, and every
`/libs/` file it names is of the platform's closed list (`content/libraries.py`), which the reader of the
app's files does not check.

**The address** (`ask`) is for one person, one session, one installation, one pinned version, one screen and
five minutes. 409 `pages_off` when pages do not run for that screen: the shell then draws its blocks.

**What is asked again** (`resolve`), whatever the token says: the session, the person, the installation (not
removed, not suspended, still pinning that version), the grant, the role's screens, the organisation's
`app_pages`, the plugin still installed. Every refusal is `None`, and the content host gives its one answer.

**What it reads.** The content host has no person's request: `resolve` names the organisation, the person and
the project on its session before it reads anything of a customer (the wall of `db/project_wall.py`), so a
token cannot be made to show another customer's page, whatever it names.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.app_settings import app_pages_of
from tranibor_core.page_policy import PageScripts, page_style, with_style
from tranibor_core.plugins import app_cards

from ...app_sessions import AppContext
from ...config import Settings, get_settings
from ...content import libraries, look, tokens
from ...content.host import ContentPage
from ...content.origin import console_origin
from ...db.models import AppGrant, AppInstallation, Organization, OrgPlugin, User, UserSession
from ...db.session import (
    ALL_ORGS,
    get_sessionmaker,
    limit_to_organisations,
    limit_to_project,
    name_the_user,
)
from ...errors import ApiError, not_found
from ...rate_limit import RateLimiter
from ...theme import MODES, Mode, effective_tokens
from .. import artifact_pages, confidential
from ..plugin_files import AppFiles, AppPage, app_at

PAGES_OFF: Final = "pages_off"
#: The manifest's name of the library a partner's page loads to speak with its shell (S112-41).
PAGE_LIBRARY: Final = libraries.APP
#: What one session may ask for in a minute, on each replica and in memory (`rate_limit.py`): addresses, and
#: requests to the content host, of which opening a page makes two (its shell, then itself).
ASKED = RateLimiter(30)
OPENED = RateLimiter(120)


def _off(why: str) -> ApiError:
    return ApiError(409, "Conflict", why, extra={"code": PAGES_OFF})


def _listed(page: AppPage) -> list[str]:
    """The `/libs/…` files `page` names that are no script of the closed list."""
    served = libraries.load()
    return [
        path
        for path in page.libraries
        if (found := served.get(path.removeprefix("/libs/"))) is None or not found.is_script
    ]


def _page_of(files: AppFiles, role: str, screen: str) -> AppPage | None:
    """The page of `screen`, when `role` opens that screen and it has one."""
    if not any(one["id"] == screen for one in app_cards.screens_of(files.document, role)):
        return None
    return files.pages.get(screen)


async def ask(
    session: AsyncSession, ctx: AppContext, screen: str, *, console: str
) -> tuple[str, datetime, str]:
    """The address of `screen`'s page, until when it opens it, and the version of the page library it loads
    (empty when it loads none). 404 for a screen the role does not open."""
    session_id = ctx.principal.session_id
    admitted, wait = ASKED.admits(session_id or ctx.principal.user_id)
    if not admitted:
        raise ApiError(
            429, "Too many requests", "too many pages were asked for in a minute", retry_after=wait
        )
    installation = ctx.installation
    files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
    if files is None:
        raise not_found("App", ctx.app)
    if not any(one["id"] == screen for one in app_cards.screens_of(files.document, ctx.role)):
        raise not_found("Screen", screen)
    page = files.pages.get(screen)
    if page is None:
        raise _off("this screen has no page of its own")
    settings = get_settings()
    origin = settings.content_origin_declared
    if origin is None:
        raise _off("this deployment declares no host for pages")
    organisation = await session.get(Organization, installation.org_id)
    if organisation is None or app_pages_of(organisation.settings) != "on":
        raise _off("pages are turned off for this organisation")
    if unknown := _listed(page):
        raise _off(f"this page loads a library the platform does not serve: {', '.join(unknown)[:200]}")
    if session_id is None:
        raise _off("this session is too old to open a page: sign in again")
    token, expires = tokens.mint_app_page(
        tokens.AppPageToken(
            org_id=installation.org_id,
            installation_id=installation.id,
            user_id=ctx.principal.user_id,
            session_id=session_id,
            digest=installation.plugin_digest,
            screen=screen,
            console=console,
        ),
        settings,
    )
    served = libraries.load()
    loaded = (served[path.removeprefix("/libs/")] for path in page.libraries)
    version = next((library.version for library in loaded if library.name == PAGE_LIBRARY), "")
    return f"{origin.value}/s/{token}", datetime.fromtimestamp(expires, UTC), version


async def _session_holds(session: AsyncSession, said: tokens.AppPageToken) -> bool:
    """The session the address was asked from, read without using it: an app's, of this installation, or a
    console's cookie, which `deps.principal_of_session` judges as it does for a model's page."""
    from ...browser_sessions import APP_KIND
    from ...deps import principal_of_session  # `deps` imports the services

    row = await session.get(UserSession, said.session_id)
    if row is None or row.user_id != said.user_id:
        return False
    if row.kind != APP_KIND:
        return await principal_of_session(session, said.user_id, said.session_id) is not None
    now = datetime.now(UTC)
    ends = [row.expires_at, row.idle_expires_at]
    return (
        row.app_installation_id == said.installation_id
        and row.revoked_at is None
        and all(end is not None and (end if end.tzinfo else end.replace(tzinfo=UTC)) > now for end in ends)
        and await session.get(User, said.user_id) is not None
    )


async def _still_opens(
    session: AsyncSession, said: tokens.AppPageToken, settings: Settings
) -> tuple[AppPage, str | None] | None:
    """The page and the installation's colour, if everything that let the address be made still holds."""
    # By its id, each: whose session this is, and the slug the organisation's scope is named by.
    await limit_to_organisations(session, ALL_ORGS)
    await name_the_user(session, said.user_id)
    if not await _session_holds(session, said):
        return None
    organisation = await session.get(Organization, said.org_id)
    if organisation is None:
        return None
    await limit_to_organisations(session, [organisation.slug])
    await name_the_user(session, said.user_id)
    installation = (
        await session.execute(
            select(AppInstallation)
            .where(AppInstallation.id == said.installation_id, AppInstallation.org_id == said.org_id)
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    if (
        installation is None
        or installation.suspended_at is not None
        or installation.plugin_digest != said.digest
    ):
        return None
    await limit_to_project(session, installation.project_id)
    role = (
        await session.execute(
            select(AppGrant.role)
            .where(
                AppGrant.installation_id == installation.id,
                AppGrant.user_id == said.user_id,
                AppGrant.ended_at.is_(None),
            )
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    plugin = await session.execute(
        select(OrgPlugin.id).where(OrgPlugin.org_id == said.org_id, OrgPlugin.name == installation.plugin)
    )
    if role is None or plugin.first() is None or app_pages_of(organisation.settings) != "on":
        return None
    files = await app_at(session, said.org_id, said.digest, installation.app_name)
    page = _page_of(files, role, said.screen) if files is not None else None
    if page is None or _listed(page) or settings.content_origin_declared is None:
        return None
    colour = (installation.look or {}).get("colour")
    return page, str(colour) if colour else None


async def resolve(token: str) -> ContentPage | None:
    """The content host's resolver for an app page's address (`artifact_pages.resolve` calls it)."""
    settings = get_settings()
    said = tokens.read_app_page(token, settings)
    if said is None or not OPENED.admits(said.session_id)[0]:
        return None
    try:
        console = console_origin(said.console)
        async with get_sessionmaker()() as session:  # reads only: nothing to commit
            found = await _still_opens(session, said, settings)
    except (ValueError, ApiError):  # no policy can name the console, or the session is refused
        return None
    if found is None:
        return None
    page, colour = found
    org_id = said.org_id

    async def document(mode: Mode | None) -> bytes:
        theme, _ = await artifact_pages._theme_of(org_id)
        served = libraries.load()
        files = {library.name: file for file, library in reversed(list(served.items()))}
        style = page_style(
            {each: effective_tokens(theme, each) for each in MODES},
            mode,
            accent=colour,
            fonts={family: files[name] for family, name in look.FONTS if name in files},
        )
        return with_style(page.content, style)

    return ContentPage(
        console_origin=console,
        document=document,
        app=PageScripts(digests=page.inline_scripts, libraries=page.libraries),
    )
