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
(`turn_calls_of`: the running total past the base `claim_turn` took when the turn started).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool

from ..db.models import AgentSessionRecord, Project
from .conversation_extras import ConversationExtras

StillSpeaks = Callable[[AsyncSession], Awaitable[None]]


def turn_calls_of(record: AgentSessionRecord) -> int:
    """The calls the current turn has booked, off the row: the running total past where the turn started."""
    return max(0, record.tool_calls - (record.turn_tool_calls_base or 0))


@dataclass
class TurnToolset:
    """What one turn may call: the connectors' tools by name, the conversation's own, who they act as."""

    tools: dict[str, Any]
    extras: ConversationExtras
    identities: Mapping[str, str]

    @property
    def loop_tools(self) -> list[LoopTool]:
        """What the model of the prompt loop is offered."""
        from .agent_sessions import tool_parameters

        return [
            LoopTool(t.name, str(t.announcement().get("description") or ""), tool_parameters(t))
            for t in self.tools.values()
        ] + self.extras.loop_tools

    def announcements(self) -> list[dict[str, Any]]:
        """The same tools in MCP's `tools/list` shape, for a runner."""
        return [t.announcement() for t in self.tools.values()] + [
            {"name": t.name, "description": t.description, "inputSchema": t.parameters}
            for t in self.extras.loop_tools
        ]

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

        counted = turn_calls_of(record) if turn_calls is None else turn_calls
        if self.extras.serves(name):
            from .conversation_booking import answer_extra

            return await answer_extra(
                session,
                record,
                project,
                self.extras,
                name,
                arguments,
                turn_calls=counted,
                still_speaks=still_speaks,
            )
        return await answer_session_tool(
            session,
            record,
            project,
            self.tools[name],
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
) -> TurnToolset:
    """The toolset of the turn `record` is taking. `messages` is the history the turn sends its model: what a
    conversation tells its model beside its tools (the citation rule, what is remembered) is added to it, so a
    caller that only lists the tools passes a copy."""
    from .agent_sessions import session_tools
    from .conversation_actions import offered_writes
    from .conversation_extras import conversation_extras
    from .conversation_needs import identities_of, need_tools
    from .conversation_web import offered as offered_web

    plain_spec, from_needs = await need_tools(session, record, spec, project)
    tools = {**await session_tools(session, plain_spec, project), **from_needs}
    extras = await conversation_extras(session, record, messages)
    extras.actions = await offered_writes(session, record, spec, project)
    extras.web = await offered_web(session, record, spec, project)
    return TurnToolset(tools, extras, await identities_of(session, record, spec))
