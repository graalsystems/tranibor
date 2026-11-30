# SPDX-License-Identifier: Apache-2.0
"""One booking path for every tool call of a conversation (S63-41, synthesis section 5.3).

A connector's call and one of the conversation's own tools (knowledge, memory, launch, task) are booked by
`conversation_booking.book_call`: the injection guard, a ledger line with the installation and the person,
the `tool.called` event and the reads journal. The cap counts the turn, not the conversation.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.conversations import _open, _record, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import INJECTION, Upstream, _agent, _policy, upstream  # noqa: F401
from .test_conversation_knowledge import _bases, _tool_results

# The installation of these tests is a row, not a plugin: its readiness is not their subject.
pytestmark = pytest.mark.usefixtures("synthetic_installation")


@dataclass
class _Extras:
    """The conversation's own tools, as `ConversationExtras` serves them, with a scripted answer."""

    answer: str = "done"
    actions: dict[str, Any] = field(default_factory=dict)

    async def call(self, session: Any, name: str, arguments: dict[str, Any]) -> str:
        return self.answer


async def _book(
    conversation: str, name: str, arguments: dict[str, Any], extras: _Extras, *, turn_calls: int = 0
) -> str:
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_booking import call_extra

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        project = await session.get(Project, record.project_id)
        assert project is not None
        return await call_extra(
            session,
            record,
            project,
            extras,  # type: ignore[arg-type]
            name,
            arguments,
            turn_calls=turn_calls,
        )


async def _lines(conversation: str) -> dict[str, Any]:
    from tranibor_api.db.models import AgentSessionRecord, AssistantRead, CostLedger, Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        ledger = (
            await session.execute(select(CostLedger).where(CostLedger.session_id == conversation))
        ).scalars()
        events = (await session.execute(select(Event).where(Event.subject == conversation))).scalars()
        reads = (
            await session.execute(select(AssistantRead).where(AssistantRead.conversation_id == conversation))
        ).scalars()
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        return {
            "ledger": [(r.kind, r.provider, r.model, r.installation_id, r.user_id) for r in ledger],
            "events": [(e.type, e.payload.get("tool"), e.payload.get("status_code")) for e in events],
            "reads": [(r.need, r.operation, r.subject_type, r.subject_key) for r in reads],
            "tool_calls": record.tool_calls,
            "installation": record.installation_id,
            "user": record.user_id,
        }


async def _conversation(client: AsyncClient, admin: str) -> str:
    ids = await _bases()
    await _agent(client)
    return await _open("northwind", admin, installation_id=ids["installation"])


async def _own_policy(client: AsyncClient, conversation: str, **sections: dict[str, Any]) -> None:
    """The policy of the project the conversation runs in: the person's personal space."""
    await _policy(client, {"id": (await _record(conversation)).project_id}, **sections)


@pytest.mark.parametrize(
    ("name", "arguments", "need", "subject"),
    [
        ("knowledge_get", {"document_id": "doc-1"}, "knowledge", ("document", "doc-1")),
        ("memory_search", {"space": "notes", "query": "private words"}, "memory", ("memory_space", "notes")),
        ("run_task", {"task": "morning_brief"}, "task", ("task", "morning_brief")),
    ],
)
async def test_an_extra_call_is_on_the_ledger_in_the_events_and_in_the_reads_journal(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    name: str,
    arguments: dict[str, Any],
    need: str,
    subject: tuple[str, str],
) -> None:
    conversation = await _conversation(client, admin)
    told = await _book(conversation, name, arguments, _Extras("a result nobody journals"))
    assert told == "a result nobody journals", "an answer with nothing to say is handed back as it is"
    seen = await _lines(conversation)
    assert seen["ledger"] == [("tool", "conversation", name, seen["installation"], seen["user"])]
    assert seen["installation"] and seen["user"], "the line names the installation and the person"
    assert seen["events"] == [("tranibor.tool.called", name, 200)]
    assert seen["reads"] == [(need, name, *subject)], "the subject, never the content"
    assert "private words" not in str(seen["reads"])
    assert seen["tool_calls"] == 1, "the running total of the conversation"


async def test_a_launch_is_booked_but_its_reads_line_is_the_launchs_own(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    conversation = await _conversation(client, admin)
    await _book(conversation, "launch__review", {"title": "t"}, _Extras())
    seen = await _lines(conversation)
    assert [row[2] for row in seen["ledger"]] == ["launch__review"]
    assert seen["events"] == [("tranibor.tool.called", "launch__review", 200)]
    assert seen["reads"] == [], "`conversation_launches` writes the line, with the work item: not twice"


async def test_a_turn_that_calls_knowledge_books_every_call(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream
) -> None:
    """Through `respond`: the wrapper around `extras.call` is what books a call the model made."""
    conversation = await _conversation(client, admin)
    upstream.model.call("knowledge_search", {"query": "refund delay"}).call(
        "knowledge_search", {"query": "refund delay"}
    ).say("Fourteen days.")
    answer = await _say(client, conversation, "How long is a refund?")
    assert answer.status_code == 200, answer.text
    seen = await _lines(conversation)
    tools = [row[:3] for row in seen["ledger"] if row[0] == "tool"]  # the model calls are on it too
    assert tools == [("tool", "conversation", "knowledge_search")] * 2
    assert [e[1] for e in seen["events"] if e[0] == "tranibor.tool.called"] == ["knowledge_search"] * 2
    assert [r[:2] for r in seen["reads"]] == [("knowledge", "knowledge_search")] * 2
    assert seen["tool_calls"] == 2


async def test_a_result_the_guard_blocks_is_withheld_with_a_451(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    conversation = await _conversation(client, admin)
    await _own_policy(client, conversation, sandbox={"prompt_injection": "block"})
    told = await _book(conversation, "knowledge_get", {"document_id": "d"}, _Extras(INJECTION))
    assert told.startswith("FAILED (status 451)")
    assert "withheld: suspected injection" in told and INJECTION not in told
    seen = await _lines(conversation)
    assert ("tranibor.security.injection_suspected", "knowledge_get", None) in [
        (t, tool, None) for (t, tool, _) in seen["events"]
    ]
    assert seen["ledger"], "a withheld result was still paid for"


async def test_a_result_the_guard_flags_under_warn_is_handed_back_after_the_notice(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    conversation = await _conversation(client, admin)
    await _own_policy(client, conversation, sandbox={"prompt_injection": "warn"})
    told = await _book(conversation, "knowledge_get", {"document_id": "d"}, _Extras(INJECTION))
    assert told.startswith("The platform flagged this result") and told.endswith(INJECTION)


async def test_a_caller_can_force_the_guard_to_block_whatever_the_policy_says(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_booking import book_call

    conversation = await _conversation(client, admin)
    await _own_policy(client, conversation, sandbox={"prompt_injection": "warn"})
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        kept = await book_call(
            session, record, tool="web_search", provider="web", need="web", status=200, text=INJECTION
        )
        forced = await book_call(
            session,
            record,
            tool="web_search",
            provider="web",
            need="web",
            status=200,
            text=INJECTION,
            guard_mode="block",
        )
    assert kept.status == 200 and kept.text == INJECTION and kept.suspicions
    assert forced.status == 451 and INJECTION not in forced.text


async def _calls_of_a_turn(upstream: Upstream, count: int) -> None:
    for _ in range(count):
        upstream.model.call("knowledge_search", {"query": "refund delay"})
    upstream.model.say("Done.")


def _statuses(upstream: Upstream) -> list[bool]:
    return ["FAILED (status 429)" in told for told in _tool_results(upstream)]


async def test_the_cap_counts_the_turn_not_the_conversation(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _conversation(client, admin)
    await _own_policy(client, conversation, budgets={"tool_calls_per_run": 3})
    for _ in range(2):  # two turns of cap - 1 calls: the conversation made 4, over the cap of 3
        await _calls_of_a_turn(upstream, 2)
        answer = await _say(client, conversation, "How long is a refund?")
        assert answer.status_code == 200, answer.text
        assert not any(_statuses(upstream)), _tool_results(upstream)
    assert (await _lines(conversation))["tool_calls"] == 4


async def test_a_turn_over_the_cap_is_stopped(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _conversation(client, admin)
    await _own_policy(client, conversation, budgets={"tool_calls_per_run": 3})
    await _calls_of_a_turn(upstream, 4)
    answer = await _say(client, conversation, "How long is a refund?")
    assert answer.status_code == 200, answer.text
    assert _statuses(upstream) == [False, False, False, True]
    assert "this turn already called 3 tools (cap 3)" in _tool_results(upstream)[-1]
    assert (await _lines(conversation))["tool_calls"] == 3, "the refused call is not booked"


async def test_the_conversation_keeps_a_ceiling_of_its_own() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_booking import CONVERSATION_CEILING_FACTOR, ceiling_reached

    record = AgentSessionRecord(tool_calls=3 * CONVERSATION_CEILING_FACTOR, kind="conversation")
    assert "ceiling reached" in (ceiling_reached(record, 3, 0) or "")
    record.tool_calls -= 1
    assert ceiling_reached(record, 3, 0) is None
    assert ceiling_reached(record, 0, 99) is None, "no cap, no ceiling"
    # a session with no turns counts its running total against the cap
    assert "this session already called" in (ceiling_reached(record, 3, None) or "")
