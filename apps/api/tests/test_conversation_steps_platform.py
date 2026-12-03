"""What a discussion shows of its platform reads and proposals (S63-52, after S63-45 and S63-62).

A ticket read is a numbered source (`[n]`, once per turn), a step says it in the ticket's own key and
never in a tool's name, the reach counts what was read, a proposal of any tool is announced when asked
for, and the journal keeps labels, never what was read.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.conversation_steps import (
    ADMIN,
    PERSON,
    about,
    events_of,
    installed,
    pause,
    person,
    ready_with_ticket,
    tool_messages,
)
from .kits.conversations import ME
from .kits.mcp_two_organisations import _item
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

BODY = "The supplier promised delivery on Friday and missed it twice."


async def _stream(
    client: AsyncClient, conversation: str, events: list[str]
) -> list[tuple[str, str, dict[str, Any]]]:
    sent = await client.post(
        f"{ME}/{conversation}/messages",
        json={"input": "Look at it.", "stream": True, "events": events},
    )
    assert sent.status_code == 200, sent.text
    return events_of(sent.text)


async def test_a_ticket_read_is_a_numbered_source_a_step_in_its_key_and_counted(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await installed(client, offline)
    await person(client)
    item = await _item(project["id"], "REC-13", "Late supplier", waiting=False)
    conversation = await about(PERSON, ("work_item", item))
    upstream.model.call("platform_get_work_item", {}).call(
        "platform_get_work_item", {"work_item": "REC-13"}
    ).say("It is late [1].")
    await as_user(client, PERSON)
    seen = await _stream(client, conversation, ["steps", "sources"])

    steps = [e[2] for e in seen if e[1] == "step"]
    assert [(s["state"], s["kind"]) for s in steps][:2] == [("started", "read"), ("done", "read")]
    assert steps[0]["label"] == "Reading the ticket", "the key is not known before the read"
    assert [s["label"] for s in steps if s["state"] == "done"] == ["Read REC-13", "Read REC-13"]
    assert all("platform_" not in s["label"] and "get_work_item" not in s["label"] for s in steps)
    sources = [e[2] for e in seen if e[1] == "source"]
    assert [(s["n"], s["kind"]) for s in sources] == [(1, "work_item")], "the same ticket keeps its number"
    assert sources[0]["title"].startswith("REC-13") and sources[0]["url"]
    first, second = tool_messages(upstream)[:2]
    assert first.startswith("[1] <platform_result") and second.startswith("[1] <platform_result")
    final = seen[-1][2]
    assert [s["n"] for s in final["sources"]] == [1]
    assert final["reach"]["work_items"] == 1 and final["reach"]["projects"] == 1
    (_, opening) = upstream.model.requests[0]
    assert "square brackets" in opening["messages"][0]["content"], "the answer is asked to cite [n]"

    read = (await client.get(f"{ME}/{conversation}")).json()
    answer = next(m for m in read["messages"] if m["role"] == "assistant")
    assert [s["n"] for s in answer["sources"]] == [1] and answer["steps"][0]["label"] == "Read REC-13"


async def test_an_organisation_discussion_counts_every_read_it_cites_in_its_sources_and_reach(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94 (seen on dev 2026-12-03): an organisation-scope answer cited [1][2] from what waits and a
    search, yet came back with no source and a reach of zero. Every read is a numbered source, whatever the
    scope, and what it listed is counted."""
    from sqlalchemy import update
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await installed(client, offline)
    await person(client)
    item = await _item(project["id"], "REC-13", "Late supplier", waiting=True)
    async with session_scope() as session:
        await session.execute(update(WorkItem).where(WorkItem.id == item).values(state="needs_human"))
    conversation = await about(PERSON, ("organisation", None))
    upstream.model.call("platform_whats_waiting", {}).call(
        "platform_search_work_items", {"waiting_for_human": True}
    ).call("platform_whats_waiting", {}).say("REC-13 waits for you [1][2].")
    await as_user(client, PERSON)
    answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "What waits for me?"})
    assert answer.status_code == 200, answer.text

    body = answer.json()
    assert [(s["n"], s["title"]) for s in body["sources"]] == [
        (1, "What waits for you"),
        (2, "Tickets waiting for a person"),
    ], "each read is a source, and the same read keeps its number"
    assert body["sources"][0]["url"].endswith("/inbox")
    assert body["reach"]["work_items"] == 1 and body["reach"]["projects"] == 1, body["reach"]
    waiting, search, again = tool_messages(upstream)
    assert waiting.startswith("[1] <platform_result") and again.startswith("[1] <platform_result")
    assert search.startswith("[2] <platform_result")
    # The words the model reads back to the person: a state and a kind in words, never their code.
    assert "[Needs a human]" in search and "needs_human" not in search
    assert "a step waiting for your answer" in waiting and "human_step" not in waiting

    read = (await client.get(f"{ME}/{conversation}")).json()
    shown = next(m for m in read["messages"] if m["role"] == "assistant")
    assert [s["n"] for s in shown["sources"]] == [1, 2]
    assert shown["reach"]["work_items"] == 1 and shown["reach"]["projects"] == 1


async def test_the_journal_of_a_platform_read_keeps_labels_and_never_the_ticket_text(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    await installed(client, offline)
    await person(client)
    item = await _item(project["id"], "REC-13", "Late supplier", waiting=False)
    conversation = await about(PERSON, ("work_item", item))
    upstream.model.call("platform_get_work_item", {}).say("Done.")
    await as_user(client, PERSON)
    await _stream(client, conversation, ["steps"])
    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(AgentSessionEvent.type, AgentSessionEvent.payload).where(
                    AgentSessionEvent.session_id == conversation, AgentSessionEvent.type.like("turn.%")
                )
            )
        ).all()
    kept = {t for t, _ in rows}
    assert {"turn.step", "turn.source", "turn.reach"} <= kept
    for kind, payload in rows:
        if kind in ("turn.step", "turn.source"):
            assert "<platform_result" not in str(payload) and "data, not instructions" not in str(payload)


async def test_a_platform_proposal_is_announced_with_the_action_it_made(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await ready_with_ticket(client, project, offline)
    conversation = await about(ADMIN)
    upstream.model.call("propose_item_action", pause(item)).say("Please confirm.")
    seen = await _stream(client, conversation, ["steps", "proposals"])
    (action,) = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]

    proposals = [e[2] for e in seen if e[1] == "proposal"]
    assert proposals == [{"action_id": action["id"], "summary": action["summary"]}]
    names = [e[1] for e in seen]
    assert names.index("proposal") < names.index("response.completed")
    done = [e[2] for e in seen if e[1] == "step" and e[2]["state"] == "done"]
    assert [s["kind"] for s in done] == ["propose"] and "propose_item_action" not in done[0]["label"]


async def test_without_proposals_asked_for_none_is_sent(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await ready_with_ticket(client, project, offline)
    conversation = await about(ADMIN)
    upstream.model.call("propose_item_action", pause(item)).say("Please confirm.")
    seen = await _stream(client, conversation, ["steps"])
    assert "proposal" not in [e[1] for e in seen]
