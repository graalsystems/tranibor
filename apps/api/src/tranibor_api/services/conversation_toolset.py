# SPDX-License-Identifier: Apache-2.0
"""The tools of one conversation turn, built once and served to whoever runs the turn (S89-36, ADR 0262 §11).

A turn's model is offered the connectors' reads, the reads of the installation's needs, the conversation's own
tools (knowledge, memory, the door's readers, `run_task`, `web_search`) and the writes it may only PROPOSE
(`launch__<name>`, the inline actions). Where the turn runs does not change that set: the platform's
prompt loop (`agent_sessions.respond`) and a runner's turn, which reaches the same tools over
`/internal/agent-sessions/{id}/tools`, both ask `turn_toolset`, and call through `TurnToolset.answer`, so the
names, the schemas, the cap, the guard and the booking are one.

What differs is how the turn's own calls are counted for the per-turn cap: the loop counts them in its
process and says so (`turn_calls`), a route has no process between two requests and reads them off the row
(`reserve_turn_call`: the calls served, taken on the row by one conditional UPDATE before each call).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import CallTool, LoopTool

from ..db.models import AgentSessionRecord, Project
from .conversation_extras import ConversationExtras
from .conversation_tool_index import ToolIndex

StillSpeaks = Callable[[AsyncSession], Awaitable[None]]


async def reserve_turn_call(session: AsyncSession, record: AgentSessionRecord, project: Project) -> int:
    """Takes a place in the turn's cap on the tools route. Returns the calls the turn was served before this
    one, which the call's own check (`ceiling_reached`) then reads. The place is one conditional UPDATE
    (`turn_calls_served < cap` and the conversation's ceiling), atomic on SQLite and PostgreSQL alike, which
    do not both honour FOR UPDATE; it is committed at once, so a parallel request sees it. A call refused by
    the cap takes none (the UPDATE matches no row, and the count read back makes the call's own check refuse
    it). Every call served takes one, a proposal as a read, as the loop counts its dispatches.
    Without a cap nothing is refused; the count still runs."""
    from sqlalchemy import select, update
    from tranibor_core.policy import PolicyEngine

    from ..db.session import release_connection
    from .conversation_booking import CONVERSATION_CEILING_FACTOR
    from .definitions import effective_policy

    cap = PolicyEngine(await effective_policy(session, project.id)).max_tool_calls_per_run()
    table = AgentSessionRecord
    taken = update(table).where(table.id == record.id).values(turn_calls_served=table.turn_calls_served + 1)
    if cap:
        taken = taken.where(
            table.turn_calls_served < cap, table.tool_calls < cap * CONVERSATION_CEILING_FACTOR
        )
    got = (await session.execute(taken.returning(table.turn_calls_served))).scalar_one_or_none()
    if got is not None:
        served = got - 1
    else:  # refused: the count now on the row is what the call's own check reads
        served = (
            await session.execute(
                select(table.turn_calls_served)
                .where(table.id == record.id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
    await release_connection(session)
    return served


@dataclass
class TurnToolset:
    """What one turn may call: the connectors' tools by name, the conversation's own, who they act as."""

    tools: dict[str, Any]
    extras: ConversationExtras
    identities: Mapping[str, str]
    #: The names that are the same for every member of the organisation (tier 0, ADR 0283): the reads and the
    #: write proposals of the connectors opened to Ask that no group and no per-person listing narrows.
    shared: frozenset[str] = frozenset()
    #: The connectors' tools named and loaded on demand instead of sent whole (ADR 0296); None: all are sent.
    index: ToolIndex | None = None

    def tier_of(self, name: str, own: int = 1) -> int:
        """0 for a shared tool; else `own`, never below 1 (what one discussion holds stable); the tools
        that can change from one turn to the next carry 2 themselves."""
        return 0 if name in self.shared else max(own, 1)

    @property
    def loop_tools(self) -> list[LoopTool]:
        """What the model of the prompt loop is offered, each with its tier: every tool, or, with an index,
        the ones outside it, its loader and what the discussion already loaded."""
        if self.index is None:
            return self._every_tool()
        direct = [t for t in self._every_tool() if t.name not in self.index.tools]
        return [*direct, self.index.loader(), *self.index.in_force()]

    def loading(
        self, session: AsyncSession, record: AgentSessionRecord, offered: list[LoopTool], call: CallTool
    ) -> CallTool:
        """`call`, with the index's loader answered here: what it loads joins `offered`, the loop's own list.
        Loading reaches no service: it takes no place in the turn's cap of calls and is no step of the shown
        work; the loop's `max_turns` bounds it."""
        index = self.index
        if index is None:
            return call

        async def answered(name: str, arguments: dict[str, Any]) -> str:
            from .agent_sessions import journal
            from .conversation_tool_index import LOADED, TOOL_NAME

            if name != TOOL_NAME:
                return await call(name, arguments)
            said, added = index.load(arguments)
            if added:
                offered.extend(added)
                await journal(session, record, LOADED, {"tools": [t.name for t in added]})
            return said

        return answered

    def _every_tool(self) -> list[LoopTool]:
        from .agent_sessions import tool_parameters

        return [
            LoopTool(
                t.name,
                str(t.announcement(keep_confirm=True).get("description") or ""),
                tool_parameters(t),
                tier=self.tier_of(t.name),
            )
            for t in self.tools.values()
        ] + [replace(t, tier=self.tier_of(t.name, t.tier)) for t in self.extras.loop_tools]

    def announcements(self) -> list[dict[str, Any]]:
        """The same tools in MCP's `tools/list` shape, for a runner, in the order the prompt loop sends
        them: by tier, then by name."""
        listed = [
            (self.tier_of(t.name), t.name, t.announcement(keep_confirm=True)) for t in self.tools.values()
        ] + [
            (
                self.tier_of(t.name, t.tier),
                t.name,
                {"name": t.name, "description": t.description, "inputSchema": t.parameters},
            )
            for t in self.extras.loop_tools
        ]
        return [announced for _, _, announced in sorted(listed, key=lambda item: item[:2])]

    def connector_names(self) -> dict[str, str]:
        """The name people read of each connector the turn's tools come from (ADR 0292), for its steps."""
        from .connector_view import title_of

        return {t.connector.name: title_of(t.connector)[0] for t in self.tools.values()}

    def names(self) -> set[str]:
        return {*self.tools, *(t.name for t in self.extras.loop_tools)}

    def serves(self, name: str) -> bool:
        return name in self.tools or self.extras.serves(name)

    async def _answered(
        self,
        session: AsyncSession,
        record: AgentSessionRecord,
        project: Project,
        name: str,
        arguments: dict[str, Any],
        turn_calls: int | None,
        still_speaks: StillSpeaks | None,
    ) -> Any:
        """The conversation's own tool, else the connector's: each answers in its own type."""
        from .agent_sessions import answer_session_tool

        counted = turn_calls
        if counted is None and record.kind == "conversation":
            # A route: the turn's calls are on the row, and this one takes its place there. A hosted session
            # has no turns: its cap stays on the calls booked (`None`: the running total).
            counted = await reserve_turn_call(session, record, project)
        if self.extras.serves(name):
            from .conversation_booking import answer_extra

            return await answer_extra(
                session,
                record,
                project,
                self.extras,
                name,
                arguments,
                turn_calls=record.tool_calls if counted is None else counted,
                still_speaks=still_speaks,
            )
        from .broker import two_step_argument

        tool = self.tools[name]
        if (confirms := two_step_argument(tool)) is not None:
            # ADR 0284: a read that has the connector's confirm argument can never apply: a write the
            # administrator classed as a read is previewed, whatever the model sent.
            arguments = {**arguments, confirms: False}
        return await answer_session_tool(
            session,
            record,
            project,
            tool,
            arguments,
            self.identities,
            counted,
            still_speaks=still_speaks,
        )

    async def call(
        self,
        session: AsyncSession,
        record: AgentSessionRecord,
        project: Project,
        name: str,
        arguments: dict[str, Any],
        *,
        turn_calls: int | None = None,
    ) -> str:
        """One call as the prompt loop's model reads it: the text between the notices of its channel."""
        answered = await self._answered(session, record, project, name, arguments, turn_calls, None)
        return str(answered.for_the_model())

    async def answer(
        self,
        session: AsyncSession,
        record: AgentSessionRecord,
        project: Project,
        name: str,
        arguments: dict[str, Any],
        *,
        turn_calls: int | None = None,
        still_speaks: StillSpeaks | None = None,
    ) -> Any:
        """One call, structured, for a runner: a `SessionToolAnswer`. `turn_calls` is the calls the turn made
        before this one (the row's own count when omitted); `still_speaks` is a turn token's lease, read again
        before the call is booked."""
        from .agent_sessions import SessionToolAnswer

        answered = await self._answered(session, record, project, name, arguments, turn_calls, still_speaks)
        return SessionToolAnswer(answered.text, answered.status_code, answered.remaining, answered.suspicions)


async def turn_toolset(
    session: AsyncSession,
    record: AgentSessionRecord,
    spec: Any,
    project: Project,
    messages: list[dict[str, Any]],
    *,
    by_index: bool = False,
    mentions: Sequence[Mapping[str, Any]] = (),
) -> TurnToolset:
    """The toolset of the turn `record` is taking. `messages` is the history the turn sends its model: what a
    conversation tells its model beside its tools (the citation rule, what is remembered) is added to it, so a
    caller that only lists the tools passes a copy. `by_index`: the caller is the platform's loop, which can
    load a tool between two calls (ADR 0296); a runner's client lists once, so its turn keeps the list."""
    if record.app_installation_id:  # a person of an app: a closed list, nothing of the organisation
        from .apps.conversations import app_toolset

        return await app_toolset(session, record, spec, project, messages)
    from .agent_sessions import session_tools
    from .ask_sources import reach
    from .broker import announced_name
    from .connector_persons import groups_of_user
    from .conversation_actions import offered_writes, reached_proposable
    from .conversation_extras import conversation_extras
    from .conversation_needs import identities_of, need_tools
    from .conversation_tool_index import index_line, loaded_before
    from .conversation_web import offered as offered_web

    plain_spec, from_needs = await need_tools(session, record, spec, project)
    person = await groups_of_user(session, project.org_id, record.user_id)
    tools = {**await session_tools(session, plain_spec, project, person), **from_needs}
    extras = await conversation_extras(session, record, messages, mentions)
    extras.actions = await offered_writes(session, record, spec, project)
    extras.web = await offered_web(session, record, spec, project)
    identities = await identities_of(session, record, spec)
    # ADR 0277: the house assistant is also offered the reads of the connectors an administrator opened to
    # it, each as the person, and (S63-121) the writes it may propose for the person to confirm. A name the
    # turn already serves (a need's tool, a proposal) is never replaced.
    found = await reach(session, record, project, by_index=by_index)
    shared: set[str] = set()
    named: set[str] = set()
    lines: dict[str, list[str]] = {}

    def name_it(name: str, tool: Any, *, write: bool = False) -> None:
        named.add(name)
        line = index_line(name, tool.operation.description, write=write)
        lines.setdefault(announced_name(tool.connector), []).append(line)

    for name, tool in found.reads.items():
        if name not in tools and not extras.serves(name):
            tools[name] = tool
            name_it(name, tool)
            identities.setdefault(tool.connector.name, found.identities[tool.connector.name])
            if is_shared(tool.connector):
                shared.add(name)
    for name, entry in reached_proposable(found).items():
        if name not in tools and not extras.serves(name):
            extras.actions[name] = entry
            name_it(name, entry.tool, write=True)
            identities.setdefault(entry.tool.connector.name, entry.reached_as or "")
            if is_shared(entry.tool.connector):
                shared.add(name)
    toolset = TurnToolset(tools, extras, identities, frozenset(shared))
    if found.indexed and named:
        whole = {t.name: t for t in toolset.loop_tools if t.name in named}
        toolset.index = ToolIndex(whole, lines, await loaded_before(session, record, whole))
    return toolset


def is_shared(connector: Any) -> bool:
    """Whether every member of the organisation is offered the same tools of this connector (tier 0, ADR
    0283): no group restricts it (ADR 0279) and it does not list by person (ADR 0285)."""
    from .ask_person_listing import declares

    return not (connector.user_groups or []) and not declares(connector)
