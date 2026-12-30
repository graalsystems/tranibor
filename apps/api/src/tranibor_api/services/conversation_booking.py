# SPDX-License-Identifier: Apache-2.0
"""The one booking path of a conversation's tool call (S63-41, ADR 0133 point 6, synthesis section 5.3).

A tool call of a session or a conversation is booked in one place, whatever served it: a connector's
operation through the courtier (`agent_sessions.answer_session_tool`) or one of the conversation's own
tools (knowledge, memory, launch, task: `conversation_extras`, through `call_extra`). `book_call` runs, in
order:

1. the injection guard, under the project's `sandbox.prompt_injection` (`warn` flags, `block` withholds
   the text and says 451); `guard_mode="block"` forces blocking for a result the caller does not trust
   (a web page, a file) whatever the policy says;
2. a `CostLedger(kind="tool")` line, with the session, the installation and the person;
3. the `tool.called` event;
4. the reads journal line (`assistant_reads.journal_read`): the subject, never the content;
5. the subjects a resolver need returned (`assistant_memory.note_resolved_subjects`).

Two limits bound the calls, and they are not the same:

- the **per-turn cap** is the policy's `max_tool_calls_per_run`, counted over the calls of ONE turn
  (`respond` passes its own count). A turn that stops at the cap leaves the next turn its full cap.
- the **per-conversation ceiling** is `CONVERSATION_CEILING_FACTOR` caps over the whole conversation
  (`AgentSessionRecord.tool_calls`, the running total): the protection the cap was before it counted the
  turn, kept as a limit of its own so that a conversation cannot bill without end turn after turn.

A session with no turns (a pod's, a realtime one) has no turn count: its cap is read on the running total.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType
from tranibor_core import utcnow

from ..db.models import AgentSessionRecord, CostLedger, Project
from .budget_alerts import watch_installation_month
from .costs import subject_project_of
from .events import persist_event

if TYPE_CHECKING:
    from .conversation_extras import ConversationExtras

#: The conversation's ceiling, in caps: `max_tool_calls_per_run` x this over all its turns together.
CONVERSATION_CEILING_FACTOR = 20

#: What a result withheld by the guard says (the status is 451).
WITHHELD = "result of {tool} withheld: suspected injection — a human reviews it"

NEEDS = frozenset({"platform", "knowledge", "files", "web", "memory", "task", "launch"})


@dataclass(frozen=True, slots=True)
class BookedCall:
    """A call booked: the text the model reads (withheld when the guard blocked), the status it ends with
    (`451` when withheld) and the guard's flags."""

    text: str
    status: int
    suspicions: list[dict[str, Any]] = field(default_factory=list)


def refused_by_network(body: Any) -> bool:
    """A call the network policy stopped never left: it is neither counted nor billed nor journaled."""
    return isinstance(body, dict) and body.get("type") in {"network_policy", "rate_limited"}


async def book_call(  # noqa: PLR0913 - one call, fact by fact
    session: AsyncSession,
    record: AgentSessionRecord,
    *,
    tool: str,
    provider: str,
    need: str | None,
    status: int,
    text: str,
    body: Any = None,
    price_usd: float = 0.0,
    subject: tuple[str, str] | None = None,
    guard_mode: str | None = None,
    project: Project | None = None,
    mode: str | None = None,
    connector: str | None = None,
    operation: str = "",
    audit: Mapping[str, Any] | None = None,
    journal: bool = True,
    sent: bool | None = None,
    others: Sequence[CostLedger] = (),
) -> BookedCall:
    """Books one tool call of `record` and guards what the model will read (see the module).

    `need` is the journal's need (`platform`, `knowledge`, `files`, `web`, `memory`, `task`, `launch`, or a
    launch's own name); `None` for a connector's operation, whose need is the one it is bound under
    (`connector` and `operation` say which). `subject` is what the call was about (type, key), `None` to
    take the one the conversation resolved. `mode` is the policy's injection mode when the caller already
    has it, `guard_mode` a mode that can only tighten it; `journal=False` when the callee writes a line
    of its own. `sent` is given by a caller that knows whether the call left, whatever its body reads (a
    search, ADR 0386 §4: an engine's own 429 left, a key that could not be read did not); `None` lets the
    body say. `others` are ledger lines the call owes beside its own (the other engines a search was sent
    to), booked with it."""
    from tranibor_core.injection import suspicions as find
    from tranibor_core.page_cursors import page_cursors

    if project is None:
        project = await session.get(Project, record.project_id)
    assert project is not None, "a session's project exists"
    if mode is None:
        from .definitions import effective_policy

        mode = (await effective_policy(session, project.id)).sandbox.prompt_injection
    if guard_mode == "block":
        mode = "block"
    stopped = refused_by_network(body) if sent is None else not sent
    session.add_all(others)
    # Only a connector's answer has cursors known by their place: a page's author writes its structure too.
    cursors = page_cursors(body) if connector is not None and status < 400 else frozenset()
    found = [] if mode == "ignore" or stopped else find(text, source=f"tool.{tool}", cursors=cursors)
    if found:
        await persist_event(
            session,
            EventType.SECURITY_INJECTION_SUSPECTED,
            project_id=project.id,
            project_slug=project.slug,
            subject=record.id,
            session_id=record.id,
            tool=tool,
            suspicions=[s.to_dict() for s in found],
        )
        if mode == "block":
            text = WITHHELD.format(tool=tool)
    answered = 451 if found and mode == "block" else status
    if not stopped:
        record.tool_calls += 1
        session.add(
            CostLedger(
                project_id=project.id,
                session_id=record.id,
                installation_id=record.installation_id,
                user_id=record.user_id,
                ts=utcnow(),
                kind="tool",
                provider=provider,
                model=tool,
                cost_usd=price_usd,
                agent_slug=record.agent_slug,
                agent_version=record.agent_version,
                subject_project_id=await subject_project_of(session, record),  # ADR 0348 §11
            )
        )
        if price_usd > 0:
            watch_installation_month(session, record.installation_id)
    await persist_event(
        session,
        EventType.TOOL_CALLED,
        project_id=project.id,
        project_slug=project.slug,
        subject=record.id,
        session_id=record.id,
        tool=tool,
        provider=provider,
        status_code=status,
        **dict(audit or {}),
    )
    if answered < 400 and record.installation_id and connector is not None:
        # The one place a conversation's tool results are booked: a resolver need's `subject` is recorded.
        from .assistant_memory import note_resolved_subjects

        await note_resolved_subjects(session, record, connector, operation, body)
    if journal and record.installation_id and not stopped:
        # The reads journal (S63-16): one line per call, the subject but never the content.
        from .assistant_reads import journal_read

        await journal_read(
            session, record, connector or provider, operation or tool, body, need=need, subject=subject
        )
    return BookedCall(text, answered, [s.to_dict() for s in found])


def ceiling_reached(record: AgentSessionRecord, cap: int, turn_calls: int | None) -> str | None:
    """Why the next call is refused (the 429 text), or `None`. The cap counts the turn when the caller says
    how many calls the turn made (`turn_calls`); the conversation's own ceiling counts the running total."""
    if not cap:
        return None
    if turn_calls is None:
        if record.tool_calls >= cap:
            return f"tool call cap reached: this session already called {record.tool_calls} tools (cap {cap})"
        return None
    if turn_calls >= cap:
        return f"tool call cap reached: this turn already called {turn_calls} tools (cap {cap})"
    ceiling = cap * CONVERSATION_CEILING_FACTOR
    if record.tool_calls >= ceiling:
        called = record.tool_calls
        return (
            f"tool call ceiling reached: this conversation already called {called} tools (ceiling {ceiling})"
        )
    return None


def calls_left(cap: int, record: AgentSessionRecord, turn_calls: int | None) -> int | None:
    """The calls the cap leaves, counted on the turn when it is known (`turn_calls` calls made before this one
    is booked), on the running total otherwise; `None` without a cap."""
    if not cap:
        return None
    return max(0, cap - (record.tool_calls if turn_calls is None else turn_calls))


def need_of_extra(name: str) -> str:
    """The journal's need of a conversation's own tool."""
    from .conversation_knowledge import KNOWLEDGE_TOOLS

    if name in KNOWLEDGE_TOOLS:
        return "knowledge"
    if name in ("write_artifact", "edit_artifact", "write_records"):
        return "files"
    if name == "run_task":
        return "task"
    if name.startswith("launch"):
        return "launch"
    if name.startswith("memory"):
        return "memory"
    return "platform"


def status_of_extra(text: str) -> int:
    """The status a conversation's own tool reports through its text: the tools answer in prose (or in
    memory's `{"error": ...}` payload): a refusal is read from its opening (422), the rest is a 200."""
    refusals = (
        "task not started",
        "not proposed",
        "not drafted",
        "not created",
        "not edited",
        "not written",
        "skill not used",
        '{"error"',
    )
    if text.startswith(refusals):
        return 422
    return 200


def subject_of_extra(
    name: str, arguments: Mapping[str, Any], record: AgentSessionRecord | None = None
) -> tuple[str, str] | None:
    """What an extra call was about: the tool and the id it names, never what it asked or read."""
    if record is not None and name.startswith("platform_"):
        from .conversation_platform_reads import subject_of

        return subject_of(record, name, arguments)
    if name == "open_object":
        kind, ref = arguments.get("kind"), arguments.get("ref")
        if isinstance(kind, str) and isinstance(ref, str) and kind and ref:
            return kind[:32], ref[:300]
    for key, kind in (("document_id", "document"), ("space", "memory_space"), ("task", "task")):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            return kind, value[:300]
    return "tool", name


async def call_extra(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    extras: ConversationExtras,
    name: str,
    arguments: dict[str, Any],
    *,
    turn_calls: int,
) -> str:
    """One of the conversation's own tools, called and booked as a connector's call is: under the turn's cap,
    guarded, on the ledger, in the events and the reads journal. What the model reads back."""
    return (
        await answer_extra(session, record, project, extras, name, arguments, turn_calls=turn_calls)
    ).for_the_model()


@dataclass(frozen=True, slots=True)
class ExtraAnswer:
    """What one of the conversation's own tools answered: the text, the status it ends with, the calls the
    cap leaves the turn and the guard's flags (the shape of a connector's `SessionToolAnswer`)."""

    text: str
    status_code: int
    remaining: int | None
    suspicions: list[dict[str, Any]]

    def for_the_model(self) -> str:
        from tranibor_core.tool_answer import render_text

        answer = {"status_code": self.status_code, "remaining": self.remaining, "suspicions": self.suspicions}
        return render_text(answer, self.text, "turn")


async def answer_extra(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    extras: ConversationExtras,
    name: str,
    arguments: dict[str, Any],
    *,
    turn_calls: int,
    still_speaks: Callable[[AsyncSession], Awaitable[None]] | None = None,
) -> ExtraAnswer:
    """`call_extra`, structured. `still_speaks` (S89-36, as S89-35's for a connector): a turn token's lease,
    read again before anything is booked; it raises when the turn is over, and nothing is booked."""
    from tranibor_core.policy import PolicyEngine

    from .definitions import effective_policy

    policy = await effective_policy(session, project.id)
    cap = PolicyEngine(policy).max_tool_calls_per_run()
    if (refused := ceiling_reached(record, cap, turn_calls)) is not None:
        return _say(refused, 429, calls_left(cap, record, turn_calls))
    from .conversation_web import call_fetch, call_web
    from .web_fetch import TOOL_NAME as WEB_FETCH
    from .web_search import TOOL_NAME as WEB_SEARCH
    from .web_search import lines_of_the_others_asked

    if name == WEB_FETCH:
        text, status, body, provider, audit = await call_fetch(session, record, project, arguments)
        if provider is None:
            return _say(text, status, calls_left(cap, record, turn_calls))
        # The one writer of the page's line: `web:<host>`, with the session (a run's is the router's).
        await _held(session, still_speaks)
        booked = await book_call(
            session,
            record,
            tool=name,
            provider=provider,
            need="web",
            status=status,
            text=text,
            body=body,
            subject=("url", audit["url_sha256"]),
            guard_mode="block",  # a web page is not trusted, whatever the policy says
            project=project,
            mode=policy.sandbox.prompt_injection,
            operation=name,
            audit=audit,
        )
        if booked.status == 200:
            from .conversation_steps import number_web_page

            booked = replace(booked, text=number_web_page(str(arguments["url"]), booked.text))
        return _say(booked.text, booked.status, calls_left(cap, record, turn_calls), booked.suspicions)

    if name == WEB_SEARCH:
        text, status, body, price, provider, audit, searched = await call_web(
            session, record, project, arguments
        )
        if provider is None:
            return _say(text, status, calls_left(cap, record, turn_calls))
        # The one writer of the search's line: the router's `search:<backend>` line, with the session.
        await _held(session, still_speaks)
        assert searched is not None, "a search that names a provider names its backend"
        # Each other engine the question was sent to has its line, without the discussion nor the person:
        # the turn made one call, and the engine's rate counts every question that left (ADR 0386 §4,
        # amended). A line that names a person is read as a turn or a call of theirs.
        others = lines_of_the_others_asked(
            searched,
            project_id=project.id,
            installation_id=record.installation_id,
            agent_slug=record.agent_slug,
            agent_version=record.agent_version,
        )
        booked = await book_call(
            session,
            record,
            tool=name,
            provider=provider,
            need="web",
            status=status,
            text=text,
            body=body,
            price_usd=price,
            subject=("query", audit["query_sha256"]),
            guard_mode="block",  # a web page is not trusted, whatever the policy says
            project=project,
            mode=policy.sandbox.prompt_injection,
            operation=name,
            audit=audit,
            # The one fact a run's booking reads too (`routers.internal._never_left`): a question that left
            # for no engine, a query refused for what it holds included, has no line (ADR 0386 §5).
            sent=searched.asked,
            others=others,
        )
        if booked.status == 200:
            from .conversation_steps import number_search_results

            booked = replace(booked, text=number_search_results(booked.text, WEB_FETCH in extras.web))
        return _say(booked.text, booked.status, calls_left(cap, record, turn_calls), booked.suspicions)
    await _held(session, still_speaks)  # a proposal is written by the call itself
    result = await extras.call(session, name, arguments)
    await _held(session, still_speaks)
    if name in extras.actions:
        # A proposed write costs nothing and reads nothing: it is booked as a tool call when the person
        # confirms it (`conversation_actions`), with the identity it runs under.
        return _say(result, 200, None)
    mode = policy.sandbox.prompt_injection
    if name == "use_skill":  # S109-05: a skill instructs; marked, never withheld
        from .conversation_skills import guarded_as

        mode = guarded_as(result, mode)
    booked = await book_call(
        session,
        record,
        tool=name,
        provider="conversation",
        need=need_of_extra(name),
        status=status_of_extra(result),
        text=result,
        body=None,
        subject=subject_of_extra(name, arguments, record),
        project=project,
        mode=mode,
        operation=name,
        # A launch writes its own line (the launch's name as need, the work item once it exists).
        journal=need_of_extra(name) != "launch",
    )
    return _say(booked.text, booked.status, None, booked.suspicions)


async def _held(
    session: AsyncSession, still_speaks: Callable[[AsyncSession], Awaitable[None]] | None
) -> None:
    if still_speaks is not None:
        await still_speaks(session)


def _say(
    text: str, status: int, remaining: int | None, suspicions: list[dict[str, Any]] | None = None
) -> ExtraAnswer:
    return ExtraAnswer(text, status, remaining, suspicions or [])
