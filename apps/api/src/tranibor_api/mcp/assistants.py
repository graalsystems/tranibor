# SPDX-License-Identifier: Apache-2.0
"""The MCP door talks to assistants (S63-11, ADR 0139; spec A6).

Two doors, one service:
- `/mcp` announces `list_assistants`, `ask_assistant` and `get_conversation` when the caller is in the
  audience of at least one ready installation;
- `/mcp/assistants/{org}:{installation}` is one installation as its own connector: `ask`,
  `get_conversation`, and the manifest's `surfaces.mcp.prompts` as MCP prompts.

A conversation opened here is the `/me/conversations` object of S63-04, in the caller's personal space
(`open_conversation`): `mcp:read` is enough to converse, and no tool decides (ADR 0030) -- a proposal is
confirmed in the console, which the answer links to.

A turn that outlasts `mcp_assistant_wait_s` answers `working`. The turn runs as an asyncio task of its own,
with its own session, so it survives the request; `get_conversation` reads it back from that task, from the
outcome it left, or -- for a turn another process runs -- from the journal (`turn.started` without its
`turn.ended`, younger than a turn key's life).

The audience test is the console's: `assistant_access.holds(principal, Permission.ASSISTANT_USE, org, row)`,
the organisation membership and one of the installation's `audience_groups`; an empty audience holds nobody.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from tranibor_core import utcnow
from tranibor_core.domain import aware

from ..config import get_settings
from ..db.models import (
    AgentSessionEvent,
    AgentSessionRecord,
    AssistantInstallation,
    Organization,
)
from ..db.session import name_the_user, release_connection, session_scope
from ..errors import ApiError
from ..logging import get_logger
from ..rbac import Permission
from ..services import assistants as installations
from ..services.assistant_access import holds
from ..services.conversation_origin import bound_project_id, origin_of, writes_allowed
from ..services.conversation_scope import (
    ORGANISATION,
    in_project,
    resolve_scope,
    scope_filter,
    scope_from_about,
    with_scope_names,
    within_project,
)
from ..services.conversation_signals import pending_actions_of, signals_of
from ..services.conversations import TURN_KEY_TTL_S, converse, open_conversation
from ..services.usage_activity import person_door, state_door

if TYPE_CHECKING:
    from .tools import Context, Tool

log = get_logger(__name__)

WORKING = "working"
COMPLETED = "completed"
FAILED = "failed"
#: Outcomes kept in memory for `get_conversation` (a turn's failure is not in the transcript).
_KEPT_OUTCOMES = 256
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass(frozen=True, slots=True)
class Door:
    """An installation the caller may talk to, with its organisation's slug."""

    installation: AssistantInstallation
    org: str

    @property
    def reference(self) -> str:
        return f"{self.org}:{self.installation.slug}"


async def reachable(ctx: Context) -> list[Door]:
    """The ready installations whose audience holds the caller, in the organisations they belong to."""
    principal = ctx.caller.principal
    if not principal.org_roles:
        return []
    rows = await ctx.session.execute(
        select(AssistantInstallation, Organization.slug)
        .join(Organization, Organization.id == AssistantInstallation.org_id)
        .where(
            Organization.slug.in_(sorted(principal.org_roles)),
            AssistantInstallation.status == installations.READY,
        )
        .order_by(Organization.slug, AssistantInstallation.slug)
    )
    return [Door(row, org) for row, org in rows.all() if holds(principal, Permission.ASSISTANT_USE, org, row)]


async def door_of(ctx: Context, reference: str) -> Door | None:
    """`org:slug` -- or a bare slug when it is unambiguous -- among the installations the caller may use."""
    found = await reachable(ctx)
    exact = [d for d in found if d.reference == reference]
    if exact:
        return exact[0]
    bare = [d for d in found if d.installation.slug == reference]
    return bare[0] if len(bare) == 1 else None


async def resolve_connector(ctx: Context, reference: str) -> Door | None:
    """The installation behind `/mcp/assistants/{org}:{installation}`; `None` outside its audience."""
    org, _, slug = reference.partition(":")
    return next((d for d in await reachable(ctx) if d.org == org and d.installation.slug == slug), None)


# -- the answer ------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Outcome:
    status: str
    text: str


#: A live turn per conversation, and the last outcome of those that ended (this process only).
_TURNS: dict[str, asyncio.Task[Outcome]] = {}
_OUTCOMES: dict[str, Outcome] = {}


def _answer(
    conversation_id: str,
    status: str,
    text: str,
    pending: list[dict[str, Any]] | None = None,
    signals: tuple[list[dict[str, Any]], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """The door's answer. `citations` are what the knowledge tools returned in the turn, `pending_actions`
    the proposals of the inline writes, `missing_accounts` the `account_not_connected` of the turn's tools."""
    citations, accounts = signals or ([], [])
    return {
        "conversation_id": conversation_id,
        "status": status,
        "text": text,
        "citations": citations,
        "pending_actions": pending or [],
        "missing_accounts": accounts,
    }


def _spoken(answer: dict[str, Any]) -> str:
    if answer["status"] == WORKING:
        return (
            "The assistant is still working on this turn. Call get_conversation with "
            f"conversation_id `{answer['conversation_id']}` again in a few seconds to read its answer."
        )
    text = str(answer["text"])
    for action in answer["pending_actions"]:
        text += f"\nTo confirm: {action.get('title') or action['summary']} ({action['confirm_url']})"
    for account in answer["missing_accounts"]:
        text += f"\nConnect your {account['need']} account first: {account['connect_url']}"
    return text


async def _run_turn(org: str, user_id: str, conversation_id: str, message: str, door: str | None) -> Outcome:
    """One turn, in a session of its own scoped like the caller's request (their organisation and them), which
    came through `door`."""
    try:
        async with session_scope(orgs=[org]) as session:
            await name_the_user(session, user_id)
            state_door(session, user_id, door)
            record = await session.get(AgentSessionRecord, conversation_id)
            if record is None:
                return Outcome(FAILED, "the conversation no longer exists")
            answer = await converse(session, record, message)
        if answer.status == "failed":
            return Outcome(FAILED, answer.error.message if answer.error else "the turn failed")
        return Outcome(COMPLETED, answer.output_text)
    except ApiError as refused:
        return Outcome(FAILED, refused.detail or refused.title)
    except Exception as failure:
        log.warning("mcp.assistant_turn_failed", conversation=conversation_id, error=type(failure).__name__)
        return Outcome(FAILED, "the turn failed")


def _start(
    org: str, user_id: str, conversation_id: str, message: str, door: str | None
) -> asyncio.Task[Outcome]:
    task = asyncio.create_task(_run_turn(org, user_id, conversation_id, message, door))
    _TURNS[conversation_id] = task

    def finished(done: asyncio.Task[Outcome]) -> None:
        if _TURNS.get(conversation_id) is done:
            del _TURNS[conversation_id]
        _OUTCOMES[conversation_id] = done.result() if not done.cancelled() else Outcome(FAILED, "cancelled")
        while len(_OUTCOMES) > _KEPT_OUTCOMES:
            del _OUTCOMES[next(iter(_OUTCOMES))]

    task.add_done_callback(finished)
    return task


async def _owned(
    ctx: Context, conversation_id: object, door: Door | None, *, continuing: bool = False
) -> AgentSessionRecord:
    from .tools import ToolRefused

    record = (
        await ctx.session.get(AgentSessionRecord, conversation_id)
        if isinstance(conversation_id, str)
        else None
    )
    if (
        record is None
        or record.kind != "conversation"
        or record.user_id != ctx.caller.principal.user_id
        or record.installation_id is None
        or (door is not None and record.installation_id != door.installation.id)
    ):
        raise ToolRefused(f"conversation `{conversation_id}` not found")
    if not _within_token(ctx, record, continuing=continuing):
        # Not found, as for a conversation of someone else: a token never reaches a discussion that was not
        # opened under the same or a tighter restriction (no escalation through a console discussion, an
        # unbound token's, or another project's).
        raise ToolRefused(f"conversation `{conversation_id}` not found")
    ctx.target_org_id = record.org_id
    return record


def _within_token(ctx: Context, record: AgentSessionRecord, *, continuing: bool) -> bool:
    """Whether the discussion's stored origin is at least as narrow as the caller's token (S63-48). A
    read-only token may still READ a discussion (its pending proposals are confirmed in the console), but may
    not CONTINUE one opened with write: that turn would offer proposals the token's scopes do not give."""
    bound = ctx.caller.bound_project
    if bound is not None and bound_project_id(record) != bound.id:
        return False
    return not (continuing and "mcp:write" not in ctx.caller.scopes and writes_allowed(record))


async def _turn_in_flight(ctx: Context, record: AgentSessionRecord) -> bool:
    """A turn another process runs: started, not ended, and young enough for its key to be alive."""
    events = (
        await ctx.session.execute(
            select(AgentSessionEvent.type, AgentSessionEvent.ts).where(
                AgentSessionEvent.session_id == record.id,
                AgentSessionEvent.type.in_(["turn.started", "turn.ended"]),
            )
        )
    ).all()
    started = [ts for type_, ts in events if type_ == "turn.started"]
    ended = [1 for type_, _ in events if type_ == "turn.ended"]
    if len(started) <= len(ended):
        return False
    return utcnow() - aware(max(started)) < timedelta(seconds=TURN_KEY_TTL_S)  # type: ignore[operator]


def _last_answer(record: AgentSessionRecord) -> str | None:
    """What the assistant said last, when it said it after the last thing the person said."""
    for message in reversed(record.messages or []):
        if message.get("role") == "assistant" and message.get("content"):
            return str(message["content"])
        if message.get("role") == "user":
            return None
    return None


async def _pending(ctx: Context, conversation_id: str) -> list[dict[str, Any]]:
    """The writes the assistant proposed and the person has not decided (shared with the REST turn)."""
    return await pending_actions_of(ctx.session, conversation_id)


async def _read(ctx: Context, record: AgentSessionRecord) -> dict[str, Any]:
    pending = await _pending(ctx, record.id)
    signals = await signals_of(ctx.session, record.id)
    if (task := _TURNS.get(record.id)) is not None and not task.done():
        return _answer(record.id, WORKING, "", pending, signals)
    if (kept := _OUTCOMES.get(record.id)) is not None:
        return _answer(record.id, kept.status, kept.text, pending, signals)
    if await _turn_in_flight(ctx, record):
        return _answer(record.id, WORKING, "", pending, signals)
    said = _last_answer(record)
    if said is None and record.turns:
        return _answer(record.id, FAILED, "the last turn left no answer", pending, signals)
    return _answer(record.id, COMPLETED, said or "", pending, signals)


# -- tools -----------------------------------------------------------------------------------------------

ABOUT_DESCRIPTION = (
    "What a NEW discussion is about: a work item's key (`REC-12`, or `org:REC-12` when the key exists in two "
    "of your organisations) or a project as `org:project`. Only what "
    "you may read can be named; a token bound to a project can name that project and its work items only. "
    "Ignored when `conversation_id` continues an existing one."
)
ASK_DESCRIPTION = (
    "Send a message to the assistant and read its answer. Without conversation_id a conversation is opened "
    "in your personal space; with one, the conversation goes on. The result carries `status`: when it is "
    "`working` the turn is not finished: call get_conversation with the same conversation_id again until "
    "the status is `completed`. `pending_actions` are proposals the assistant made: you confirm them in the "
    "console through `confirm_url`, never here. `missing_accounts` are accounts to connect first."
)
LIST_DESCRIPTION = (
    "List YOUR discussions with assistants, newest first: title, what each is about, last activity and the "
    "console link. Yours only, and for a token bound to a project, those about that project. Read one back "
    "with get_conversation."
)
LISTED_MAX = 50
GET_DESCRIPTION = (
    "Read the state of a conversation with an assistant: `working` while a turn runs (call again in a few "
    "seconds), `completed` with the assistant's last answer, or `failed`."
)


async def _ask(ctx: Context, door: Door, arguments: dict[str, Any]) -> tuple[str, Any]:
    from .tools import ToolRefused

    message = arguments.get("message")
    if not isinstance(message, str) or not message.strip():
        raise ToolRefused("argument `message` missing: what to say to the assistant")
    principal = ctx.caller.principal
    ctx.target_org_id = door.installation.org_id
    if arguments.get("conversation_id") is not None:
        record = await _owned(ctx, arguments["conversation_id"], door, continuing=True)
        live = _TURNS.get(record.id)
        if live is not None and not live.done():
            raise ToolRefused(
                f"a turn is still working in `{record.id}`: call get_conversation until it is completed"
            )
        _OUTCOMES.pop(record.id, None)
    else:
        manifest = await installations.manifest(ctx.session, door.installation)
        organisation = await ctx.session.get(Organization, door.installation.org_id)
        if manifest is None or organisation is None:
            raise ToolRefused(f"assistant `{door.reference}` is not available")
        context = arguments.get("context")
        try:
            scope = await _scope_of(ctx, organisation, arguments.get("about"))
            record = await open_conversation(
                ctx.session,
                principal,
                organisation,
                str(manifest["agent"]),
                context=context if isinstance(context, dict) else None,
                installation_id=door.installation.id,
                scope=scope,
            )
        except ApiError as refused:
            raise ToolRefused(refused.detail or refused.title) from refused
        # The discussion keeps what this token was: the project it is bound to, and whether it may write.
        record.origin = origin_of(
            ctx.caller.bound_project.id if ctx.caller.bound_project else None, ctx.caller.scopes
        )
    conversation_id = record.id
    # The turn reads the conversation from a session of its own: what this request wrote is committed first.
    await release_connection(ctx.session)
    came_through = person_door(ctx.session, principal.user_id)
    task = _start(door.org, principal.user_id, conversation_id, message, came_through)
    await asyncio.wait({task}, timeout=get_settings().mcp_assistant_wait_s)
    outcome = task.result() if task.done() else None
    pending = await _pending(ctx, conversation_id)
    signals = await signals_of(ctx.session, conversation_id)
    answer = (
        _answer(conversation_id, outcome.status, outcome.text, pending, signals)
        if outcome is not None
        else _answer(conversation_id, WORKING, "", pending, signals)
    )
    return _spoken(answer), answer


async def _scope_of(ctx: Context, organisation: Organization, about: object) -> tuple[str, str | None]:
    """`(scope_kind, scope_ref)` of a new discussion: `about` read as the person's rights read it (404 for
    what they cannot read), and never outside the project a bound token is bound to. A bound token that
    says nothing is about its project, in the organisation that holds it."""
    from .tools import ToolRefused

    bound = ctx.caller.bound_project
    if about is None:
        if bound is not None and bound.org_id == organisation.id:
            return "project", bound.id
        return ORGANISATION, None
    if not isinstance(about, str):
        raise ToolRefused("argument `about` is a work item's key (REC-12) or `org:project`")
    kind, ref = await resolve_scope(ctx.session, ctx.caller.principal, organisation, scope_from_about(about))
    if bound is not None and not await within_project(ctx.session, kind, ref, bound.id):
        # Not found, as for a person who cannot read it: nothing outside the token's project is revealed.
        raise ToolRefused(f"nothing found for `about` `{about}`")
    return kind, ref


async def _get(ctx: Context, door: Door | None, arguments: dict[str, Any]) -> tuple[str, Any]:
    record = await _owned(ctx, arguments.get("conversation_id"), door)
    answer = await _read(ctx, record)
    return _spoken(answer), answer


async def _discussions(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    """The caller's own discussions (`list_discussions`): never another person's, and for a token bound to a
    project only those about it. `q` is a text in the title; `about` is read as `ask_assistant` reads it."""
    from .tools import ToolRefused, _like

    principal = ctx.caller.principal
    wanted = [
        AgentSessionRecord.kind == "conversation",
        AgentSessionRecord.user_id == principal.user_id,
        AgentSessionRecord.installation_id.is_not(None),
        AgentSessionRecord.org_id.in_(
            select(Organization.id).where(Organization.slug.in_(sorted(principal.org_roles)))
        ),
    ]
    bound = ctx.caller.bound_project
    if bound is not None:
        wanted.append(in_project(bound.id))
    q = arguments.get("q")
    if q is not None:
        if not isinstance(q, str):
            raise ToolRefused("argument `q` is a text")
        if q.strip():
            wanted.append(AgentSessionRecord.title.ilike(_like(q.strip()), escape="\\"))
    about = arguments.get("about")
    if about is not None:
        if not isinstance(about, str):
            raise ToolRefused("argument `about` is a work item's key (REC-12) or `org:project`")
        try:
            scope = scope_from_about(about)
            wanted.append(AgentSessionRecord.scope_kind == scope.kind)
            wanted.append(await scope_filter(ctx.session, principal, scope.kind, str(scope.ref)))
        except ApiError as refused:
            raise ToolRefused(refused.detail or refused.title) from refused
    last = func.coalesce(AgentSessionRecord.last_activity_at, AgentSessionRecord.created_at)
    rows = (
        (
            await ctx.session.execute(
                select(AgentSessionRecord)
                .where(*wanted)
                .order_by(last.desc(), AgentSessionRecord.id)
                .limit(LISTED_MAX)
            )
        )
        .scalars()
        .all()
    )
    names = await with_scope_names(ctx.session, principal, list(rows))
    base = ctx.console.rstrip("/")
    items: list[dict[str, Any]] = [
        {
            "conversation_id": r.id,
            "title": r.title or "",
            "about": {"kind": r.scope_kind, "name": names.get(r.id)},
            "last_activity_at": (aware(r.last_activity_at or r.created_at) or utcnow()).isoformat(),
            "url": f"{base}/ask/{r.id}",  # the discussion's canonical page (S63-94)
        }
        for r in rows
    ]
    lines = [
        f"- {i['conversation_id']}: {i['title'] or '(untitled)'}"
        + (f" -- about {i['about']['name']}" if i["about"]["name"] else "")
        + f" ({i['last_activity_at']}) {i['url']}"
        for i in items
    ]
    return "Your discussions:\n" + "\n".join(lines or ["(none)"]), {"discussions": items}


def _conversation_schema() -> dict[str, Any]:
    return {"conversation_id": {"type": "string", "description": "The conversation, as `ask` answered it."}}


def _tool(name: str, title: str, description: str, schema: dict[str, Any], run: Any) -> Tool:
    from .tools import Tool

    return Tool(name, title, description, schema, False, run)


async def assistant_tools(ctx: Context) -> list[Tool]:
    """The assistants' tools of this context: those of the connector's installation, or the door's three."""
    if ctx.assistant is not None:
        pinned = ctx.assistant

        async def ask(c: Context, a: dict[str, Any]) -> tuple[str, Any]:
            return await _ask(c, pinned, a)

        async def get(c: Context, a: dict[str, Any]) -> tuple[str, Any]:
            return await _get(c, pinned, a)

        return [
            _tool(
                "ask",
                "Ask the assistant",
                ASK_DESCRIPTION,
                _object(
                    {
                        "message": {"type": "string", "minLength": 1},
                        "conversation_id": {
                            "type": "string",
                            "description": "Continue this conversation instead of opening one.",
                        },
                        "context": {"type": "object", "description": "What the screen or the tool knows."},
                        "about": {
                            "type": "string",
                            "description": ABOUT_DESCRIPTION,
                        },
                    },
                    ["message"],
                ),
                ask,
            ),
            _tool(
                "get_conversation",
                "Read a conversation",
                GET_DESCRIPTION,
                _object(_conversation_schema(), ["conversation_id"]),
                get,
            ),
        ]
    found = await reachable(ctx)
    if not found:
        return []

    async def list_(c: Context, _a: dict[str, Any]) -> tuple[str, Any]:
        return await _list(c, found)

    async def ask_any(c: Context, a: dict[str, Any]) -> tuple[str, Any]:
        from .tools import ToolRefused

        reference = a.get("assistant")
        if reference is None and a.get("conversation_id") is not None:
            # A discussion already belongs to an assistant: its door, if it is still open to the person.
            record = await _owned(c, a["conversation_id"], None, continuing=True)
            held = next((d for d in found if d.installation.id == record.installation_id), None)
            if held is None:
                raise ToolRefused(f"conversation `{record.id}` not found")
            return await _ask(c, held, a)
        if reference is None:
            # Without a name, the only assistant open to the person (the house assistant's default is S63-51).
            if len(found) != 1:
                names = ", ".join(d.reference for d in found)
                raise ToolRefused(f"several assistants are open to you: name one in `assistant` ({names})")
            return await _ask(c, found[0], a)
        door = await door_of(c, reference) if isinstance(reference, str) else None
        if door is None:
            raise ToolRefused(f"assistant `{reference}` not found: use `org:slug` from list_assistants")
        return await _ask(c, door, a)

    async def list_discussions(c: Context, a: dict[str, Any]) -> tuple[str, Any]:
        return await _discussions(c, a)

    async def get_any(c: Context, a: dict[str, Any]) -> tuple[str, Any]:
        return await _get(c, None, a)

    return [
        _tool(
            "list_assistants",
            "List assistants",
            "List the assistants you may talk to, as `org:slug`, with what each one does.",
            _object({}, []),
            list_,
        ),
        _tool(
            "ask_assistant",
            "Ask an assistant",
            ASK_DESCRIPTION,
            _object(
                {
                    "assistant": {
                        "type": "string",
                        "description": "The assistant, as `org:slug`; optional when only one is open to you, "
                        "or when `conversation_id` continues a discussion.",
                    },
                    "message": {"type": "string", "minLength": 1},
                    "conversation_id": {
                        "type": "string",
                        "description": "Continue this conversation instead of opening one.",
                    },
                    "context": {"type": "object", "description": "What the screen or the tool knows."},
                    "about": {
                        "type": "string",
                        "description": ABOUT_DESCRIPTION,
                    },
                },
                ["message"],
            ),
            ask_any,
        ),
        _tool(
            "list_discussions",
            "List your discussions",
            LIST_DESCRIPTION,
            _object(
                {
                    "q": {
                        "type": "string",
                        "description": "Keep the discussions whose title holds this text.",
                    },
                    "about": {
                        "type": "string",
                        "description": "Keep the discussions about this work item (`REC-12`) or project "
                        "(`org:project`).",
                    },
                },
                [],
            ),
            list_discussions,
        ),
        _tool(
            "get_conversation",
            "Read a conversation",
            GET_DESCRIPTION,
            _object(_conversation_schema(), ["conversation_id"]),
            get_any,
        ),
    ]


def _object(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


async def _list(ctx: Context, found: list[Door]) -> tuple[str, Any]:
    items: list[dict[str, Any]] = []
    for door in found:
        document = await installations.manifest(ctx.session, door.installation) or {}
        meta = document.get("metadata") or {}
        items.append(
            {
                "assistant": door.reference,
                "name": meta.get("display_name") or door.installation.assistant_name,
                "description": meta.get("description") or "",
                "connector_path": f"/mcp/assistants/{door.reference}",
            }
        )
    lines = [f"- {i['assistant']}: {i['name']} -- {i['description']}" for i in items]
    return "Assistants you may talk to:\n" + "\n".join(lines), {"assistants": items}


# -- prompts ---------------------------------------------------------------------------------------------


async def _prompts(ctx: Context) -> list[dict[str, Any]]:
    if ctx.assistant is None:
        return []
    document = await installations.manifest(ctx.session, ctx.assistant.installation) or {}
    prompts = ((document.get("surfaces") or {}).get("mcp") or {}).get("prompts") or []
    return [p for p in prompts if isinstance(p, dict) and p.get("name")]


def _argument(raw: Any) -> dict[str, Any]:
    spec = raw if isinstance(raw, dict) else {"name": str(raw)}
    out: dict[str, Any] = {"name": str(spec["name"]), "required": bool(spec.get("required", False))}
    if spec.get("description"):
        out["description"] = str(spec["description"])
    return out


async def prompt_list(ctx: Context) -> list[dict[str, Any]]:
    return [
        {
            "name": str(p["name"]),
            "description": str(p.get("description") or ""),
            "arguments": [_argument(a) for a in p.get("arguments") or []],
        }
        for p in await _prompts(ctx)
    ]


async def prompt_get(ctx: Context, params: dict[str, Any]) -> dict[str, Any] | str:
    """The rendered prompt, or the reason it cannot be (the caller answers -32602)."""
    prompt = next((p for p in await _prompts(ctx) if p["name"] == params.get("name")), None)
    if prompt is None:
        return f"Unknown prompt: {params.get('name')}"
    given = params.get("arguments") or {}
    if not isinstance(given, dict):
        return "arguments must be an object"
    declared = [_argument(a) for a in prompt.get("arguments") or []]
    missing = [a["name"] for a in declared if a["required"] and not str(given.get(a["name"], "")).strip()]
    if missing:
        return f"Missing required argument: {', '.join(missing)}"
    values = {a["name"]: str(given.get(a["name"], "")) for a in declared}
    text = _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), str(prompt["message"]))
    return {
        "description": str(prompt.get("description") or ""),
        "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
    }


__all__ = ["Door", "assistant_tools", "prompt_get", "prompt_list", "resolve_connector"]
