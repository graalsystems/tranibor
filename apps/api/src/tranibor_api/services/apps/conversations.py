# SPDX-License-Identifier: Apache-2.0
"""A person of an app talks to the partner's assistant (S112-46, ADR 0391, ADR 0392).

**A person with no role.** The discussion is opened in the customer's project and nowhere else: no personal
space, and no right is lent. It takes the assistant the block names, at the version the installation pins.
Its session holds `app_installation_id` and `app_digest`; the turns of one go through this module only.

**A closed list of tools** (`app_toolset`), whoever asks and whatever the agent version grants:

- `knowledge_search`, `knowledge_get`, `knowledge_list`: the active knowledge bases the customer's project
  owns, neither restricted, nor limited to groups, nor hidden from Ask;
- the reads the agent version grants of the connectors **reserved to this customer's project**, on the
  connector's own identity. No write, no proposal;
- `app_list_blocks`: the screens and blocks the person's role opens, with the link of each screen;
- `app_read_block`: what one of those blocks shows, as the screen shows it;
- `app_show_card`: puts a card of those blocks under the answer;
- `web_search` (and `web_fetch`), only when the agent version names it and the policy lets it through.

No memory, no task, no launch, no reader of the platform, no file, no skill, no mention, and nothing of the
organisation. The assistant starts nothing and decides nothing: a choice is taken on the card, by the route a
screen takes.

**What is kept.** The words shown are in the session's `context`, apart from the history the model is sent.
A card is kept as a reference and read again at every reading: never as the assistant wrote it.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

from jinja2 import TemplateError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType
from tranibor_core import utcnow
from tranibor_core.agent_catalogue import without_context
from tranibor_core.instructions import render_conversation_instructions
from tranibor_core.plugins import app_cards
from tranibor_core.prompt_loop import LoopTool

from ...app_sessions import AppContext, in_project
from ...audit import record as audit
from ...db.models import (
    AgentSessionRecord,
    AppGrant,
    AppInstallation,
    KnowledgeBase,
    Organization,
    Project,
)
from ...db.session import after_commit
from ...errors import ApiError, conflict, not_found
from ...logging import get_logger
from .. import confidential, turn_drain
from ..agent_sessions import ConversationTerms, open_session, session_tools
from ..assistant_conversations import assistant_caps, terms_of_app
from ..budgets import DEFAULT_FLOOR_USD
from ..conversation_extras import ConversationExtras
from ..conversation_installation import apply_installation
from ..conversation_instructions import config_values
from ..conversation_knowledge import KNOWLEDGE_TOOLS, serve, tools_for, with_citation_rule
from ..conversation_toolset import TurnToolset
from ..conversation_turns import LEASE_S, refuse_if_not_allowed, retention_until
from ..conversation_web import offered as offered_web
from ..conversations import (
    DEFAULT_CONVERSATION_USD,
    DEFAULT_IDLE_CLOSE_MINUTES,
    conversation_cap,
    converse,
)
from ..events import persist_event
from . import cards

log = get_logger("tranibor.apps.conversation")

#: Where a session's `context` keeps what the app shows of the discussion.
KEY = "app"
#: The cards one answer may show.
MOST_CARDS = 20

NOTE = (
    "You answer a person who uses an application on their phone, about their own business only. Read the "
    "application's blocks before you say anything about its work items, and show the cards you speak of with "
    "`app_show_card`. You decide nothing and you start nothing: the person presses the button of a card, or "
    "opens a screen. Link only to the application's screens, with the links `app_list_blocks` gives."
)


@dataclass
class AppTurn:
    """The turn this task is taking for a person of an app: what `converse` and the toolset ask."""

    ctx: AppContext
    #: the cards to show under the answer: {screen, block, item}
    shown: list[dict[str, str]] = field(default_factory=list)


TURN: ContextVar[AppTurn | None] = ContextVar("app_turn", default=None)

#: The turns running in this process (a strong reference each, until it ends).
_RUNNING: set[asyncio.Future[None]] = set()


@asynccontextmanager
async def settlement_session() -> AsyncIterator[AsyncSession]:
    """Where the spend of an app's turn is booked once its request is gone: behind the same wall."""
    turn = TURN.get()
    assert turn is not None
    async with in_project(turn.ctx) as session:
        yield session


# -- opening, reading, sending ----------------------------------------------------------------------------


def _unavailable(why: str) -> ApiError:
    return ApiError(409, "Assistant unavailable", why, extra={"code": "assistant_unavailable"})


async def open_app_conversation(
    session: AsyncSession, ctx: AppContext, screen_id: str, block_id: str
) -> AgentSessionRecord:
    """A discussion with the assistant of a `conversation` block the person's role opens. No model call. One
    nothing was said in yet is given back rather than doubled: opening the screen again leaves no row."""
    found = await cards.reading(ctx, session)
    block = cards.block_of(found, screen_id, block_id)
    if block["type"] != "conversation":
        raise not_found("Block", block_id)
    installation = ctx.installation
    name = str(block["assistant"])
    terms = await terms_of_app(session, installation, name)
    if terms.status != "ready" or terms.document is None:
        raise _unavailable(f"the assistant of this app is {terms.status}")
    if (silent := await _silent(session, ctx, name, screen_id, block_id)) is not None:
        return silent
    organisation = await session.get(Organization, installation.org_id)
    assert organisation is not None
    record = await open_session(
        session,
        ctx.principal,
        organisation,
        str(terms.document["agent"]),
        ctx.project,
        max_usd=None,
        conversation=ConversationTerms(
            max_usd=terms.caps.get("per_conversation_usd", DEFAULT_CONVERSATION_USD),
            idle_close_minutes=terms.policy.get("idle_close_minutes", DEFAULT_IDLE_CLOSE_MINUTES),
            context={KEY: {"assistant": name, "screen": screen_id, "block": block_id, "said": []}},
            max_turns=terms.policy.get("max_turns"),
            retention_days=terms.policy.get("retention_days"),
            scope_kind="project",
            scope_ref=ctx.project_id,
            platform_only=True,
        ),
    )
    record.app_installation_id = installation.id
    record.app_digest = installation.plugin_digest
    # A title of its own: no word of the person's ever makes one.
    record.title = str((terms.document.get("metadata") or {}).get("display_name") or name)[:200]
    _render(record, terms.document)
    record.retention_until = retention_until(record, utcnow())
    await audit(
        session,
        ctx.principal,
        "conversation.create",
        org_id=record.org_id,
        target_type="conversation",
        target_id=record.id,
        app_installation=installation.id,
    )
    await session.flush()
    return record


async def _silent(
    session: AsyncSession, ctx: AppContext, assistant: str, screen_id: str, block_id: str
) -> AgentSessionRecord | None:
    """The person's last discussion here, when it is this block's, of the version installed, still open, and
    without a word."""
    last = (
        await session.execute(
            select(AgentSessionRecord)
            .where(
                AgentSessionRecord.kind == "conversation",
                AgentSessionRecord.app_installation_id == ctx.installation.id,
                AgentSessionRecord.user_id == ctx.principal.user_id,
            )
            .order_by(AgentSessionRecord.created_at.desc(), AgentSessionRecord.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if (
        last is None
        or last.status not in ("open", "idle")
        or last.app_digest != ctx.installation.plugin_digest
    ):
        return None
    unsaid = {"assistant": assistant, "screen": screen_id, "block": block_id, "said": []}
    return last if _kept(last) == unsaid else None


def _render(record: AgentSessionRecord, document: Mapping[str, Any]) -> None:
    """The agent's instructions with the assistant's defaults; a person of an app has no preferences."""
    messages = list(record.messages or [])
    if not messages or messages[0].get("role") != "system":
        return
    try:
        rendered = render_conversation_instructions(
            without_context(str(messages[0]["content"])),
            config=config_values(dict(document), {}),
            preferences={},
        )
    except (TemplateError, TypeError, ValueError) as error:
        raise _unavailable(f"its instructions do not render ({type(error).__name__})") from error
    record.messages = [{**messages[0], "content": rendered}, *messages[1:]]


async def _own(
    session: AsyncSession, ctx: AppContext, conversation_id: str, *, lock: bool = False
) -> AgentSessionRecord:
    """The person's own discussion of this installation; the same 404 for any other."""
    query = select(AgentSessionRecord).where(
        AgentSessionRecord.id == conversation_id,
        AgentSessionRecord.kind == "conversation",
        AgentSessionRecord.app_installation_id == ctx.installation.id,
        AgentSessionRecord.project_id == ctx.project_id,
        AgentSessionRecord.user_id == ctx.principal.user_id,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    record = (await session.execute(query)).scalar_one_or_none()
    if record is None:
        raise not_found("Conversation", conversation_id)
    return record


def _kept(record: AgentSessionRecord) -> dict[str, Any]:
    return dict((record.context or {}).get(KEY) or {})


def _keep(record: AgentSessionRecord, kept: dict[str, Any]) -> None:
    record.context = {**(record.context or {}), KEY: kept}


def _answering(kept: Mapping[str, Any]) -> bool:
    since = kept.get("answering_until")
    return since is not None and since > utcnow().isoformat()


async def read(session: AsyncSession, ctx: AppContext, conversation_id: str) -> dict[str, Any]:
    """The contract's `AppConversation`: every card read again, one that is no longer shown is left out."""
    record = await _own(session, ctx, conversation_id)
    kept = _kept(record)
    found: cards.Reading | None = None
    messages = []
    for said in kept.get("said") or []:
        message: dict[str, Any] = {"role": said["role"], "text": said["text"], "at": said["at"]}
        drawn = []
        for reference in said.get("cards") or []:
            found = found or await cards.reading(ctx, session)
            try:
                card = await cards.read_card(
                    found, reference["screen"], reference["block"], reference["item"]
                )
            except ApiError as gone:
                if gone.status_code != 404:
                    raise
                continue
            drawn.append({"screen": reference["screen"], "block": reference["block"], "card": card.card})
        if drawn:
            message["cards"] = drawn
        messages.append(message)
    return {"id": record.id, "answering": _answering(kept), "messages": messages}


async def _refuse_if_spent(session: AsyncSession, record: AgentSessionRecord) -> None:
    """What a turn would be refused for, said to the person now and not found out after the 202."""
    left = {"conversation": conversation_cap(record) - record.cost_usd}
    left.update(await assistant_caps(session, record))
    for cap, value in left.items():
        if value < DEFAULT_FLOOR_USD:
            raise ApiError(
                409,
                "Budget exhausted",
                "what this discussion may spend is spent",
                extra={"code": "budget_exhausted", "cap": cap.removeprefix("assistant_")},
            )


async def send(session: AsyncSession, ctx: AppContext, conversation_id: str, text: str) -> None:
    """Keeps the person's message and starts the turn once the request's transaction commits."""
    turn_drain.refuse_if_draining()
    record = await _own(session, ctx, conversation_id, lock=True)
    if record.status not in ("open", "idle"):
        raise conflict("this discussion is over", extra={"code": "conversation_closed"})
    await apply_installation(session, record)
    kept = _kept(record)
    if _answering(kept):
        raise conflict("an answer is being written", extra={"code": "turn_running"})
    refuse_if_not_allowed(record)
    await _refuse_if_spent(session, record)
    now = utcnow()
    kept["said"] = [*(kept.get("said") or []), {"role": "person", "text": text, "at": now.isoformat()}]
    kept["answering_until"] = (now + timedelta(seconds=LEASE_S)).isoformat()
    _keep(record, kept)
    await session.flush()

    async def start() -> None:
        task = asyncio.ensure_future(_answer(ctx, conversation_id, text))
        _RUNNING.add(task)
        task.add_done_callback(_RUNNING.discard)

    after_commit(session, start)


# -- the turn ---------------------------------------------------------------------------------------------


async def _still_theirs(session: AsyncSession, ctx: AppContext) -> AppContext | None:
    """`ctx` with its installation and project read again, or None: the grant ended or the app is
    suspended since the message was sent."""
    installation = await session.get(AppInstallation, ctx.installation.id, populate_existing=True)
    project = await session.get(Project, ctx.project_id)
    granted = (
        await session.execute(
            select(AppGrant.id)
            .where(
                AppGrant.installation_id == ctx.installation.id,
                AppGrant.user_id == ctx.principal.user_id,
                AppGrant.ended_at.is_(None),
            )
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).first()
    if installation is None or project is None or granted is None or installation.suspended_at is not None:
        return None
    return replace(ctx, installation=installation, project=project)


async def _answer(ctx: AppContext, conversation_id: str, text: str) -> None:
    """One turn, off the request: each session through `in_project`. Ends by saying on the project's stream
    that the discussion changed, with its id and no word of it."""
    turn = AppTurn(ctx)
    TURN.set(turn)  # this task's own context: nothing to reset
    said: str | None = None
    try:
        async with in_project(ctx) as session:
            live = await _still_theirs(session, ctx)
            if live is not None:
                turn.ctx = live
                record = await _own(session, live, conversation_id)
                response = await converse(session, record, text)
                if response.status == "completed":
                    said = response.output_text
                else:
                    code = response.error.code if response.error else None
                    log.warning("apps.conversation.no_answer", session_id=conversation_id, code=code)
    except ApiError as refused:
        log.warning(
            "apps.conversation.refused", session_id=conversation_id, code=(refused.extra or {}).get("code")
        )
    except Exception as failure:  # the person reads that no answer came
        log.error("apps.conversation.failed", session_id=conversation_id, error=type(failure).__name__)
    try:
        await _finish(ctx, turn.shown if said else [], conversation_id, said)
    except Exception as failure:  # the lease lapses by itself
        log.error("apps.conversation.not_kept", session_id=conversation_id, error=type(failure).__name__)


async def _finish(
    ctx: AppContext, shown: list[dict[str, str]], conversation_id: str, said: str | None
) -> None:
    async with in_project(ctx) as session:
        record = await _own(session, ctx, conversation_id, lock=True)
        kept = _kept(record)
        kept.pop("answering_until", None)
        if said:
            message: dict[str, Any] = {"role": "assistant", "text": said, "at": utcnow().isoformat()}
            if shown:
                message["cards"] = shown
            kept["said"] = [*(kept.get("said") or []), message]
        _keep(record, kept)
    # A second transaction: who reads again on the signal finds what was committed above.
    async with in_project(ctx) as session:
        await persist_event(
            session,
            EventType.CONVERSATION_ANSWERED,
            project_id=ctx.project_id,
            subject=conversation_id,
            conversation_id=conversation_id,
        )


# -- the tools --------------------------------------------------------------------------------------------

_SCREEN_BLOCK = {
    "screen": {"type": "string", "description": "A screen's id."},
    "block": {"type": "string", "description": "A block's id on that screen."},
}


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> LoopTool:
    parameters = {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
    return LoopTool(name, description, parameters)


APP_TOOLS = {
    tool.name: tool
    for tool in (
        _tool(
            "app_list_blocks",
            "The screens and blocks this person opens in the application, with each screen's link. A block "
            "of type `start` begins a piece of work: give its link, the person starts it.",
            {},
            [],
        ),
        _tool(
            "app_read_block",
            "What one block shows now: its cards, or its total. `cursor` asks the next cards.",
            {**_SCREEN_BLOCK, "cursor": {"type": "string"}},
            ["screen", "block"],
        ),
        _tool(
            "app_show_card",
            "Shows one card of a block under your answer, with its buttons. The person presses them.",
            {**_SCREEN_BLOCK, "item": {"type": "string", "description": "The card's `item`."}},
            ["screen", "block", "item"],
        ),
    )
}


def _link(ctx: AppContext, screen_id: str) -> str:
    return f"/a/{ctx.org_slug}/{ctx.app}/s/{screen_id}"


@dataclass
class AppExtras(ConversationExtras):
    """The tools of an app's turn that are not a connector's."""

    turn: AppTurn | None = None

    @property
    def loop_tools(self) -> list[LoopTool]:
        return tools_for(self.knowledge) + list(APP_TOOLS.values()) + list(self.web.values())

    def serves(self, name: str) -> bool:
        return (bool(self.knowledge) and name in KNOWLEDGE_TOOLS) or name in APP_TOOLS or name in self.web

    async def call(self, session: AsyncSession, name: str, arguments: dict[str, Any]) -> str:
        if name in KNOWLEDGE_TOOLS:
            return await serve(session, self.knowledge, name, arguments)
        assert self.turn is not None
        try:
            return await _app_call(session, self.turn, name, arguments)
        except ApiError as refused:
            return json.dumps({"error": refused.detail or refused.title})


async def _app_call(session: AsyncSession, turn: AppTurn, name: str, arguments: Mapping[str, Any]) -> str:
    found = await cards.reading(turn.ctx, session)
    screen_id = str(arguments.get("screen") or "")
    block_id = str(arguments.get("block") or "")
    if name == "app_list_blocks":
        screens = [
            {
                "screen": screen["id"],
                "title": found.words(screen["title"]),
                "link": _link(turn.ctx, screen["id"]),
                "blocks": [
                    {
                        "block": block["id"],
                        "type": block["type"],
                        "title": found.words(str(block.get("title") or "")),
                    }
                    for block in screen["blocks"]
                    if block["type"] != "conversation"
                ],
            }
            for screen in app_cards.screens_of(found.app, turn.ctx.role)
        ]
        return json.dumps(screens, ensure_ascii=False)
    if name == "app_read_block":
        block = cards.block_of(found, screen_id, block_id)
        if block["type"] == "conversation":
            raise not_found("Block", block_id)
        cursor = str(arguments.get("cursor") or "") or None
        drawn = await cards.read_block(found, screen_id, block, cursor=cursor)
        for card in drawn.get("cards") or []:
            card["choices"] = [choice["label"] for choice in card.get("choices") or []]
            for held in ("seen", "request_id", "photos"):
                card.pop(held, None)
        return json.dumps(drawn, ensure_ascii=False, default=str)
    item_id = str(arguments.get("item") or "")
    await cards.read_card(found, screen_id, block_id, item_id)  # 404 for what the block does not show
    reference = {"screen": screen_id, "block": block_id, "item": item_id}
    if reference not in turn.shown and len(turn.shown) < MOST_CARDS:
        turn.shown.append(reference)
    return "shown under your answer"


async def _project_bases(session: AsyncSession, project: Project) -> list[KnowledgeBase]:
    found = await session.execute(
        select(KnowledgeBase)
        .where(
            KnowledgeBase.org_id == project.org_id,
            KnowledgeBase.owner_project == project.slug,
            KnowledgeBase.status == "active",
            KnowledgeBase.restricted.is_(False),
            KnowledgeBase.scope != "groups",
            KnowledgeBase.hidden_from_ask.is_(False),
            KnowledgeBase.installation_id.is_(None),
            KnowledgeBase.serving_mode.in_(("index", "files")),
        )
        .order_by(KnowledgeBase.slug)
    )
    return list(found.scalars())


async def app_toolset(
    session: AsyncSession,
    record: AgentSessionRecord,
    spec: Any,
    project: Project,
    messages: list[dict[str, Any]],
) -> TurnToolset:
    """The closed list of the module's description. Outside a turn of this module, nothing."""
    turn = TURN.get()
    if turn is None or record.app_installation_id != turn.ctx.installation.id:
        return TurnToolset({}, ConversationExtras(record), {})
    extras = AppExtras(record, knowledge=await _project_bases(session, project), turn=turn)
    extras.web = await offered_web(session, record, spec, project)
    reads = await session_tools(session, spec, project, frozenset())
    tools = {
        name: tool
        for name, tool in reads.items()
        if tool.connector.exclusive_project_id == project.id
        and not tool.needs_approval
        and not extras.serves(name)
    }
    if extras.knowledge:
        with_citation_rule(messages)
    if messages and messages[0].get("role") == "system":
        messages[0] = {**messages[0], "content": f"{messages[0].get('content') or ''}\n\n{NOTE}"}
    else:
        messages.insert(0, {"role": "system", "content": NOTE})
    return TurnToolset(tools, extras, {})


__all__ = ["TURN", "app_toolset", "open_app_conversation", "read", "send", "settlement_session"]
