# SPDX-License-Identifier: Apache-2.0
"""What an assistant's conversation offers beyond its need tools (ADR 0136, ADR 0138): the knowledge of
its installation (S63-05) and its memory spaces (S63-09). Gathered here so that a session's turn
(`agent_sessions.respond`) asks one thing: which extra tools, and who serves a call to one of them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool

from ..db.models import AgentSessionRecord


@dataclass
class ConversationExtras:
    """The extra tools of one turn and the bases and spaces behind them."""

    record: AgentSessionRecord
    knowledge: list[Any] = field(default_factory=list)
    memory: dict[str, LoopTool] = field(default_factory=dict)
    #: The inline writes the conversation may PROPOSE (S63-10): name -> `conversation_actions.Proposable`.
    actions: dict[str, Any] = field(default_factory=dict)
    #: `run_task` (S63-13), when the installation has on-demand tasks.
    tasks: dict[str, LoopTool] = field(default_factory=dict)
    #: `launch__<name>` and `launch_status` (ADR 0158), when the installation binds launches.
    launches: dict[str, LoopTool] = field(default_factory=dict)
    #: base id -> the documents of it this conversation may read: the person's discussion files (S63-69).
    restrict: dict[str, set[str]] = field(default_factory=dict)
    #: `propose_item_action` and `save_to_ticket` (S63-62): proposals on the platform's own work items;
    #: `draft_decision` (S63-64) when a request waits for the person.
    platform: dict[str, LoopTool] = field(default_factory=dict)
    #: The door's readers (`platform_*`), in every scope (S63-45), and the focus card of this turn.
    reads: dict[str, LoopTool] = field(default_factory=dict)
    #: The door's own title of each reader, for what a step says (S63-52).
    titles: dict[str, str] = field(default_factory=dict)
    focus: str | None = None
    #: `web_search` (S63-72), when the version names it, the space's policy lets it through and the
    #: discussion has read nothing restricted.
    web: dict[str, LoopTool] = field(default_factory=dict)
    #: `write_artifact` and `edit_artifact` (S95-03, ADR 0295 §5): the house assistant writes an artifact of
    #: the person, and changes it; `write_records` (S97-09f, ADR 0314 §7) where `artifacts.records` is on.
    artifacts: dict[str, LoopTool] = field(default_factory=dict)
    #: `read_run_trace` (S102-16, ADR 0341 §1): the house assistant reads a run of the person's automation.
    traces: dict[str, LoopTool] = field(default_factory=dict)
    #: `use_skill` and `find_skill` (S109-05, ADR 0362 §5), for the house assistant, and the skills the
    #: discussion's messages name.
    skills: dict[str, LoopTool] = field(default_factory=dict)
    named_skills: frozenset[str] = frozenset()
    #: `open_object` (S109-07, ADR 0362 §10): the house assistant opens what a message names with `@`.
    named: dict[str, LoopTool] = field(default_factory=dict)

    @property
    def loop_tools(self) -> list[LoopTool]:
        from .conversation_knowledge import tools_for

        return (
            tools_for(self.knowledge)
            + list(self.memory.values())
            + [a.loop_tool() for a in self.actions.values()]
            + list(self.tasks.values())
            + list(self.launches.values())
            + list(self.platform.values())
            + list(self.reads.values())
            + list(self.web.values())
            + list(self.artifacts.values())
            + list(self.traces.values())
            + list(self.skills.values())
            + list(self.named.values())
        )

    def serves(self, name: str) -> bool:
        from .conversation_knowledge import KNOWLEDGE_TOOLS

        return (
            (bool(self.knowledge) and name in KNOWLEDGE_TOOLS)
            or name in self.memory
            or name in self.actions
            or name in self.tasks
            or name in self.launches
            or name in self.platform
            or name in self.reads
            or name in self.web
            or name in self.artifacts
            or name in self.traces
            or name in self.skills
            or name in self.named
        )

    async def call(self, session: AsyncSession, name: str, arguments: dict[str, Any]) -> str:
        if name in self.launches:
            from .conversation_launches import call as launch

            return await launch(session, self.record, name, arguments)
        if name in self.reads:
            from .conversation_platform_reads import call as read_platform

            return await read_platform(session, self.record, name, arguments)
        if name in self.platform:
            from .conversation_platform import call as platform_call

            return await platform_call(session, self.record, name, arguments)
        if name in self.artifacts:
            from .conversation_documents import call as write_artifact

            return await write_artifact(session, self.record, name, arguments)
        if name in self.traces:
            from .conversation_run_traces import call as read_run_trace

            return await read_run_trace(session, self.record, arguments)
        if name in self.skills:
            from .conversation_skills import call as use_skill

            return await use_skill(session, self.record, name, arguments, self.named_skills)
        if name in self.named:
            from .conversation_open_object import call as open_object

            return await open_object(session, self.record, arguments, self.knowledge)
        if name in self.tasks:
            from .conversation_tasks import call as run_task

            return await run_task(session, self.record, arguments)
        if name in self.actions:
            from .conversation_actions import propose

            return await propose(session, self.record, self.actions, name, arguments)
        if name in self.memory:
            from .assistant_memory import call_tool as call_memory_tool

            return await call_memory_tool(session, self.record, name, arguments)
        from ..knowledge.backends.base import is_external
        from .conversation_knowledge import LIST_TOOL, listed_bases, serve
        from .conversation_signals import note_citations

        cited: list[dict[str, str]] = []
        reader = None
        if any(is_external(b) for b in self.knowledge):
            from ..knowledge.principals import reader_of_user

            # An external index shows a person the documents their permissions allow (ADR 0291).
            reader = await reader_of_user(session, self.record.org_id, self.record.user_id)
        text = await serve(session, self.knowledge, name, arguments, cited, self.restrict, reader)
        await note_citations(session, self.record, cited)
        from .conversation_web import note_bases_read, taint_from_reads

        taint_from_reads(self.record, self.knowledge, cited)
        if name == LIST_TOOL:
            # A listing cites nothing, but a restricted base's titles and paths are its content (ADR 0114).
            note_bases_read(self.record, listed_bases(text, [b for b in self.knowledge if b.restricted]))
        return text


async def conversation_extras(
    session: AsyncSession,
    record: AgentSessionRecord,
    messages: list[dict[str, Any]],
    mentions: Sequence[Mapping[str, Any]] = (),
) -> ConversationExtras:
    """The turn's extra tools; at the start of a conversation, what is remembered is injected as data, and
    a conversation that reads knowledge is told to cite it. Outside an assistant's conversation: none."""
    from .assistant_memory import conversation_spaces, injection_text, tool_definitions
    from .conversation_knowledge import installation_bases, with_citation_rule

    extras = ConversationExtras(record)
    from .conversation_tasks import offered

    extras.tasks = await offered(session, record)
    from .conversation_launches import offered as offered_launches

    extras.launches = await offered_launches(session, record)
    from .conversation_applications import offered as offered_applications
    from .conversation_decision_drafts import offered as offered_drafts
    from .conversation_documents import offered as offered_artifacts
    from .conversation_platform import offered as offered_platform
    from .conversation_project_proposals import offered as offered_project_proposals
    from .conversation_skill_proposals import offered as offered_skill_proposal
    from .conversation_work_items import offered as offered_work_item

    extras.platform = {
        **offered_platform(record),
        **await offered_work_item(session, record),
        **await offered_project_proposals(session, record),
        **await offered_skill_proposal(session, record),
        **await offered_drafts(session, record),
        **await offered_applications(session, record),
    }
    extras.artifacts = await offered_artifacts(session, record)
    from .conversation_run_traces import offered as offered_traces

    extras.traces = await offered_traces(session, record)
    from .conversation_skills import offered as offered_skills

    extras.skills, extras.named_skills = await offered_skills(session, record, messages, mentions)
    from .conversation_open_object import offered as offered_named

    extras.named = await offered_named(session, record)
    from .conversation_origin import bound_project_id, writes_allowed

    if not writes_allowed(record) or bound_project_id(record) is not None:
        # A project-bound discussion offers no task either: `run_task` starts work as the person, whole.
        # S63-48: a discussion opened with a read-only token proposes nothing on the platform.
        extras.tasks, extras.launches, extras.platform = {}, {}, {}
    # The readers stay: they change nothing, and they read through `person_of`, so the origin narrows them.
    from . import conversation_platform_reads as reads

    extras.reads, extras.titles = await reads.offered_with_titles(session, record)
    if extras.reads:
        extras.focus = await reads.focus_card(session, record)
        from .conversation_decision_drafts import DRAFT_DECISION, waiting_note

        if DRAFT_DECISION in extras.platform and extras.focus is not None:
            # ADR 0283: which requests wait is said here, in the card that comes last, not in the tool. An
            # organisation's discussion has no card (S63-94: the model brought up what waited): it reads
            # them with `platform_get_pending_decision`, which the description names.
            extras.focus = reads.add_to_card(extras.focus, await waiting_note(session, record))
    # S63-05: an assistant's conversation reads the knowledge of its installation, and of no other.
    extras.knowledge = list(await installation_bases(session, record))
    from .discussion_files import restriction

    held = await restriction(session, record)
    if held is not None:
        # S63-69: this discussion's files, through the same tools, and no other document of the person's base.
        base, documents = held
        extras.knowledge.append(base)
        extras.restrict[base.id] = documents
    if extras.knowledge:
        with_citation_rule(messages)
    spaces = await conversation_spaces(session, record)
    if spaces is not None:
        defs = tool_definitions(spaces)
        extras.memory = {d["name"]: LoopTool(d["name"], d["description"], d["parameters"]) for d in defs}
    if extras.memory and not any(m.get("role") == "user" for m in messages):
        text = await injection_text(session, record)
        if text:
            at = 1 if messages and messages[0].get("role") == "system" else 0
            messages.insert(at, {"role": "system", "content": text})
    return extras
