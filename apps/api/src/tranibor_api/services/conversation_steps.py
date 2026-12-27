# SPDX-License-Identifier: Apache-2.0
"""What a turn shows of its work: steps, numbered sources, proposals and reach (S63-52, ADR 0235).

A person who asks sees what the assistant is doing ("Reading REC-12", "Searching the documents"), the
sources its answer rests on as `[1]`, `[2]`, and what it prepared for her to confirm. The same facts reach
every surface, so they are computed once, here:

- `label_of(name, arguments, result)` says a call in plain words: the door's tool title, a base's display
  name and a ticket's key, never a tool's name. A connector's tool (`<need>__<operation>`,
  `<connector>__<operation>`) is said by those two names, `finance · get_unpaid_invoices` (S63-87).
  Called without a `result` it says what is happening ("Reading REC-12"), with one what happened
  ("Read REC-12"). Each label is also a key of the console's catalogue plus its parameters
  (`label_key`, `params`: S63-97), so the person reads it in her language; `label` stays the English
  fallback for a client that does not know the key (`PHRASES` lists every key).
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
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote, urlparse

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.context_breakdown import EVENT as CONTEXT_EVENT
from tranibor_core.redaction import redact

from ..db.models import AgentSessionEvent
from ..rbac import Principal
from ..schemas.agent_sessions import (
    AgentDecision,
    AgentReach,
    AgentSource,
    AgentStep,
    AgentTurnUsage,
    Conversation,
    MessageArtifact,
    MessageInterface,
    SourceKind,
    StepKind,
)
from ..schemas.conversation_actions import Phrase
from .context_breakdown import breakdown_of
from .conversation_phrases import NOTE_STOPPED

if TYPE_CHECKING:
    from ..db.models import AgentSessionRecord

#: The server-sent event names; deliberately not `response.*` (a client that treats any `response.*` as the
#: end of the turn must not take one of these for it).
STEP, SOURCE, PROPOSAL = "step", "source", "proposal"
#: The journal's rows (labels and numbers only).
JOURNAL_STEP, JOURNAL_SOURCE, JOURNAL_REACH = "turn.step", "turn.source", "turn.reach"
#: A draft left for the person (S63-64, `conversation_decision_drafts`): ids only.
JOURNAL_DRAFT = "turn.draft"
#: A version of an artifact the turn wrote (S95-03, ADR 0295 §5, `conversation_documents`): its head, its
#: name, its version and its layout, never its content.
JOURNAL_ARTIFACT = "turn.artifact"
#: A call whose server shows an interface of it (`conversation_interfaces.note`, ADR 0353), and the most an
#: answer shows: the last ones its turn opened.
JOURNAL_INTERFACE = "turn.interface"
MAX_INTERFACES = 6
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
    #: The catalogue key that says `text` in the person's language, and what fills its `{placeholders}`.
    key: str | None = None
    params: Mapping[str, str] = field(default_factory=dict)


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
    "open_object": ("read", "Opening {what}", "Opened {what}"),
    "search_code": ("search", "Searching the code", "Searched the code"),
    "list_code": ("read", "Looking at the code's files", "Looked at the code's files"),
    "read_code": ("read", "Reading {what}", "Read {what}"),
    "docs_search": ("search", "Searching the documentation", "Searched the documentation"),
    "docs_read": ("read", "Reading the documentation", "Read the documentation"),
    "summarize_run": ("read", "Reading the run", "Read the run"),
    "list_pending_decisions": ("read", "Looking at the decisions waiting", "Looked at the decisions waiting"),
    "get_pending_decision": ("read", "Reading the decision", "Read the decision"),
    "draft_decision": ("propose", "Preparing your answer", "Prepared your answer"),
    "write_artifact": ("file", "Writing {what}", "Wrote {what}"),
    "edit_artifact": ("file", "Editing {what}", "Edited {what}"),
    "write_records": ("file", "Working on the records of {what}", "Worked on the records of {what}"),
    "use_skill": ("read", "Reading a skill", "Used the skill {what}"),
    "find_skill": ("search", "Looking for a skill", "Looked for a skill"),
    "propose_skill": ("propose", "Preparing a skill", "Prepared a skill"),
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
#: What a call is about when nothing more specific is known: the words of `{what}`, each a catalogue key too.
_WHAT = {
    "documents": "the documents",
    "document": "a document",
    "ticket": "the ticket",
    "project": "the project",
    "projectNamed": "the project {project}",
    "file": "a file",
    "webPage": "a web page",
    "something": "something",
    "proposal": "a proposal",
    "proposalTitled": "a proposal: {title}",
    "request": "a request",
}
#: The words of a call that is no table's (`label_of`'s fallback) and of a step that could not read a source.
UNKNOWN_DOING = "ask.step.lookingUp"
UNKNOWN_TITLED = "ask.step.titled"
UNKNOWN_USED = "ask.step.used"
NOT_CONNECTED = "ask.stepNotConnected"
#: The label key of a connector's call that ended, and what joins the two names its label says
#: (`connector_titles`, `connector_read_of`).
CONNECTOR_READ = "ask.step.family.connector.done"
WEB_SEARCHED = "ask.step.web_search.done"
#: The title key of a page of the platform's own documentation (S63-182), which `artifact_provenance` names.
DOCS_PAGE = "ask.source.docs_page"
PRODUCT_DOCS_PAGE = "ask.source.product_docs_page"
_BETWEEN = " · "


def _phrases() -> dict[str, str]:
    """Every catalogue key a step label can carry, with its English text (what `label` says)."""
    out: dict[str, str] = {}
    for name, (_, doing, done) in _KNOWN.items():
        out[f"ask.step.{name}.doing"], out[f"ask.step.{name}.done"] = doing, done
    for family, (_, doing, done) in _FAMILY.items():
        out[f"ask.step.family.{family}.doing"], out[f"ask.step.family.{family}.done"] = doing, done
    out.update({f"ask.step.what.{k}": v for k, v in _WHAT.items()})
    out[UNKNOWN_DOING] = "Looking something up"
    out[UNKNOWN_TITLED] = "{title}"
    out[UNKNOWN_USED] = "Used {title}"
    out[NOT_CONNECTED] = "Could not read {name}: your account is not connected"
    return out


#: Key -> English text of every step label the server can emit (S63-97). The console's two catalogues must
#: hold each one (`tests/test_step_label_keys.py`); `label` is built from these, so they cannot drift.
PHRASES: dict[str, str] = _phrases()


@dataclass(frozen=True)
class _What:
    text: str
    #: The catalogue key of `text` when it is a generic phrase rather than a name, and its placeholders.
    key: str | None = None
    params: Mapping[str, str] = field(default_factory=dict)


def _generic(word: str, **params: str) -> _What:
    key = f"ask.step.what.{word}"
    return _What(PHRASES[key].format(**params), key, params)


#: The first line of what `use_skill` answers: the step says which skill and version.
_SKILL_ANSWERED = re.compile(r"Skill `([a-z0-9-]+)` version (\d+)")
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
) -> _What:
    """What the call is about, in words a person knows: a key, a base's name, a page's host."""
    if name == "knowledge_search":
        base = str(arguments.get("base") or "")
        found = bases.get(base) or base
        return _What(found) if found else _generic("documents")
    if name == "knowledge_get":
        titled = _quoted_title(result) or bases.get(str(arguments.get("base") or ""))
        return _What(titled) if titled else _generic("document")
    if name == "knowledge_list":
        listed = bases.get(str(arguments.get("base") or ""))
        return _What(listed) if listed else _generic("documents")
    if name == "web_fetch":
        host = _host(arguments.get("url"))
        return _What(host) if host else _generic("webPage")
    if name == "get_work_item":
        found = str(arguments.get("work_item") or arguments.get("key") or "")
        return _What(found) if found else _generic("ticket")
    if name == "project_overview":
        if arguments.get("project"):
            return _generic("projectNamed", project=str(arguments["project"]))
        return _generic("project")
    if name == "read_code":
        found = str(arguments.get("path") or "")
        return _What(found) if found else _generic("file")
    if name == "read_artifact":
        found = str(arguments.get("name") or arguments.get("artifact") or "")
        return _What(found) if found else _generic("file")
    if name == "open_object":
        titled = _quoted_title(result)
        return _What(titled) if titled else _generic("something")
    if name in ("write_artifact", "edit_artifact", "write_records"):
        found = str(arguments.get("name") or arguments.get("artifact") or "").strip()[:120]
        return _What(found) if found else _generic("file")
    if name == "use_skill":
        answered = _SKILL_ANSWERED.search(result or "")
        return _What(f"{answered[1]} v{answered[2]}") if answered else _generic("something")
    return _What(title) if title else _generic("something")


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
    entry = _KNOWN.get(name)
    key_base = f"ask.step.{name}"
    if entry is None:
        entry = _FAMILY.get(family or "")
        key_base = f"ask.step.family.{family}"
    done = result is not None
    if entry is None:
        if done and title:
            return Label("read", f"Used {title}", key=UNKNOWN_USED, params={"title": title})
        if title:
            return Label("read", title, key=UNKNOWN_TITLED, params={"title": title})
        return Label("read", PHRASES[UNKNOWN_DOING], key=UNKNOWN_DOING)
    kind, doing, finished = entry
    what = _what(name, arguments, result, bases or {}, title)
    if named and result is not None and what.key in ("ask.step.what.ticket", "ask.step.what.file"):
        what = _What(named)
    if family == "proposal" and name not in _KNOWN:
        what = _generic("proposalTitled", title=title) if title else _generic("proposal")
    elif family == "launch" and name not in _KNOWN:
        what = _What(title) if title else _generic("request")
    url = str(arguments["url"]) if name == "web_fetch" and arguments.get("url") else None
    template = finished if done else doing
    params: dict[str, str] = {}
    if "{what}" in template:
        params["what"] = what.text
        if what.key:
            params["what_key"] = what.key
            params.update(what.params)
    return Label(
        kind,
        template.format(what=what.text),
        url,
        f"{key_base}.{'done' if done else 'doing'}",
        params,
    )


_QUERY_SHOWN = 80


def _query_shown(name: str, arguments: Mapping[str, Any]) -> str | None:
    """The live label of a web search carries its query (truncated); a query the redaction would change
    is never echoed, and the journal row keeps the plain label (the query is a fingerprint there)."""
    if name.removeprefix("platform_") != "web_search":
        return None
    query = " ".join(str(arguments.get("query") or "").split())
    if not query or redact(query) != query:
        return None
    return query if len(query) <= _QUERY_SHOWN else query[: _QUERY_SHOWN - 1].rstrip() + "…"


def _with_query(name: str, arguments: Mapping[str, Any], text: str) -> str:
    shown = _query_shown(name, arguments)
    return text if shown is None else f"{text}: {shown}"


def _live(step: AgentStep, name: str, arguments: Mapping[str, Any]) -> AgentStep:
    """The step as it is sent: a web search's query follows its label (and travels as `params.query`, which
    the console appends after the translated label)."""
    shown = _query_shown(name, arguments)
    if shown is None:
        return step
    return step.model_copy(
        update={"label": f"{step.label}: {shown}", "params": {**(step.params or {}), "query": shown}}
    )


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
    _proposed: list[tuple[str, str, Phrase | None]] = field(default_factory=list)
    _covered: dict[str, set[str]] = field(default_factory=dict)
    _uncounted: set[tuple[str, str]] = field(default_factory=set)
    #: Search results numbered for the model to cite, not sources until the answer cites one or a page of
    #: it is read (`offer`, `close`): a snippet the answer left aside is not something the turn used.
    _offered: dict[tuple[str, str], AgentSource] = field(default_factory=dict)
    _steps: int = 0
    #: What the call being made was about (set by a tool that numbers its result), for its "done" label.
    named: str | None = None
    #: The search engine that answered the call being made (`note_engine`): its "done" step names it.
    engine: str | None = None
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
        title_key: str | None = None,
        params: Mapping[str, str] | None = None,
    ) -> int:
        """The number of a citable result: the same result keeps it for the whole turn, a new one takes the
        next. A number is never reused, so `[n]` in the text and `sources[n - 1]` agree. `counted=False`: the
        source is a read of a list (S63-94), not one thing the reach counts; what it listed is counted by
        `reached`. `title_key` and `params`: the catalogue key that says `title` in the person's language."""
        known = self._numbers.get((kind, key))
        if known is not None:
            offered = self._offered.pop((kind, key), None)
            if offered is not None:
                # A search result now read: a source from here on, with the result's title.
                self._take(offered)
                if not counted:
                    self._uncounted.add((kind, key))
            return known
        n = len(self._numbers) + 1
        source = AgentSource(
            n=n,
            kind=kind,
            title=title,
            title_key=title_key,
            params=dict(params) if params else None,
            version=version,
            url=url,
            read_at=utcnow(),
        )
        self._numbers[(kind, key)] = n
        if not counted:
            self._uncounted.add((kind, key))
        self._take(source)
        return n

    def _take(self, source: AgentSource) -> None:
        self.sources.append(source)
        self._fresh.append(source)

    def offer(self, key: str, title: str, url: str) -> int:
        """The number of a web search result the model may cite: the same link keeps it for the whole turn.
        It becomes a `web` source, counted as a page, only when the answer cites it (`close`) or a page
        read takes it (`number`)."""
        known = self._numbers.get(("web", key))
        if known is not None:
            return known
        n = len(self._numbers) + 1
        self._numbers[("web", key)] = n
        self._offered[("web", key)] = AgentSource(n=n, kind="web", title=title, url=url, read_at=utcnow())
        return n

    def _cited_in(self, answer: str) -> None:
        """The search results the answer cites, by their number or by their link, become sources."""
        numbers = {int(n) for group in _CITED.findall(answer) for n in re.findall(r"\d+", group)}
        for (kind, key), source in list(self._offered.items()):
            if source.n in numbers or (source.url and source.url in answer):
                del self._offered[(kind, key)]
                self._take(source)
                self.reached("web_page", key)

    def reached(self, what: str, key: str) -> None:
        """Counts one thing the turn read: `project`, `work_item`, `base` or `web_page`, once each."""
        self._covered.setdefault(what, set()).add(key)

    def reach(self) -> AgentReach:
        def count(what: str, kind: SourceKind | None = None) -> int:
            keys = set(self._covered.get(what, set()))
            keys |= (
                {
                    k
                    for (kd, k) in self._numbers
                    if kd == kind and (kd, k) not in self._uncounted and (kd, k) not in self._offered
                }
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

    def proposed(self, action_id: str, summary: str, phrase: Phrase | None = None) -> None:
        self._proposed.append((action_id, summary, phrase))

    # ── a turn whose calls come one request at a time (ADR 0307 §4) ──

    def stored(self) -> dict[str, Any]:
        """What the next call of the same turn needs to go on numbering and counting, as JSON."""
        return {
            "steps": self._steps,
            "numbers": [[kind, key, n] for (kind, key), n in self._numbers.items()],
            "uncounted": sorted([kind, key] for kind, key in self._uncounted),
            "offered": [
                [kind, key, source.model_dump(mode="json")] for (kind, key), source in self._offered.items()
            ],
            "covered": {what: sorted(keys) for what, keys in self._covered.items()},
        }

    def restore(self, stored: Any) -> TurnObserver:
        """Goes on from what `stored` wrote; a turn's first call has nothing to go on from."""
        if isinstance(stored, Mapping):
            self._steps = int(stored["steps"])
            self._numbers = {(kind, key): int(n) for kind, key, n in stored["numbers"]}
            self._uncounted = {(kind, key) for kind, key in stored["uncounted"]}
            self._offered = {
                (kind, key): AgentSource.model_validate(source) for kind, key, source in stored["offered"]
            }
            self._covered = {what: set(keys) for what, keys in stored["covered"].items()}
        return self

    # ── a call ──

    async def around(self, name: str, arguments: dict[str, Any], call: Callable[[], Awaitable[str]]) -> str:
        """The call, with its step before and after, and what it brought: sources, proposals."""
        self._steps += 1
        step_id = f"step_{self._steps}"
        title, family = self.titles.get(name), self.families.get(name)
        started = label_of(name, arguments, title=title, family=family, bases=self.bases)
        started_step = _step(step_id, started, "started")
        await self._send(STEP, _live(started_step, name, arguments))
        token = _CURRENT.set(self)
        self.named = self.engine = None
        self.unconnected = None
        try:
            result = await call()
        except BaseException:
            failed = started_step.model_copy(update={"state": "failed"})
            await self._journal_step(failed)
            await self._send(STEP, _live(failed, name, arguments))
            raise
        finally:
            _CURRENT.reset(token)
        if self.unconnected is not None:
            # The source was not read: the step says so, with where the person connects her account.
            connector, connect_url = self.unconnected
            await self._flush()
            service = service_name(connector)
            step = AgentStep(
                id=step_id,
                kind=started.kind,
                label=PHRASES[NOT_CONNECTED].format(name=service),
                label_key=NOT_CONNECTED,
                params={"name": service},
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
        if self.engine is not None:
            # The same key, so what reads the journal finds every search under one; the console words the
            # step with the engine when `params.engine` is there, and an older one leaves it out.
            done = replace(
                done, text=f"{done.text} with {self.engine}", params={**done.params, "engine": self.engine}
            )
        await self._flush()
        # "Wrote the deck" over a version that does not exist would be a lie (ADR 0293). The refusal follows
        # the line a failed call opens with; a success never quotes the artifact's text.
        refused = (
            (name == "write_artifact" and "not created:" in result)
            or (name == "edit_artifact" and "not edited:" in result)
            or (name == "write_records" and "not written:" in result)
            or (name == "use_skill" and not _SKILL_ANSWERED.search(result))
        )
        step = _step(step_id, started, "failed") if refused else _step(step_id, done, "done")
        await self._journal_step(step)
        await self._send(STEP, _live(step, name, arguments))
        return result

    async def _flush(self) -> None:
        fresh, self._fresh = self._fresh, []
        for source in fresh:
            await self._journal(JOURNAL_SOURCE, source.model_dump(mode="json"))
            await self._send(SOURCE, source)
        proposed, self._proposed = self._proposed, []
        for action_id, summary, phrase in proposed:
            event: dict[str, Any] = {"action_id": action_id, "summary": summary}
            if phrase is not None:  # additive (S63-126): an older client ignores it
                event["summary_phrase"] = phrase.model_dump(mode="json")
            await self._send(PROPOSAL, event)

    async def close(self, answer: str = "") -> None:
        """The turn's end: the search results its answer cites, then what it covered, as one journaled
        fact."""
        self._cited_in(answer)
        await self._flush()
        reach = self.reach()
        if any(reach.model_dump().values()):
            await self._journal(JOURNAL_REACH, reach.model_dump())

    # ── sending and journaling ──

    async def _send(self, name: str, payload: AgentStep | AgentSource | dict[str, Any]) -> None:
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


def _step(step_id: str, label: Label, state: Literal["started", "done", "failed"]) -> AgentStep:
    return AgentStep(
        id=step_id,
        kind=label.kind,
        label=label.text,
        label_key=label.key,
        params=dict(label.params) or None,
        url=label.url,
        state=state,
    )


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


def note_engine(backend: str) -> None:
    """The search engine that answered (`staan`, or `http/<engine>` for one the organisation declared): the
    person is told who read their question (ADR 0386)."""
    observer = current()
    if observer is not None:
        observer.engine = service_name(backend.rpartition("/")[2])


def note_proposal(action_id: str, summary: str, phrase: Phrase | None = None) -> None:
    observer = current()
    if observer is not None:
        observer.proposed(action_id, summary, phrase)


def connector_titles(names: Iterable[str], shown: Mapping[str, str] | None = None) -> dict[str, str]:
    """`<need or connector> · <operation>` for each connector tool the turn offers (S63-87): the step of a
    call to `finance__get_unpaid_invoices` reads "Read finance · get_unpaid_invoices", not "Looking
    something up". A name without the separator is not a connector's and gets no title here. `shown` is the
    name people read of each connector (ADR 0292): "Read Keystone · whoami" for `ophelie__whoami`."""
    from .broker import SEPARATOR

    titles: dict[str, str] = {}
    for name in names:
        prefix, separator, operation = name.partition(SEPARATOR)
        if separator and prefix and operation:
            titles[name] = f"{(shown or {}).get(prefix, prefix)}{_BETWEEN}{operation}"
    return titles


def connector_read_of(step: Mapping[str, Any]) -> tuple[str, str] | None:
    """The need or connector, by the name people read, and the operation, a journaled `turn.step` row says
    were read: what `connector_titles` joined, taken apart at its last joint, since a name an organisation
    gave its connector may hold one and an operation does not. `None` for a step that is not a connector's,
    and for one that did not end (`failed`: the person's account was not connected, nothing was read)."""
    if step.get("label_key") != CONNECTOR_READ or step.get("state") != "done":
        return None
    prefix, separator, operation = str((step.get("params") or {}).get("what") or "").rpartition(_BETWEEN)
    return (prefix, operation) if separator and prefix and operation else None


def observing(
    record: Any,
    session: AsyncSession,
    extras: Any,
    emit: Emit | None,
    wants: frozenset[str],
    connector_tools: Iterable[str] = (),
    connector_names: Mapping[str, str] | None = None,
) -> TurnObserver | None:
    """The observer of a conversation's turn (any other session shows no work). `connector_tools` are the
    names of the connector tools the turn offers (its `mcp_servers` and its needs), `connector_names` the
    name people read of each connector they come from."""
    if record.kind != "conversation":
        return None
    by_connector = connector_titles(connector_tools, connector_names)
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


async def finished(observer: TurnObserver | None, answer: str = "") -> None:
    if observer is not None:
        await observer.close(answer)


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


def number_search_results(text: str, reader_offered: bool) -> str:
    """A web search's results as the model reads them (S63-52, live on dev 0.31.3): each carries the number
    the answer cites it by (`n`), and a result on a host the discussion may not read is said to be one, so
    the model answers from its snippet and says so, never that it tried to open the page. Outside a
    conversation's turn, or a result that is not the search's JSON (a guard's refusal), unchanged."""
    turn = current()
    try:
        found = json.loads(text)
    except ValueError:
        return text
    results = found.get("results") if isinstance(found, dict) else None
    if turn is None or not isinstance(results, list):
        return text
    closed: list[int] = []
    for hit in results:
        url = str(hit.get("url") or "") if isinstance(hit, dict) else ""
        if not url or urlparse(url).scheme not in ("http", "https"):
            continue
        hit["n"] = turn.offer(url, str(hit.get("title") or _host(url) or url), url)
        if not (reader_offered and hit.get("fetchable")):
            closed.append(hit["n"])
    found["cite"] = "Cite a result you use by its number, as [n], right after the claim."
    if closed:
        which = ", ".join(f"[{n}]" for n in closed)
        found["note"] = (
            f"{which}: this discussion cannot open "
            + ("these pages" if len(closed) > 1 else "this page")
            + ": "
            + (
                "its host is outside the hosts the person's space lets a discussion read"
                if reader_offered
                else "no page can be read in this discussion (its network allows no web host)"
            )
            + ". You did not try to open it and it did not fail: answer from the snippet, cite it by its "
            "number, and say plainly that this part rests on a search snippet, not on the page."
        )
    return json.dumps(found, ensure_ascii=False)


#: `[2]`, `[1][3]` or `[1, 3]` in an answer.
_CITED = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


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
    # A search result the answer cites is journaled at the turn's end, after sources numbered later.
    return sorted(sources, key=lambda s: s.n), reach


def _aware(moment: datetime | None) -> datetime | None:
    """A time read back from a database that drops the zone (SQLite) is UTC."""
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _date_questions(
    conversation: Conversation, matched: dict[int, dict[str, Any]], asked: list[tuple[str, datetime]]
) -> None:
    """`messages[].at` of the person's questions: the time its turn took the text. A question whose answer is
    on screen takes its own turn's time (a retried or replaced one repeats the same words); the last
    question, still unanswered, takes the latest row that says the same words. Else null."""
    for index, message in enumerate(conversation.messages):
        if message.role != "user":
            continue
        turn = matched.get(index + 1)
        if turn is not None and turn["asked_at"] is not None:
            message.at = _aware(turn["asked_at"])
            continue
        if turn is None and index + 1 >= len(conversation.messages):
            when = next((ts for text, ts in reversed(asked) if text == message.content[:2000]), None)
            message.at = _aware(when)


#: The journal rows that say something of the turn they were written in.
_TURN_ROWS = frozenset(
    {
        JOURNAL_STEP,
        JOURNAL_SOURCE,
        JOURNAL_REACH,
        JOURNAL_DRAFT,
        JOURNAL_ARTIFACT,
        JOURNAL_INTERFACE,
        JOURNAL_USAGE,
        CONTEXT_EVENT,
    }
)


def _keep_row(turn: dict[str, Any], type_: str, payload: Any) -> None:
    """One of `_TURN_ROWS`, kept on its turn."""
    if type_ == JOURNAL_STEP:
        turn["steps"].append(AgentStep.model_validate(payload))
    elif type_ == JOURNAL_SOURCE:
        turn["sources"].append(AgentSource.model_validate(payload))
    elif type_ == JOURNAL_DRAFT:
        turn["decisions"].append(AgentDecision.model_validate(payload))
    elif type_ == JOURNAL_ARTIFACT:
        turn["artifacts"].append(dict(payload or {}))
    elif type_ == JOURNAL_INTERFACE:
        turn["interfaces"].append(dict(payload or {}))
    elif type_ == JOURNAL_REACH:
        turn["reach"] = AgentReach.model_validate(payload)
    elif type_ == JOURNAL_USAGE:
        # Written when the turn settles, after its answer: it still belongs to that turn.
        turn["usage"] = AgentTurnUsage.model_validate(payload)
    elif type_ == CONTEXT_EVENT:
        # The meter keeps the last call of a response: the last row is the context the answer left.
        turn["context"] = breakdown_of(payload) or turn["context"]


def _interfaces_of(turn: dict[str, Any]) -> list[MessageInterface]:
    """`messages[].interfaces` (ADR 0353): the last calls of the turn whose server shows an interface."""
    return [
        MessageInterface(
            id=str(row["interface"]),
            connector=str(row["connector"]),
            connector_title=str(row.get("connector_title") or row["connector"]),
            operation=str(row["operation"]),
            title=str(row.get("title") or row["operation"]),
        )
        for row in turn["interfaces"][-MAX_INTERFACES:]
    ]


async def _give_artifacts(
    session: AsyncSession,
    principal: Principal,
    conversation: Conversation,
    matched: dict[int, dict[str, Any]],
) -> None:
    """`messages[].artifacts` (S95-03, ADR 0295 §5): the versions each answer's turn wrote, one entry per
    artifact (the last version of that turn). One whose head no longer exists, or that its reader no longer
    reads, is not shown: the heads come from the one door (`person_artifacts.heads_of_conversation`)."""
    from . import person_artifacts

    noticed = [i for i, m in enumerate(conversation.messages) if m.artifacts and i not in matched]
    if not noticed and not any(turn["artifacts"] for turn in matched.values()):
        return
    held = {
        head.id: head
        for head in await person_artifacts.heads_of_conversation(session, principal, conversation.id)
    }
    for index in noticed:
        # A make's notice (S63-152) names its files by link: shown only while the reader reads their head,
        # with the head's title and layout.
        message = conversation.messages[index]
        message.artifacts = [
            artifact.model_copy(
                update={
                    "name": head.name,
                    "title": head.title,
                    "layout": head.layout if head.layout in person_artifacts.LAYOUTS else None,
                }
            )
            for artifact in message.artifacts
            if (head := held.get(artifact.id)) is not None
        ]
    for index, turn in matched.items():
        written: dict[str, MessageArtifact] = {}
        for row in turn["artifacts"]:
            head = held.get(str(row.get("artifact") or ""))
            version = row.get("version")
            if head is None or not isinstance(version, int):
                continue
            written.pop(head.id, None)  # written twice in one turn: once, at its last version
            written[head.id] = MessageArtifact(
                id=head.id,
                name=head.name,
                title=head.title,
                version=version,
                layout=head.layout if head.layout in person_artifacts.LAYOUTS else None,
                restricted=row.get("restricted") is True,
            )
        conversation.messages[index].artifacts = list(written.values())


async def attach_to_messages(
    session: AsyncSession, conversation: Conversation, principal: Principal
) -> Conversation:
    """`messages[].steps[]`, `messages[].sources[]`, `messages[].response` and `messages[].usage`: each
    completed turn's steps, sources, answer number and cost go to the answer that turn gave (matched by its
    text, which the turn's `response.completed` row keeps). `response` is the number `POST …/feedback`
    takes."""
    rows = (
        await session.execute(
            select(AgentSessionEvent.type, AgentSessionEvent.payload, AgentSessionEvent.ts)
            .where(
                AgentSessionEvent.session_id == conversation.id,
                or_(
                    AgentSessionEvent.type.in_(
                        [
                            "turn.started",
                            "input.text",
                            *_TURN_ROWS,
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
    asked: list[tuple[str, datetime]] = []  # every `input.text`, in order: what was said, and when
    for type_, payload, ts in rows:
        if type_ == "input.text":
            asked.append((str((payload or {}).get("text", "")), ts))
            if current_turn is not None and current_turn["asked_at"] is None:
                current_turn["asked_at"] = ts
        elif type_ == "turn.started":
            current_turn = {
                "number": (payload or {}).get("turn"),
                "asked_at": None,
                "answered_at": None,
                "steps": [],
                "sources": [],
                "reach": None,
                "decisions": [],
                "artifacts": [],
                "interfaces": [],
                "text": None,
                "response": None,
                "usage": None,
                "context": None,
            }
            turns.append(current_turn)
        elif type_ in _TURN_ROWS:
            if current_turn is not None:
                _keep_row(current_turn, type_, payload)
        elif type_.startswith("response."):
            responses += 1
            if type_ == "response.completed" and current_turn is not None:
                current_turn["text"] = str((payload or {}).get("text", ""))
                current_turn["response"] = responses
                current_turn["answered_at"] = ts
    answered = [t for t in turns if t["text"] is not None]
    position = 0
    matched: dict[int, dict[str, Any]] = {}
    for index, message in enumerate(conversation.messages):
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
                sorted(turn["sources"], key=lambda s: s.n),
                turn["response"],
            )
            message.reach = turn["reach"]
            message.decisions = turn["decisions"]
            message.interfaces = _interfaces_of(turn)
            message.usage = turn["usage"]
            if message.usage is not None:
                message.usage.context = turn["context"]
            message.at = _aware(turn["answered_at"])
            position = found + 1
            matched[index] = turn
    # The question a stopped turn asked takes that turn's time, as an answered one does.
    _date_questions(conversation, {**matched, **_stopped_turns(conversation, turns)}, asked)
    await _give_artifacts(session, principal, conversation, matched)
    return conversation


def _stopped_turns(conversation: Conversation, turns: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The note of a cancelled turn (`keep_stopped_turn`) shows what that turn did before it stopped: its
    steps, and what it cost (the calls were made and paid for). Found by the turn number the note names: a
    turn replaced since (Try again) left no note, so counting notes would match the wrong turn. Returns the
    notes' positions and their turns."""
    by_number = {t["number"]: t for t in turns if isinstance(t["number"], int)}
    stopped: dict[int, dict[str, Any]] = {}
    for index, message in enumerate(conversation.messages):
        if message.role != "note" or message.phrase is None or message.phrase.key != NOTE_STOPPED:
            continue
        turn = by_number.get(int(message.phrase.params.get("turn", "0")))
        if turn is None:
            continue
        message.steps, message.usage = turn["steps"], turn["usage"]
        message.reach = turn["reach"]
        stopped[index] = turn
    return stopped
