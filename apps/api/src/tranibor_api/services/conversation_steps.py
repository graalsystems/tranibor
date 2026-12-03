# SPDX-License-Identifier: Apache-2.0
"""What a turn shows of its work: steps, numbered sources, proposals and reach (S63-52, ADR 0235).

A person who asks sees what the assistant is doing ("Reading REC-12", "Searching the documents"), the
sources its answer rests on as `[1]`, `[2]`, and what it prepared for her to confirm. The same facts reach
every surface, so they are computed once, here:

- `label_of(name, arguments, result)` says a call in plain words: the door's tool title, a base's display
  name and a ticket's key, never a tool's name. A connector's tool (`<need>__<operation>`,
  `<connector>__<operation>`) is said by those two names, `finance · get_unpaid_invoices` (S63-87).
  Called without a `result` it says what is happening ("Reading REC-12"), with one what happened
  ("Read REC-12").
- `TurnObserver` wraps every tool call of a turn. It sends the opt-in server-sent events `step`, `source`
  and `proposal` (names deliberately outside `response.*`, so a client that does not know them ignores them),
  journals the same facts as labels (`turn.step`, `turn.source`, `turn.reach`: facts, never content),
  numbers what the call returned, and counts what the turn read.
- The source registry numbers each citable result once per turn: the same passage keeps its number,
  a new one takes the next. A result is framed with its `[n]`, which the citation rule asks the model to cite.
- `attach_to_messages` gives `GET /me/conversations/{id}` the steps and sources of each answer, read from
  the journal: any process answers the same, and nothing is kept in memory.

Without the `events` opt-in the stream is what it always was: the observer still numbers and journals, it
just sends nothing.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlparse

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.redaction import redact

from ..db.models import AgentSessionEvent
from ..schemas.agent_sessions import (
    AgentDecision,
    AgentReach,
    AgentSource,
    AgentStep,
    AgentTurnUsage,
    Conversation,
    SourceKind,
    StepKind,
)

if TYPE_CHECKING:
    from ..db.models import AgentSessionRecord

#: The server-sent event names; deliberately not `response.*` (a client that treats any `response.*` as the
#: end of the turn must not take one of these for it).
STEP, SOURCE, PROPOSAL = "step", "source", "proposal"
#: The journal's rows (labels and numbers only).
JOURNAL_STEP, JOURNAL_SOURCE, JOURNAL_REACH = "turn.step", "turn.source", "turn.reach"
#: A draft left for the person (S63-64, `conversation_decision_drafts`): ids only.
JOURNAL_DRAFT = "turn.draft"
#: What the turn cost (S63-87): model, tokens, tool calls, money, time; written when the turn settles.
JOURNAL_USAGE = "turn.usage"
#: The `events` a client may ask for, by the event each one switches on.
OPT_IN = {"steps": STEP, "sources": SOURCE, "proposals": PROPOSAL}

Emit = Callable[[str, str], Awaitable[None]]


# ───────────────────────────── labels ─────────────────────────────


@dataclass(frozen=True)
class Label:
    kind: StepKind
    text: str
    url: str | None = None


#: name -> (kind, "doing" template, "done" template); `{what}` is what the call is about.
_KNOWN: dict[str, tuple[StepKind, str, str]] = {
    "knowledge_search": ("knowledge", "Searching {what}", "Searched {what}"),
    "knowledge_get": ("knowledge", "Reading {what}", "Read {what}"),
    "knowledge_list": ("knowledge", "Listing {what}", "Listed {what}"),
    "web_search": ("web", "Searching the web", "Searched the web"),
    "web_fetch": ("web", "Reading {what}", "Read {what}"),
    "get_work_item": ("read", "Reading {what}", "Read {what}"),
    "search_work_items": ("search", "Searching the tickets", "Searched the tickets"),
    "list_projects": ("read", "Looking at the projects", "Looked at the projects"),
    "project_overview": ("read", "Reading {what}", "Read {what}"),
    "whats_waiting": ("read", "Checking what is waiting for you", "Checked what is waiting for you"),
    "whats_changed": ("read", "Checking what changed", "Checked what changed"),
    "read_artifact": ("read", "Reading {what}", "Read {what}"),
    "summarize_run": ("read", "Reading the run", "Read the run"),
    "list_pending_decisions": ("read", "Looking at the decisions waiting", "Looked at the decisions waiting"),
    "get_pending_decision": ("read", "Reading the decision", "Read the decision"),
    "draft_decision": ("propose", "Preparing your answer", "Prepared your answer"),
    "run_task": ("research", "Starting the task", "Started the task"),
    "launch_status": ("read", "Checking what was started", "Checked what was started"),
}
_FAMILY: dict[str, tuple[StepKind, str, str]] = {
    "memory": ("read", "Checking what I remember", "Checked what I remember"),
    "proposal": ("propose", "Preparing {what}", "Prepared {what}"),
    "launch": ("propose", "Preparing {what}", "Prepared {what}"),
    # A connector's read, offered by an agent's `mcp_servers` or an assistant's need (S63-87): `{what}` is
    # `<need or connector> · <operation>`, the names the agent reads, never the call's arguments.
    "connector": ("read", "Reading {what}", "Read {what}"),
}
_TITLE = re.compile(r'title=("(?:[^"\\]|\\.)*")')
_GENERIC = "something"


def _quoted_title(result: str | None) -> str | None:
    found = _TITLE.search(result or "")
    if found is None:
        return None
    with contextlib.suppress(ValueError):
        return str(json.loads(found.group(1)))
    return None


def _host(url: object) -> str | None:
    return urlparse(str(url)).hostname or None if url else None


def _what(
    name: str, arguments: Mapping[str, Any], result: str | None, bases: Mapping[str, str], title: str | None
) -> str:
    """What the call is about, in words a person knows: a key, a base's name, a page's host."""
    if name == "knowledge_search":
        base = str(arguments.get("base") or "")
        return bases.get(base) or base or "the documents"
    if name == "knowledge_get":
        return _quoted_title(result) or bases.get(str(arguments.get("base") or "")) or "a document"
    if name == "knowledge_list":
        base = str(arguments.get("base") or "")
        return bases.get(base) or "the documents"
    if name == "web_fetch":
        return _host(arguments.get("url")) or "a web page"
    if name == "get_work_item":
        return str(arguments.get("work_item") or arguments.get("key") or "the ticket")
    if name == "project_overview":
        return f"the project {arguments['project']}" if arguments.get("project") else "the project"
    if name == "read_artifact":
        return str(arguments.get("name") or arguments.get("artifact") or "a file")
    return title or _GENERIC


def label_of(
    name: str,
    arguments: Mapping[str, Any],
    result: str | None = None,
    *,
    title: str | None = None,
    family: str | None = None,
    bases: Mapping[str, str] | None = None,
    named: str | None = None,
) -> Label:
    """A call in plain words. `title` is the door tool's own title, the fallback for a tool this module
    does not know; `family` says what an unknown name belongs to (`memory`, `proposal`, `launch`);
    `bases` maps a base's slug to its display name; `named` is what the result says it was about (a
    ticket key the model left out because the discussion's own was the default). Without `result`: what is
    happening; with one: what happened."""
    name = name.removeprefix("platform_")  # the door's readers, offered to a discussion under a prefix
    entry = _KNOWN.get(name) or _FAMILY.get(family or "")
    done = result is not None
    if entry is None:
        text = f"Used {title}" if done and title else (title or "Looking something up")
        return Label("read", text)
    kind, doing, finished = entry
    what = _what(name, arguments, result, bases or {}, title)
    if named and result is not None and what in ("the ticket", "a file"):
        what = named
    if family == "proposal" and name not in _KNOWN:
        what = f"a proposal: {title}" if title else "a proposal"
    elif family == "launch" and name not in _KNOWN:
        what = title or "a request"
    url = str(arguments["url"]) if name == "web_fetch" and arguments.get("url") else None
    return Label(kind, (finished if done else doing).format(what=what), url)


_QUERY_SHOWN = 80


def _with_query(name: str, arguments: Mapping[str, Any], text: str) -> str:
    """The live label of a web search carries its query (truncated); a query the redaction would change
    is never echoed, and the journal row keeps the plain label (the query is a fingerprint there)."""
    if name.removeprefix("platform_") != "web_search":
        return text
    query = " ".join(str(arguments.get("query") or "").split())
    if not query or redact(query) != query:
        return text
    shown = query if len(query) <= _QUERY_SHOWN else query[: _QUERY_SHOWN - 1].rstrip() + "…"
    return f"{text}: {shown}"


# ───────────────────────────── the turn ─────────────────────────────


@dataclass
class TurnObserver:
    """Everything one turn shows of its work. Created by `agent_sessions.respond` for a conversation."""

    record: AgentSessionRecord
    session: AsyncSession
    emit: Emit | None = None
    #: The event names the client asked for (`step`, `source`, `proposal`); empty: nothing is sent.
    wants: frozenset[str] = frozenset()
    #: The door tools' titles and the bases' display names, for the labels.
    titles: Mapping[str, str] = field(default_factory=dict)
    bases: Mapping[str, str] = field(default_factory=dict)
    families: Mapping[str, str] = field(default_factory=dict)
    sources: list[AgentSource] = field(default_factory=list)
    _numbers: dict[tuple[str, str], int] = field(default_factory=dict)
    _fresh: list[AgentSource] = field(default_factory=list)
    _proposed: list[tuple[str, str]] = field(default_factory=list)
    _covered: dict[str, set[str]] = field(default_factory=dict)
    _uncounted: set[tuple[str, str]] = field(default_factory=set)
    _steps: int = 0
    #: What the call being made was about (set by a tool that numbers its result), for its "done" label.
    named: str | None = None
    #: `(connector, connect_url)` when the call being made answered `account_not_connected` (S63-67).
    unconnected: tuple[str, str] | None = None

    def name_it(self, what: str) -> None:
        self.named = what

    # ── the registry ──

    def number(
        self,
        kind: SourceKind,
        key: str,
        title: str,
        url: str,
        version: str | None = None,
        *,
        counted: bool = True,
    ) -> int:
        """The number of a citable result: the same result keeps it for the whole turn, a new one takes the
        next. A number is never reused, so `[n]` in the text and `sources[n - 1]` agree. `counted=False`: the
        source is a read of a list (S63-94), not one thing the reach counts; what it listed is counted by
        `reached`."""
        known = self._numbers.get((kind, key))
        if known is not None:
            return known
        n = len(self.sources) + 1
        source = AgentSource(n=n, kind=kind, title=title, version=version, url=url, read_at=utcnow())
        self.sources.append(source)
        self._numbers[(kind, key)] = n
        if not counted:
            self._uncounted.add((kind, key))
        self._fresh.append(source)
        return n

    def reached(self, what: str, key: str) -> None:
        """Counts one thing the turn read: `project`, `work_item`, `base` or `web_page`, once each."""
        self._covered.setdefault(what, set()).add(key)

    def reach(self) -> AgentReach:
        def count(what: str, kind: SourceKind | None = None) -> int:
            keys = set(self._covered.get(what, set()))
            keys |= (
                {k for (kd, k) in self._numbers if kd == kind and (kd, k) not in self._uncounted}
                if kind
                else set()
            )
            return len(keys)

        return AgentReach(
            projects=count("project"),
            work_items=count("work_item", "work_item"),
            bases=count("base"),
            web_pages=count("web_page", "web"),
        )

    def proposed(self, action_id: str, summary: str) -> None:
        self._proposed.append((action_id, summary))

    # ── a call ──

    async def around(self, name: str, arguments: dict[str, Any], call: Callable[[], Awaitable[str]]) -> str:
        """The call, with its step before and after, and what it brought: sources, proposals."""
        self._steps += 1
        step_id = f"step_{self._steps}"
        title, family = self.titles.get(name), self.families.get(name)
        started = label_of(name, arguments, title=title, family=family, bases=self.bases)
        await self._send(
            STEP,
            AgentStep(
                id=step_id,
                kind=started.kind,
                label=_with_query(name, arguments, started.text),
                url=started.url,
                state="started",
            ),
        )
        token = _CURRENT.set(self)
        self.named = None
        self.unconnected = None
        try:
            result = await call()
        except BaseException:
            await self._journal_step(
                AgentStep(id=step_id, kind=started.kind, label=started.text, url=started.url, state="failed")
            )
            await self._send(
                STEP,
                AgentStep(
                    id=step_id,
                    kind=started.kind,
                    label=_with_query(name, arguments, started.text),
                    url=started.url,
                    state="failed",
                ),
            )
            raise
        finally:
            _CURRENT.reset(token)
        if self.unconnected is not None:
            # The source was not read: the step says so, with where the person connects her account.
            connector, connect_url = self.unconnected
            await self._flush()
            step = AgentStep(
                id=step_id,
                kind=started.kind,
                label=f"Could not read {service_name(connector)}: your account is not connected",
                state="failed",
                connector=connector,
                connect_url=connect_url,
            )
            await self._journal_step(step)
            await self._send(STEP, step)
            return result
        done = label_of(
            name, arguments, result, title=title, family=family, bases=self.bases, named=self.named
        )
        await self._flush()
        step = AgentStep(id=step_id, kind=done.kind, label=done.text, url=done.url, state="done")
        await self._journal_step(step)
        await self._send(STEP, step.model_copy(update={"label": _with_query(name, arguments, step.label)}))
        return result

    async def _flush(self) -> None:
        fresh, self._fresh = self._fresh, []
        for source in fresh:
            await self._journal(JOURNAL_SOURCE, source.model_dump(mode="json"))
            await self._send(SOURCE, source)
        proposed, self._proposed = self._proposed, []
        for action_id, summary in proposed:
            await self._send(PROPOSAL, {"action_id": action_id, "summary": summary})

    async def close(self) -> None:
        """The turn's end: what it covered, as one journaled fact."""
        reach = self.reach()
        if any(reach.model_dump().values()):
            await self._journal(JOURNAL_REACH, reach.model_dump())

    # ── sending and journaling ──

    async def _send(self, name: str, payload: AgentStep | AgentSource | dict[str, str]) -> None:
        if self.emit is None or name not in self.wants:
            return
        data = payload if isinstance(payload, dict) else payload.model_dump(mode="json")
        await self.emit(name, json.dumps(data, ensure_ascii=False))

    async def _journal(self, type_: str, payload: dict[str, Any]) -> None:
        from .agent_sessions import journal

        await journal(self.session, self.record, type_, payload)

    async def _journal_step(self, step: AgentStep) -> None:
        await self._journal(JOURNAL_STEP, step.model_dump(mode="json"))


_CURRENT: contextvars.ContextVar[TurnObserver | None] = contextvars.ContextVar("turn_observer", default=None)


def current() -> TurnObserver | None:
    """The observer of the call being made, for a tool that has something to number or to say."""
    return _CURRENT.get()


def service_name(connector: str) -> str:
    """A connector's name in words: `microsoft-365` is `Microsoft 365`."""
    return re.sub(r"[-_.]+", " ", connector).strip().title() or connector


def note_unconnected(connector: str, connect_url: str) -> None:
    """The call being made answered `account_not_connected`: its step will fail, plainly (S63-67)."""
    observer = current()
    if observer is not None:
        observer.unconnected = (connector, connect_url)


def note_proposal(action_id: str, summary: str) -> None:
    observer = current()
    if observer is not None:
        observer.proposed(action_id, summary)


def connector_titles(names: Iterable[str]) -> dict[str, str]:
    """`<need or connector> · <operation>` for each connector tool the turn offers (S63-87): the step of a
    call to `finance__get_unpaid_invoices` reads "Read finance · get_unpaid_invoices", not "Looking
    something up". A name without the separator is not a connector's and gets no title here."""
    from .broker import SEPARATOR

    titles: dict[str, str] = {}
    for name in names:
        prefix, separator, operation = name.partition(SEPARATOR)
        if separator and prefix and operation:
            titles[name] = f"{prefix} · {operation}"
    return titles


def observing(
    record: Any,
    session: AsyncSession,
    extras: Any,
    emit: Emit | None,
    wants: frozenset[str],
    connector_tools: Iterable[str] = (),
) -> TurnObserver | None:
    """The observer of a conversation's turn (any other session shows no work). `connector_tools` are the
    names of the connector tools the turn offers (its `mcp_servers` and its needs)."""
    if record.kind != "conversation":
        return None
    by_connector = connector_titles(connector_tools)
    families = {
        **dict.fromkeys(by_connector, "connector"),
        **dict.fromkeys(extras.memory, "memory"),
        **dict.fromkeys(extras.actions, "proposal"),
        **dict.fromkeys(extras.platform, "proposal"),
        **dict.fromkeys(extras.launches, "launch"),
    }
    bases = {b.slug: b.name for b in extras.knowledge}
    titles = {**by_connector, **extras.titles}
    return TurnObserver(
        record, session, emit=emit, wants=wants, bases=bases, families=families, titles=titles
    )


async def shown(
    observer: TurnObserver | None,
    name: str,
    arguments: dict[str, Any],
    dispatch: Callable[[str, dict[str, Any]], Awaitable[str]],
) -> str:
    """A tool call, with its work shown when the turn is observed."""
    if observer is None:
        return await dispatch(name, arguments)
    return await observer.around(name, arguments, lambda: dispatch(name, arguments))


async def finished(observer: TurnObserver | None) -> None:
    if observer is not None:
        await observer.close()


def wanted(events: Sequence[str] | None) -> frozenset[str]:
    """The event names a request's `events` switch on."""
    return frozenset(OPT_IN[e] for e in events or [] if e in OPT_IN)


# ───────────────────────────── what a source is ─────────────────────────────


def document_url(base: str, document_id: str) -> str:
    return f"/knowledge/{quote(base, safe='')}?document={quote(document_id, safe='')}"


def number_web_page(url: str, text: str) -> str:
    """A web page a turn read (`web_fetch`): a source of kind `web` titled by its host, counted as a page
    read, its text framed with its number. Outside a conversation's turn the text is unchanged."""
    turn = current()
    host = _host(url)
    if turn is None or host is None or urlparse(url).scheme not in ("http", "https"):
        return text
    turn.reached("web_page", url)
    return numbered(turn.number("web", url, host, url), text)


def numbered(n: int, framed: str) -> str:
    """A result's passage carrying its number, which the answer cites."""
    return f"[{n}] {framed}"


# ───────────────────────────── reading the journal ─────────────────────────────


async def sources_of(session: AsyncSession, conversation_id: str) -> tuple[list[AgentSource], AgentReach]:
    """The sources and the reach of the conversation's latest turn, from its journal."""
    from .conversation_signals import latest_turn_rows

    rows = await latest_turn_rows(session, conversation_id, [JOURNAL_SOURCE, JOURNAL_REACH])
    sources: list[AgentSource] = []
    reach = AgentReach()
    for type_, payload in rows:
        if type_ == JOURNAL_SOURCE:
            sources.append(AgentSource.model_validate(payload))
        else:
            reach = AgentReach.model_validate(payload)
    return sources, reach


async def attach_to_messages(session: AsyncSession, conversation: Conversation) -> Conversation:
    """`messages[].steps[]`, `messages[].sources[]`, `messages[].response` and `messages[].usage`: each
    completed turn's steps, sources, answer number and cost go to the answer that turn gave (matched by its
    text, which the turn's `response.completed` row keeps). `response` is the number `POST …/feedback`
    takes."""
    rows = (
        await session.execute(
            select(AgentSessionEvent.type, AgentSessionEvent.payload)
            .where(
                AgentSessionEvent.session_id == conversation.id,
                or_(
                    AgentSessionEvent.type.in_(
                        [
                            "turn.started",
                            JOURNAL_STEP,
                            JOURNAL_SOURCE,
                            JOURNAL_REACH,
                            JOURNAL_DRAFT,
                            JOURNAL_USAGE,
                        ]
                    ),
                    AgentSessionEvent.type.like("response.%"),
                ),
            )
            .order_by(AgentSessionEvent.seq)
        )
    ).all()
    turns: list[dict[str, Any]] = []
    current_turn: dict[str, Any] | None = None
    responses = 0
    for type_, payload in rows:
        if type_ == "turn.started":
            current_turn = {
                "steps": [],
                "sources": [],
                "reach": None,
                "decisions": [],
                "text": None,
                "response": None,
                "usage": None,
            }
            turns.append(current_turn)
        elif type_ == JOURNAL_STEP and current_turn is not None:
            current_turn["steps"].append(AgentStep.model_validate(payload))
        elif type_ == JOURNAL_SOURCE and current_turn is not None:
            current_turn["sources"].append(AgentSource.model_validate(payload))
        elif type_ == JOURNAL_DRAFT and current_turn is not None:
            current_turn["decisions"].append(AgentDecision.model_validate(payload))
        elif type_ == JOURNAL_REACH and current_turn is not None:
            current_turn["reach"] = AgentReach.model_validate(payload)
        elif type_ == JOURNAL_USAGE and current_turn is not None:
            # Written when the turn settles, after its answer: it still belongs to that turn.
            current_turn["usage"] = AgentTurnUsage.model_validate(payload)
        elif type_.startswith("response."):
            responses += 1
            if type_ == "response.completed" and current_turn is not None:
                current_turn["text"] = str((payload or {}).get("text", ""))
                current_turn["response"] = responses
    answered = [t for t in turns if t["text"] is not None]
    position = 0
    for message in conversation.messages:
        if message.role != "assistant":
            continue
        # A turn the person replaced (Retry, Edit last: S63-54) stays in the journal with no answer on screen:
        # look forward for the turn whose text this is rather than stopping at the one that was cut.
        found = next(
            (i for i in range(position, len(answered)) if message.content[:2000] == answered[i]["text"]), None
        )
        if found is not None:
            turn = answered[found]
            message.steps, message.sources, message.response = (
                turn["steps"],
                turn["sources"],
                turn["response"],
            )
            message.reach = turn["reach"]
            message.decisions = turn["decisions"]
            message.usage = turn["usage"]
            position = found + 1
    return conversation
