# SPDX-License-Identifier: Apache-2.0
"""A server's own interface, shown in a discussion for the call that has one (MCP Apps, ADR 0353).

**Kept** (`note`): a call the model made in a discussion of the house assistant, of a tool that announces an
interface, on a connector opened to Ask whose interfaces an administrator turned on. What is kept is what the
interface is fed with: the arguments and the whole result (its secrets masked), 256 KiB at most as JSON. A
larger one shows no interface: the answer's text stands alone. The model reads the same text either way.

**Opened** (`open_interface`): the person's browser asks for the address. The server's resource is read then,
as the person (never the connector's own identity), so that what is shown is the server's current page. The
bytes are put in the object store under their digest and the address names the digest, so that any replica
serves them; they are the server's page, not the person's data, which travels only between the console and the
frame. The page gets the domains it asks for that the administrator approved, and nothing else.

**Served** (`resolve`): the content host asks everything again: the browser session, the discussion's owner,
the kept call, the connector still opened with its interfaces on, and its approved domains as they are now.

**Calling** (`answer_call`): the interface may call its own server's tools and no other. A read is made as the
person and answered. A write reaches nothing: it is filed as a proposal (`conversation_actions`) that the
console asks the person about in its own words, outside the frame; the confirmation runs it as any proposal of
the discussion. Each call is booked, and a browser session makes 60 a minute at most.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.mcp import UI_MIME_TYPE, McpError
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core.secrets import SecretNotFound

from ..config import Settings, get_settings
from ..content import tokens
from ..content.host import ContentPage
from ..content.origin import console_origin
from ..content.tokens import InterfaceToken
from ..db.models import AgentSessionRecord, ConversationAction, ConversationInterface, OrgConnector, Project
from ..db.session import get_sessionmaker, outside_the_transaction
from ..errors import ApiError, not_found
from ..logging import get_logger
from ..object_store import object_store
from ..rate_limit import RateLimiter
from ..rbac import Principal
from .ask_sources import is_house, reached_operation
from .broker import (
    ArgumentsRefused,
    BrokerTool,
    call,
    check_arguments,
    client_as,
    result_for_the_interface,
    two_step_argument,
)
from .connected_accounts import AccountNotConnected
from .connector_view import title_of
from .conversation_actions import acting_as, book, propose_for_an_interface
from .conversation_origin import writes_allowed
from .conversation_steps import JOURNAL_INTERFACE
from .identity_exchange import IdentityUnavailable
from .mcp_gateway import RouteRefusal, route_of
from .mcp_interfaces import for_the_interface, has_border, interfaces_on, shows_interface, sources_of
from .platform_network import PlatformNetworkRefused, PlatformRateLimited, enforce_connector_call

log = get_logger("tranibor.interfaces")

#: The most a kept call weighs, its arguments and its result as JSON.
MAX_KEPT_BYTES: Final = 256 * 1024
#: The most a call of the interface answers it whole.
MAX_ANSWER_BYTES: Final = 1024 * 1024
#: The most an interface's page weighs: a server sends its whole application in it.
MAX_PAGE_BYTES: Final = 8 * 1024 * 1024
READ_TIMEOUT_S: Final = 30.0

ASKED = RateLimiter(60)
OPENED = RateLimiter(240)
CALLED = RateLimiter(60)

#: Said to the model after a result its server shows: the person sees it, so the answer need not repeat it.
SHOWN: Final = (
    "(The person sees this result under your answer, in the service's own interactive card: do not list its "
    "fields again, say only what the question needs.)"
)

NO_CONTENT_ORIGIN = "no_content_origin"
NO_BROWSER_SESSION = "no_browser_session"
TOO_MANY = "too_many"
OFF = "interfaces_off"
UNREADABLE = "interface_unreadable"
NOT_ITS_TOOL = "not_its_tool"
READ_ONLY = "read_only"

REFUSALS: Final[dict[str, tuple[int, str]]] = {
    NO_CONTENT_ORIGIN: (409, "this deployment declares no host for pages (TRANIBOR_CONTENT_ORIGIN)"),
    NO_BROWSER_SESSION: (403, "an interface is opened from a console session: sign in again"),
    TOO_MANY: (429, "too many requests from this browser session in a minute: try again shortly"),
    OFF: (403, "this connector's interfaces are not shown in discussions: an administrator turns them on"),
    UNREADABLE: (502, "the server did not give the interface of this call"),
    NOT_ITS_TOOL: (403, "this interface may not call that tool"),
    READ_ONLY: (403, "this discussion was opened read-only: nothing is written from it"),
}


def refuse(code: str, *, detail: str | None = None, retry_after: int | None = None, **extra: Any) -> ApiError:
    status, said = REFUSALS[code]
    return ApiError(
        status, "The interface", detail or said, retry_after=retry_after, extra={"code": code, **extra}
    )


# ───────────────────────────── keeping a call ─────────────────────────────


def _tool_title(operation: Any) -> str:
    told = (operation.definition or {}).get("title")
    return str(told).strip()[:200] if isinstance(told, str) and told.strip() else str(operation.name)


async def note(
    session: AsyncSession, record: AgentSessionRecord, tool: BrokerTool, arguments: dict[str, Any]
) -> ConversationInterface | None:
    """Keeps the call `tool` just answered, when its server shows an interface of it (see the module), and
    says so in the turn's journal. Called right after a successful call, by whoever made it."""
    result = result_for_the_interface()
    if (
        result is None
        or not shows_interface(tool.connector, tool.operation)
        or record.kind != "conversation"
        or not record.user_id
    ):
        return None
    if not tool.connector.offered_to_ask or not await is_house(session, record):
        return None
    if get_settings().content_origin_declared is None:
        return None
    weight = len(json.dumps([arguments, result], ensure_ascii=False, default=str).encode())
    if weight > MAX_KEPT_BYTES:
        log.info("interface.too_large", session_id=record.id, tool=tool.name, bytes=weight)
        return None
    from .agent_sessions import journal

    row = ConversationInterface(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id,
        connector=tool.connector.name,
        operation=tool.operation.name,
        resource_uri=str((tool.operation.interface or {})["resource_uri"]),
        arguments=arguments,
        result=result,
    )
    session.add(row)
    await session.flush()
    await journal(
        session,
        record,
        JOURNAL_INTERFACE,
        {
            "interface": row.id,
            "connector": tool.connector.name,
            "connector_title": title_of(tool.connector)[0],
            "operation": tool.operation.name,
            "title": _tool_title(tool.operation),
        },
    )
    return row


# ───────────────────────────── opening it ─────────────────────────────


@dataclass(frozen=True, slots=True)
class Opened:
    """What the console frames, and what it feeds the frame with."""

    url: str
    expires_at: datetime
    tool: dict[str, Any]
    arguments: dict[str, Any]
    result: dict[str, Any]
    missing_domains: tuple[str, ...]
    open_domains: tuple[str, ...]
    border: bool


async def _kept(
    session: AsyncSession, record: AgentSessionRecord, interface_id: str
) -> ConversationInterface:
    row = await session.get(ConversationInterface, interface_id)
    if row is None or row.conversation_id != record.id or row.user_id != record.user_id:
        raise not_found("Interface", interface_id)
    return row


async def _its_tool(
    session: AsyncSession, record: AgentSessionRecord, connector: str, operation: str
) -> tuple[Project, BrokerTool, str] | None:
    """The operation as this discussion's person reaches it now, or `None`."""
    project = await session.get(Project, record.project_id) if record.project_id else None
    if project is None:
        return None
    found = await reached_operation(session, record, project, connector, operation, for_an_interface=True)
    return (project, *found) if found is not None else None


def _of_a_browser(principal: Principal, limiter: RateLimiter) -> str:
    """The browser session that asks, within its limit: a token shows and calls nothing here."""
    if principal.credential != "cookie" or principal.session_id is None:
        raise refuse(NO_BROWSER_SESSION)
    admitted, wait = limiter.admits(principal.session_id)
    if not admitted:
        raise refuse(TOO_MANY, retry_after=wait)
    return principal.session_id


def page_of(contents: list[dict[str, Any]], uri: str) -> tuple[bytes, Any] | None:
    """The page among what `resources/read` answered for `uri`, and its `_meta`; `None` when there is none
    the console shows (another type, no text, too large)."""
    for content in contents:
        if content.get("uri", uri) != uri:
            continue
        kind = "".join(str(content.get("mimeType", "")).lower().split())
        if kind != UI_MIME_TYPE:
            continue
        text, blob = content.get("text"), content.get("blob")
        if isinstance(text, str):
            page = text.encode("utf-8", "replace")
        elif isinstance(blob, str):
            try:
                page = base64.b64decode(blob, validate=True)
            except (binascii.Error, ValueError):
                continue
        else:
            continue
        return (page, content.get("_meta")) if 0 < len(page) <= MAX_PAGE_BYTES else None
    return None


async def _read(
    session: AsyncSession, record: AgentSessionRecord, tool: BrokerTool, mode: str, uri: str
) -> tuple[bytes, Any]:
    """The interface's page, read at its server as the person: the same steps as a call, in the same order
    (the route, the organisation's network bounds, the person's token, its egress allowlist)."""
    from .egress import egress_scope_for_org

    connector = tool.connector
    acting = await acting_as(session, record, connector.name, mode)
    try:
        async with egress_scope_for_org(session, connector.org_id, "api", f"mcp:{connector.name}"):
            route = await route_of(session, connector)
            await enforce_connector_call(session, connector, polite=not route.via_gateway, host=route.host)
            client = await client_as(session, connector, tool.operation.name, acting)
            async with outside_the_transaction(session):
                contents = await client.read_resource(uri)
    except AccountNotConnected as missing:
        raise refuse(UNREADABLE, detail=str(missing), connect_url=missing.connect_url) from missing
    except (*RouteRefusal, IdentityUnavailable, PlatformNetworkRefused, PlatformRateLimited) as refused:
        raise refuse(UNREADABLE, detail=str(refused)) from refused
    except (McpError, httpx.HTTPError, SecretNotFound) as failure:
        log.warning("interface.unreadable", connector=connector.name, error=type(failure).__name__)
        raise refuse(UNREADABLE) from failure
    found = page_of(contents, uri)
    if found is None:
        raise refuse(UNREADABLE)
    return found


def _key(org_id: str, digest: str) -> str:
    return f"interfaces/{org_id}/{digest}"


async def open_interface(
    session: AsyncSession,
    principal: Principal,
    record: AgentSessionRecord,
    interface_id: str,
    *,
    console: str,
) -> Opened:
    """The address of the interface of a kept call, for this browser session and five minutes, with what the
    console feeds it. `ApiError` with a `code` of `REFUSALS` when it is not shown."""
    settings = get_settings()
    row = await _kept(session, record, interface_id)
    origin = settings.content_origin_declared
    if origin is None:
        raise refuse(NO_CONTENT_ORIGIN)
    browser = _of_a_browser(principal, ASKED)
    found = await _its_tool(session, record, row.connector, row.operation)
    if found is None or not interfaces_on(found[1].connector):
        raise refuse(OFF)
    _, tool, mode = found
    page, meta = await _read(session, record, tool, mode, row.resource_uri)
    digest = hashlib.sha256(page).hexdigest()
    try:
        await object_store().put(_key(record.org_id, digest), page, "text/html")
    except ObjectStoreError as failure:
        raise refuse(UNREADABLE) from failure
    sources = sources_of(meta, tool.connector)
    ui = meta.get("ui") if isinstance(meta, dict) else None
    csp = ui.get("csp") if isinstance(ui, dict) else None
    token, expires = tokens.mint_interface(
        InterfaceToken(
            user_id=principal.user_id,
            session_id=browser,
            interface_id=row.id,
            digest=digest,
            # What the server asked for; what it gets is decided again when the page is served.
            asked={
                key: [d for d in value if isinstance(d, str) and len(d) <= 260][:32]
                for key, value in (csp.items() if isinstance(csp, dict) else ())
                if key in {"connectDomains", "resourceDomains", "frameDomains"} and isinstance(value, list)
            },
            console=console,
        ),
        settings,
    )
    operation = tool.operation
    return Opened(
        url=f"{origin.value}/s/{token}",
        expires_at=datetime.fromtimestamp(expires, UTC),
        tool={
            "name": operation.name,
            "title": _tool_title(operation),
            "description": operation.description or "",
            "inputSchema": operation.input_schema or {"type": "object"},
        },
        arguments=dict(row.arguments),
        result=dict(row.result),
        missing_domains=sources.missing,
        open_domains=tuple(sorted({*sources.connect, *sources.resource, *sources.frame})),
        border=has_border(meta),
    )


# ───────────────────────────── serving it ─────────────────────────────


async def resolve(token: str) -> ContentPage | None:
    """What an interface's address opens now, or `None` (the content host's resolver, after a page's)."""
    settings: Settings = get_settings()
    said = tokens.read_interface(token, settings)
    if said is None or not OPENED.admits(said.session_id)[0]:
        return None
    from ..deps import principal_of_session  # `deps` imports the services

    try:
        console = console_origin(said.console)
        async with get_sessionmaker()() as session:  # reads only: nothing to commit
            principal = await principal_of_session(session, said.user_id, said.session_id)
            row = await session.get(ConversationInterface, said.interface_id) if principal else None
            record = await session.get(AgentSessionRecord, row.conversation_id) if row is not None else None
            if row is None or record is None or record.user_id != said.user_id:
                return None
            found = await _its_tool(session, record, row.connector, row.operation)
            if found is None or not interfaces_on(found[1].connector):
                return None
            connector: OrgConnector = found[1].connector
            sources = sources_of({"ui": {"csp": said.asked}}, connector)
            org_id = record.org_id
        page = await object_store().get(_key(org_id, said.digest))
    except (ApiError, ValueError, ObjectStoreError):
        return None
    if hashlib.sha256(page).hexdigest() != said.digest:
        return None

    async def document(_mode: Any) -> bytes:
        return page  # the server's own, as it sent it: the console tells it the mode and the colours

    return ContentPage(console_origin=console, document=document, interface=sources)


# ───────────────────────────── its calls ─────────────────────────────


@dataclass(frozen=True, slots=True)
class CallAnswer:
    """What an interface's call became: the server's answer, or the proposal the person decides."""

    result: dict[str, Any] | None = None
    action: ConversationAction | None = None


def _refused_result(said: str) -> dict[str, Any]:
    """A refusal as the interface reads one: an MCP result in error, which it can show."""
    return {"content": [{"type": "text", "text": said}], "isError": True}


async def answer_call(
    session: AsyncSession,
    principal: Principal,
    record: AgentSessionRecord,
    interface_id: str,
    name: str,
    arguments: dict[str, Any],
) -> CallAnswer:
    """A `tools/call` of the interface of a kept call, on its own server only (see the module)."""
    row = await _kept(session, record, interface_id)
    _of_a_browser(principal, CALLED)
    found = await _its_tool(session, record, row.connector, name)
    if found is None:
        raise refuse(NOT_ITS_TOOL)
    project, tool, mode = found
    if not interfaces_on(tool.connector):
        raise refuse(OFF)
    if not for_the_interface(tool.operation.interface) or tool.needs_approval:
        raise refuse(NOT_ITS_TOOL)
    try:
        check_arguments(tool, arguments)
    except ArgumentsRefused as refusal:
        return CallAnswer(result=_refused_result(str(refusal)))
    if tool.is_write:
        if not writes_allowed(record):
            raise refuse(READ_ONLY)
        filed = await propose_for_an_interface(session, record, tool, mode, arguments, row.id)
        return (
            CallAnswer(result=_refused_result(filed)) if isinstance(filed, str) else CallAnswer(action=filed)
        )
    if (confirms := two_step_argument(tool)) is not None:
        arguments = {**arguments, confirms: False}  # ADR 0284: a read never applies
    acting = await acting_as(session, record, tool.connector.name, mode)
    code, body = await call(session, tool, arguments, project=project, acting=acting)
    whole = result_for_the_interface()
    await book(session, record, project, tool, code, body, acting, counted=False)
    if code != 200 and "content" not in body:
        return CallAnswer(result=_refused_result(str(body.get("error") or f"the server answered {code}")))
    if whole is None or len(json.dumps(whole, default=str).encode()) > MAX_ANSWER_BYTES:
        return CallAnswer(result=body)  # as the model would read it, cut
    return CallAnswer(result=whole)
