# SPDX-License-Identifier: Apache-2.0
"""A page or a diagram a model wrote runs in the console's frame (S95-15, ADR 0301): which revision may, the
address it is opened at, and what is asked again when that address is opened.

**Which revision runs** (`refusal`, points 2, 3 and 11). An `html` revision of 2 MiB at most or a `mermaid`
one, on a deployment that declares a content origin, in an organisation whose `artifacts.pages` is not `off`,
and, whatever that setting:

- a person's revision: not `restricted`, and written in a discussion that carried no taint. The provenance
  the revision records (ADR 0295 §10) must SAY so. One that is absent (written before S95-05, or outside a
  discussion), that is not read as a provenance, or whose list of sources was cut does not run; neither does
  one that names a file, an image included: the mark is for the web tools, which an image does not close, and
  a page that holds a file's content never runs (finding 5);
- an output of a run: its work item is not marked restricted (ADR 0114), and nobody handed a file to it or to
  the one it was fanned out from. What a
  step read is not recorded file by file, so a file handed to the ticket may be in each of its outputs, and
  the file itself is no output at all;
- a person's copy of a run's output (ADR 0295 §14): both. It runs where the output it was copied from would,
  asked of the work item as it is now: sharing an output does not make a page run that did not.

A page that runs can send out what it shows, and no browser prevents it. So `not_sourced`, the default of
`artifacts.pages`, also refuses (`sourced`) every page made from something outside the discussion: a
provenance that names any source (a connector, a knowledge base, the web, the platform's own work), and every
output of a run. `all` is an administrator's choice to run those too.

**A page refused only for its sources opens inert** (S102-14, ADR 0338 §5). Where `sourced` is the one reason
an `html` revision does not run (every other rule holds, its size included), it is not refused: its address
is given, and the content host serves it under a policy that runs no script at all (`headers.inert_headers`,
and a frame without `allow-scripts`). What it shows stays visible; nothing in it can send it out. `inert`
decides it, and `resolve` decides it again at each request: `off` still closes the address, and `all` runs
the same page's scripts. A diagram is drawn by a script, so a sourced one stays refused: inert, it would show
nothing.

**The address** (`ask`, point 6) is for one person, one browser session, one revision and five minutes. Only
a browser session asks for one: an API token, a developer surface and a frame token have none to bind it to.

**What is asked again** (`resolve`), at the shell and at the page alike, whatever the token says: that the
session still holds, that the person still exists and still reads THAT version (through the door that decides
every read of a person's artifact, or through their rights on the project), that the revision is the one the
address was made for (its digest), every rule of `refusal`, and the sha256 of the bytes. So an unshare, an
unpublication, a sign-out, a restriction or the setting turned off closes the address at once; what a browser
has already loaded stays in that browser. Nothing says which of them closed it: `None`, and the content host
gives its one refusal.

**A report** (S97-06, ADR 0309 §3). A `report` revision is data the platform draws: its page is the
platform's own (`content/report.py`), the report's JSON resolved by `tranibor_core.report.resolve_report` and
written inert, drawn by the renderer of `/libs/` under a policy that runs that script and nothing else. No
script of the model runs, so what made a page dangerous does not apply: `artifacts.pages`, the provenance, the
taint and a handed file decide nothing for a report, which opens for whoever may read it (ADR 0295 §8 decides
who that is, as for any read). It needs a content origin, is at most 2 MiB, and is refused (`invalid_report`,
with the sentences of `check_report`) when it cannot be drawn: an address is never given for one, and the page
of an address answers the content host's refusal if the revision no longer resolves.

**What is served** (S95-19, S97-03). The revision's own bytes, with the design system's kit written after the
doctype (`content/look.py`): its stylesheet, its fonts from `/libs/`, the organisation's colours as CSS
variables, and its title font, whose faces the content host serves under `/libs/theme/` (S102-15,
`content/theme_fonts.py`; `theme_font` answers those). They are read when the page is, so a change of colours
reaches the pages already written; an organisation whose colours cannot be read has its pages in the
platform's.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.artifact_pages import artifact_pages_of
from tranibor_core.report import ReportRefusedError

from ..config import Settings, get_settings
from ..content import libraries, look, theme_fonts, tokens
from ..content.diagram import diagram_document, library_of
from ..content.hints import without_hints
from ..content.host import ContentPage
from ..content.origin import console_origin
from ..content.report import read_report, renderer_of, report_document
from ..content.tokens import HEAD, WORK_ITEM, PageToken
from ..db.models import ArtifactRecord, Organization, Project, WorkItem
from ..db.session import ALL_ORGS, get_sessionmaker, limit_to_organisations
from ..errors import ApiError
from ..extensions import theme_provider
from ..knowledge import marked
from ..logging import get_logger
from ..object_store import object_store
from ..rate_limit import RateLimiter
from ..rbac import Permission, Principal
from ..theme import DEFAULT_THEME, Mode, resolve_theme
from . import person_artifacts
from .artifacts import content_or_conflict, holds_handed, revision

logger = get_logger("tranibor.content")

#: The types the frame shows (point 1): a page a model wrote, and a diagram the platform's page draws.
PAGE: Final = "html"
DIAGRAM: Final = "mermaid"
#: A report: data the platform's own page draws (S97-06, ADR 0309 §3).
REPORT: Final = "report"
TYPES: Final = frozenset({PAGE, DIAGRAM, REPORT})

NO_CONTENT_ORIGIN = "no_content_origin"
PAGES_OFF = "pages_off"
NOT_A_PAGE = "not_a_page"
RESTRICTED = "restricted"
TAINTED = "tainted"
PROVENANCE_UNKNOWN = "provenance_unknown"
HANDED = "handed_file"
SOURCED = "sourced"
TOO_LARGE = "too_large"
NO_BROWSER_SESSION = "no_browser_session"
ALTERED = "altered"
TOO_MANY = "too_many"
INVALID_REPORT = "invalid_report"

#: What one browser session may ask for in a minute (finding 7), on each replica and in memory, as the
#: platform's other limits are (`rate_limit.py`): addresses, and requests to the content host. Opening a page
#: is two of those (its shell, then itself); past them an address is refused like any other.
ASKED = RateLimiter(30)
OPENED = RateLimiter(120)

#: Each refusal: its status, and the sentence a caller reads. The console words each code itself.
REFUSALS: Final[dict[str, tuple[int, str]]] = {
    NOT_A_PAGE: (422, "only an `html` page, a `mermaid` diagram and a `report` are opened as a page"),
    NO_CONTENT_ORIGIN: (409, "this deployment declares no host for pages (TRANIBOR_CONTENT_ORIGIN)"),
    PAGES_OFF: (403, "this organisation does not run pages (`artifacts.pages`)"),
    RESTRICTED: (403, "a page written after a restricted read never runs: read its source or download it"),
    TAINTED: (403, "a page written after a file was read never runs: read its source or download it"),
    PROVENANCE_UNKNOWN: (
        403,
        "what this version was made from is not fully recorded, so it does not run: read its source",
    ),
    HANDED: (
        403,
        "a file was handed to this work item, and may be in each of its outputs: none runs, read its source",
    ),
    SOURCED: (
        403,
        "this page was made from sources outside the discussion, and this organisation does not run those "
        "(`artifacts.pages`)",
    ),
    TOO_LARGE: (422, "a page is at most 2 MiB: download it"),
    NO_BROWSER_SESSION: (403, "a page is opened from a console session: sign in again"),
    ALTERED: (409, "the content of this version cannot be read as it was written, so it is not run"),
    TOO_MANY: (429, "this session opened too many pages in a minute: try again shortly"),
    INVALID_REPORT: (422, "this report cannot be drawn"),
}


def refuse(code: str, retry_after: int | None = None) -> ApiError:
    status, detail = REFUSALS[code]
    return ApiError(status, "The page does not run", detail, retry_after=retry_after, extra={"code": code})


def _by_its_provenance(row: ArtifactRecord) -> str | None:
    """Why a PERSON's revision does not run, from what it records of its discussion; `None` when the record
    proves that nothing restricted and no file was read before it was written."""
    if row.restricted:
        return RESTRICTED
    made_from: Any = row.provenance
    if not isinstance(made_from, dict):
        return PROVENANCE_UNKNOWN
    if made_from.get("tainted") is True:
        return TAINTED
    sources = made_from.get("sources")
    if made_from.get("tainted") is not False or made_from.get("truncated") is not False:
        return PROVENANCE_UNKNOWN
    if not isinstance(sources, list) or not all(isinstance(source, dict) for source in sources):
        return PROVENANCE_UNKNOWN
    if any(source.get("restricted") is not False for source in sources):
        return RESTRICTED
    return TAINTED if any(source.get("kind") == "file" for source in sources) else None


def refusal(
    row: ArtifactRecord,
    organisation: Organization | None,
    settings: Settings,
    item: WorkItem | None,
    *,
    holds_a_file: bool,
) -> str | None:
    """Why this revision does not run, as a code of `REFUSALS`; `None` when it does. `item` is the work item
    whose output it is or was copied from, and `holds_a_file` whether anybody handed it one (`holds_handed`);
    a person's revision is also decided by its provenance. A copy whose work item was not read does not
    run."""
    if row.type not in TYPES:
        return NOT_A_PAGE
    if settings.content_origin_declared is None:
        return NO_CONTENT_ORIGIN
    if row.type == REPORT:
        # Nothing of the model runs in a report's page (ADR 0309 §3): who may read it may open it.
        return TOO_LARGE if row.size > person_artifacts.MAX_PAGE_BYTES else None
    runs = artifact_pages_of(organisation.settings) if organisation is not None else "off"
    if runs == "off":
        return PAGES_OFF
    if row.work_item_id is None and (why := _by_its_provenance(row)) is not None:
        return why
    if item is None:
        if row.work_item_id is not None or row.source_version is not None:
            return PROVENANCE_UNKNOWN
    elif item.restricted_knowledge:
        return RESTRICTED
    elif holds_a_file:
        # Who reads a copy may not read its work item: they are told what a page of theirs would be.
        return HANDED if row.work_item_id is not None else TAINTED
    if row.size > person_artifacts.MAX_PAGE_BYTES:
        return TOO_LARGE
    # Last, so that `sourced` says every other rule holds: such a page opens inert (`inert`).
    if runs != "all" and (item is not None or (row.provenance or {}).get("sources") != []):
        return SOURCED
    return None


def inert(row: ArtifactRecord, why: str | None, *, own: bool = False) -> bool:
    """Whether `row`, refused for `why` (`refusal`), opens inert instead: an `html` page whose one reason is
    `sourced` (ADR 0338 §5), which `refusal` says only once every other rule holds, the size included; or,
    for its `own`er alone, one made after a file of theirs was read, with nothing restricted (ADR 0374)."""
    if row.type != PAGE:
        return False
    return why == SOURCED or (own and why == TAINTED and _file_is_the_one_reason(row))


def _file_is_the_one_reason(row: ArtifactRecord) -> bool:
    """A person's own revision whose record is complete, names nothing restricted and is not a ticket's or a
    copy: the file read is all that keeps it from running."""
    made_from: Any = row.provenance
    if row.restricted or row.work_item_id is not None or row.source_version is not None:
        return False
    if row.size > person_artifacts.MAX_PAGE_BYTES or not isinstance(made_from, dict):
        return False
    sources = made_from.get("sources")
    if made_from.get("tainted") is not True or made_from.get("truncated") is not False:
        return False
    return isinstance(sources, list) and all(
        isinstance(source, dict) and source.get("restricted") is False for source in sources
    )


async def _owns(
    session: AsyncSession, principal: Principal, row: ArtifactRecord, holder_id: str, item: WorkItem | None
) -> bool:
    """Whether `principal` owns this revision's artifact; never a ticket's output or a copy of one."""
    if row.work_item_id is not None or item is not None:
        return False
    opened = await person_artifacts.read_again(session, principal, holder_id)
    return opened is not None and opened.is_owner


async def _why_not(
    session: AsyncSession, row: ArtifactRecord, org_id: str, settings: Settings, item: WorkItem | None
) -> str | None:
    """`refusal`, with what it needs read now."""
    holds_a_file = item is not None and await holds_handed(session, item)
    organisation = await session.get(Organization, org_id)
    return refusal(row, organisation, settings, item, holds_a_file=holds_a_file)


@dataclass(frozen=True, slots=True)
class Address:
    """Where the console opens the page, and until when."""

    url: str
    expires_at: datetime
    #: The page opens without its scripts (ADR 0338 §5): the console says so above it.
    inert: bool = False


async def ask(
    session: AsyncSession,
    principal: Principal,
    row: ArtifactRecord,
    *,
    org_id: str,
    holder_id: str,
    console: str,
    item: WorkItem | None = None,
) -> Address:
    """An address for the revision `row`, which the caller's door let `principal` read; `item` is the work
    item whose output it is or was copied from (`person_artifacts.copied_from`). `ApiError` with a `code` of
    `REFUSALS` when it does not run."""
    settings = get_settings()
    why = await _why_not(session, row, org_id, settings, item)
    origin = settings.content_origin_declared
    own = why == TAINTED and await _owns(session, principal, row, holder_id, item)
    if (why is not None and not inert(row, why, own=own)) or origin is None:
        raise refuse(why or NO_CONTENT_ORIGIN)
    if principal.credential != "cookie" or principal.session_id is None:
        raise refuse(NO_BROWSER_SESSION)
    admitted, wait = ASKED.admits(principal.session_id)
    if not admitted:
        raise refuse(TOO_MANY, wait)
    try:
        data = await content_or_conflict(
            object_store(), row
        )  # said here: the frame could only show a refusal
    except ApiError as altered:
        raise refuse(ALTERED) from altered
    if row.type == REPORT:
        try:
            # The page it will serve, made now and kept for the page's opening (`report_page`).
            await report_page(row.digest, data, renderer_of(libraries.load()))
        except ReportRefusedError as refused:
            # The sentences say what to correct: they name the report's own datasets, columns and blocks.
            status, detail = REFUSALS[INVALID_REPORT]
            raise ApiError(
                status,
                "The page does not run",
                " ".join(refused.problems) or detail,
                extra={"code": INVALID_REPORT},
            ) from None
    token, expires = tokens.mint(
        PageToken(
            user_id=principal.user_id,
            session_id=principal.session_id,
            holder=WORK_ITEM if row.work_item_id is not None else HEAD,
            holder_id=holder_id,
            name=row.name if row.work_item_id is not None else "",
            version=row.version,
            digest=row.digest,
            console=console,
        ),
        settings,
    )
    return Address(f"{origin.value}/s/{token}", datetime.fromtimestamp(expires, UTC), inert=why is not None)


async def _a_persons(
    session: AsyncSession, principal: Principal, page: PageToken
) -> tuple[ArtifactRecord, str, WorkItem | None] | None:
    opened = await person_artifacts.read_again(session, principal, page.holder_id)
    if opened is None:
        return None
    row = await person_artifacts.revision_for(session, opened, page.version)
    return row, opened.head.org_id, await person_artifacts.copied_from(session, opened)


async def _a_work_items(
    session: AsyncSession, principal: Principal, page: PageToken
) -> tuple[ArtifactRecord, str, WorkItem | None] | None:
    """The output, while its work item and its project exist and `principal` still reads them."""
    item = await session.get(WorkItem, page.holder_id)
    project = await session.get(Project, item.project_id) if item is not None else None
    organisation = await session.get(Organization, project.org_id) if project is not None else None
    if item is None or project is None or organisation is None:
        return None
    if not principal.can(Permission.PROJECT_READ, organisation.slug, project.slug):
        return None
    if not await marked.readable(session, principal, item, organisation.id):
        return None
    return await revision(session, item.id, f"{page.name}@{page.version}"), organisation.id, item


async def _still_runs(
    session: AsyncSession, page: PageToken, settings: Settings
) -> tuple[ArtifactRecord, str, bool] | None:
    """The revision the address was made for, its organisation and whether it opens inert, if everything that
    let it be made still holds. Inert is decided now, never read from the token: a setting turned to `all`
    runs the page's scripts at its next opening, and one turned back to `not_sourced` stops them."""
    from ..deps import principal_of_session  # `deps` imports the services

    principal = await principal_of_session(session, page.user_id, page.session_id)
    if principal is None:
        return None
    held = _a_persons if page.holder == HEAD else _a_work_items
    found = await held(session, principal, page)
    if found is None:
        return None
    row, org_id, item = found
    if row.digest != page.digest:
        return None
    why = await _why_not(session, row, org_id, settings, item)
    own = why == TAINTED and await _owns(session, principal, row, page.holder_id, item)
    if why is not None and not inert(row, why, own=own):
        return None
    return row, org_id, why is not None


async def _theme_of(org_id: str) -> tuple[dict[str, Any], str | None]:
    """The console theme of the organisation and its slug, read as `GET /theme` reads it: a provider gets the
    platform scope, in a session that reads nothing else. Colours never keep a page from opening."""
    try:
        async with get_sessionmaker()() as session:
            await limit_to_organisations(session, ALL_ORGS)
            organisation = await session.get(Organization, org_id)
            slug = organisation.slug if organisation else None
            theme, _ = await resolve_theme(session, slug)
            return theme, slug
    except Exception:
        logger.exception("content.theme_failed", org=org_id)
        return DEFAULT_THEME, None


async def _faces(theme: dict[str, Any], slug: str | None) -> tuple[theme_fonts.ServedFace, ...]:
    """The title font's faces the content host serves for this theme; a face that cannot be read is left out,
    and never keeps a page from opening."""
    try:
        return await theme_fonts.served_faces(theme_fonts.title_font(theme), slug)
    except Exception:
        logger.exception("content.theme_font_failed", org=slug)
        return ()


async def served(data: bytes, org_id: str, mode: Mode | None) -> bytes:
    """A page's document as the content host serves it in `mode`: the organisation's colours and title font
    after its doctype. The render check opens exactly this (S97-04), so that what it judges is what a reader
    is shown."""
    theme, slug = await _theme_of(org_id)
    return look.dressed(data, look.style(theme, mode, await _faces(theme, slug)))


async def theme_files(org_id: str) -> dict[str, bytes]:
    """The faces of the organisation's title font by where its pages load them under `/libs/`: what the render
    check serves the page it opens, so that a page wearing the title font is not refused for it (S97-04). A
    face that cannot be read is left out, as `served` leaves it out of the page."""
    theme, slug = await _theme_of(org_id)
    try:
        return await theme_fonts.served_files(theme_fonts.title_font(theme), slug)
    except Exception:
        logger.exception("content.theme_font_failed", org=slug)
        return {}


async def theme_font(key: str, digest: str) -> bytes | None:
    """The content host's `FontResolver`: the face of the title font of `key`'s CURRENT theme (`_`: the
    instance's) whose bytes have this digest, or `None`. The theme is read as `GET /theme?org=` reads it,
    which anyone may: this serves nothing that route and the theme's own files do not already show."""
    if theme_provider() is None:  # the default theme names no font
        return None
    slug = theme_fonts.slug_of(key)
    async with get_sessionmaker()() as session:
        await limit_to_organisations(session, ALL_ORGS)
        theme, _ = await resolve_theme(session, slug)
    return await theme_fonts.file_of(theme, digest)


def _report_page(data: bytes, renderer: str) -> bytes:
    """A report's page, resolved: run in `_REPORTS`, off the event loop."""
    return report_document(read_report(data), renderer)


#: The threads that resolve reports (S97-06's independent review): two, apart from the default executor, so
#: that reports being resolved never take the threads the rest of the API hands work to. A resolution is
#: bounded by `tranibor_core.report` (its weight before, its operations while); the third waits its turn.
_REPORTS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tranibor-report")
#: The pages made, or their refusal, by (revision digest, renderer): asking an address and opening its page
#: make one page, and so does a page opened again. Bounded in bytes and in entries.
_MADE: OrderedDict[tuple[str, str], bytes | tuple[str, ...]] = OrderedDict()
MADE_BYTES: Final = 64 * 1024 * 1024
MADE_ENTRIES: Final = 64


def _keep(key: tuple[str, str], made: bytes | tuple[str, ...]) -> None:
    _MADE[key] = made
    _MADE.move_to_end(key)
    while len(_MADE) > MADE_ENTRIES or (
        len(_MADE) > 1 and sum(len(v) for v in _MADE.values() if isinstance(v, bytes)) > MADE_BYTES
    ):
        _MADE.popitem(last=False)


async def report_page(digest: str, data: bytes, renderer: str) -> bytes:
    """The page of the report whose stored bytes are `data` (their digest checked by the caller), made once
    in `_REPORTS` and kept; `ReportRefusedError` when it cannot be drawn, its sentences kept too."""
    key = (digest, renderer)
    made = _MADE.get(key)
    if made is None:
        try:
            made = await asyncio.get_running_loop().run_in_executor(_REPORTS, _report_page, data, renderer)
        except ReportRefusedError as refused:
            made = refused.problems
        _keep(key, made)
    else:
        _MADE.move_to_end(key)
    if isinstance(made, tuple):
        raise ReportRefusedError(made)
    return made


async def resolve(token: str) -> ContentPage | None:
    """The content host's resolver (`content.host.PageResolver`): what the address opens now, or `None`.

    It is handed no cookie and no request: it opens its own session, as the person the token names. The bytes
    are read, and their digest checked, for the shell as for the page (point 6)."""
    settings = get_settings()
    if token.startswith(tokens.APP_PAGE_PREFIX):
        from .apps import pages as app_pages  # a partner's page of an app (S112-40), sealed for its own use

        return await app_pages.resolve(token)
    page = tokens.read(token, settings)
    if page is None:
        from . import conversation_interfaces  # a server's own interface (ADR 0353), sealed for its own use

        return await conversation_interfaces.resolve(token)
    if not OPENED.admits(page.session_id)[0]:
        return None
    try:
        console = console_origin(page.console)
    except ValueError:  # an address no policy can name: nobody could be said to frame the page
        return None
    try:
        async with get_sessionmaker()() as session:  # reads only: nothing to commit
            found = await _still_runs(session, page, settings)
        if found is None:
            return None
        row, org_id, without_scripts = found
        data = await content_or_conflict(object_store(), row)
    except ApiError:
        return None
    renderer = None
    if without_scripts:
        data = without_hints(data)  # no script, and nothing the browser would fetch by itself
    if row.type == DIAGRAM:
        data = diagram_document(data.decode("utf-8", "replace"), library_of(libraries.load()))
    elif row.type == REPORT:
        renderer = renderer_of(libraries.load())
    digest, stored, drawn_by = row.digest, data, renderer

    async def document(mode: Mode | None) -> bytes | None:
        page = stored
        if drawn_by is not None:
            # Made when the page is asked for, never for its shell (`/s/`): a report that no longer
            # resolves opens the content host's refusal.
            try:
                page = await report_page(digest, stored, drawn_by)
            except ReportRefusedError:
                return None
        return await served(page, org_id, mode)

    return ContentPage(console_origin=console, document=document, renderer=renderer, inert=without_scripts)
