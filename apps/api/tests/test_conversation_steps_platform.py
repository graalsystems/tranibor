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
        (2, "Tickets waiting for a person in Billing API"),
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
    # The titles the server words itself are said by the console in the person's language (E): read back,
    # each carries its catalogue key; `title` stays as the English fallback.
    assert [(s["title_key"], s["params"]) for s in shown["sources"]] == [
        ("ask.source.whats_waiting", None),
        ("ask.source.tickets_waiting_in", {"project": "Billing API"}),
    ]


async def test_the_decisions_waiting_for_the_person_are_a_numbered_source_counted_and_in_plain_words(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94, after the adversarial review: `platform_get_pending_decision` without a ticket (an
    organisation discussion) lists the decisions waiting for the person. That read is a numbered source
    like any other, the tickets and project it lists count in the reach, and it says each kind and the
    project in words, never `scope_change` or the `org:slug` key, in the list and in the one request."""
    from sqlalchemy import update
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    await installed(client, offline)
    await person(client)
    item = await _item(project["id"], "REC-13", "Late supplier", waiting=True)
    async with session_scope() as session:
        await session.execute(
            update(HumanRequest).where(HumanRequest.work_item_id == item).values(kind="scope_change")
        )
    conversation = await about(PERSON, ("organisation", None))
    upstream.model.call("platform_get_pending_decision", {}).call(
        "platform_get_pending_decision", {"work_item": "REC-13"}
    ).say("REC-13 waits for you [1][2].")
    await as_user(client, PERSON)
    answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "What decisions wait for me?"})
    assert answer.status_code == 200, answer.text

    body = answer.json()
    assert [(s["n"], s["title"]) for s in body["sources"]] == [
        (1, "Decisions waiting for you"),
        (2, "REC-13 — Late supplier"),
    ], body["sources"]
    assert body["sources"][0]["url"].endswith("/inbox")
    assert body["reach"]["work_items"] == 1 and body["reach"]["projects"] == 1, body["reach"]
    listed, one = tool_messages(upstream)
    assert listed.startswith("[1] <platform_result") and one.startswith("[2] <platform_result")
    assert "- Billing API REC-13 (a change of scope to approve): Late supplier" in listed, listed
    assert "REC-13 waits for you (a change of scope to approve);" in one, one
    for said in (listed, one):
        assert "scope_change" not in said and "northwind:billing-api" not in said, said

    read = (await client.get(f"{ME}/{conversation}")).json()
    shown = next(m for m in read["messages"] if m["role"] == "assistant")
    assert [s["n"] for s in shown["sources"]] == [1, 2]
    assert shown["reach"]["work_items"] == 1 and shown["reach"]["projects"] == 1, shown["reach"]


async def test_a_ticket_listed_but_not_served_does_not_count_in_the_reach(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94, after the adversarial review: a search lists a ticket marked by a base the person was not
    granted (ADR 0114, "listed, not served"). The person did not read it: it is absent from what the model
    reads and from the reach of the turn, as answered and as read back."""
    from sqlalchemy import update
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await installed(client, offline)
    await person(client)
    await _item(project["id"], "REC-13", "Late supplier", waiting=False)
    hidden = await _item(project["id"], "REC-14", "Hidden payroll", waiting=False)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(WorkItem).where(WorkItem.id == hidden).values(restricted_knowledge=["payroll-secret"])
        )
    conversation = await about(PERSON, ("organisation", None))
    upstream.model.call("platform_search_work_items", {}).say("One ticket [1].")
    await as_user(client, PERSON)
    answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "Which tickets?"})
    assert answer.status_code == 200, answer.text

    (searched,) = tool_messages(upstream)
    assert "REC-13" in searched and "REC-14" not in searched, searched
    body = answer.json()
    assert body["reach"]["work_items"] == 1 and body["reach"]["projects"] == 1, body["reach"]
    read = (await client.get(f"{ME}/{conversation}")).json()
    shown = next(m for m in read["messages"] if m["role"] == "assistant")
    assert shown["reach"]["work_items"] == 1, shown["reach"]


async def _journal(conversation: str) -> list[tuple[str, Any]]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return [
            (t, p)
            for t, p in (
                await session.execute(
                    select(AgentSessionEvent.type, AgentSessionEvent.payload).where(
                        AgentSessionEvent.session_id == conversation, AgentSessionEvent.type.like("turn.%")
                    )
                )
            ).all()
        ]


async def test_a_list_read_is_titled_in_plain_words_and_never_journals_the_persons_query(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94, after review: a search's source is titled without the words of the person's question (the
    source is journaled, and a journal row holds labels, never content, ADR 0235 §5 / ADR 0236 §3), and a
    project's sources say its name, never its `org:slug` key (ADR 0236 §6)."""
    await installed(client, offline)
    await person(client)
    await _item(project["id"], "REC-13", "Late supplier", waiting=False)
    conversation = await about(PERSON, ("organisation", None))
    secret = "jane.doe@example.com"
    upstream.model.call("platform_search_work_items", {"query": "supplier"}).call(
        "platform_search_work_items", {"query": secret}
    ).call("platform_project_overview", {"project": "northwind:billing-api"}).call(
        "platform_describe_workflow", {"project": "northwind:billing-api"}
    ).call("platform_list_workflows", {"query": secret}).say("Here [1][2][3][4][5].")
    await as_user(client, PERSON)
    seen = await _stream(client, conversation, ["steps", "sources"])

    titles = [e[2]["title"] for e in seen if e[1] == "source"]
    expected = [
        "Ticket found: REC-13",
        "No ticket found in Billing API",
        "Project Billing API",
        "How Billing API works",
        "No workflow found",
    ]
    assert titles == expected, titles
    assert not any("northwind:" in t for t in titles), "no `org:slug` key shown to the person"
    journal = await _journal(conversation)
    assert [p["title"] for t, p in journal if t == "turn.source"] == titles
    for _, payload in journal:
        assert "supplier" not in str(payload) and secret not in str(payload), payload
    read = (await client.get(f"{ME}/{conversation}")).json()
    shown = next(m for m in read["messages"] if m["role"] == "assistant")
    assert [s["title"] for s in shown["sources"]] == titles
    keyed = [
        ("ask.source.ticket_found", {"key": "REC-13"}),
        ("ask.source.no_ticket_found_in", {"project": "Billing API"}),
        ("ask.source.project", {"project": "Billing API"}),
        ("ask.source.workflow_of", {"project": "Billing API"}),
        ("ask.source.no_workflow_found", None),
    ]
    assert all("/p/billing-api" in s["url"] or s["url"].endswith("/projects") for s in shown["sources"])
    assert [(s["title_key"], s["params"]) for s in shown["sources"]] == keyed, "said in the person's language"
    assert [(e[2]["title_key"], e[2]["params"]) for e in seen if e[1] == "source"] == keyed
    assert secret not in str(shown["sources"]) and "supplier" not in str(shown["sources"])


async def test_the_tickets_a_changes_read_lists_count_in_the_reach(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94, after review: "what changed this week" cites [1] for the tickets it lists; they count in the
    reach (a changes row names its ticket by id, `work_item_id`), not 0 tickets reached."""
    from datetime import timedelta

    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await installed(client, offline)
    await person(client)
    first = await _item(project["id"], "REC-13", "Late supplier", waiting=False)
    second = await _item(project["id"], "REC-14", "Early supplier", waiting=False)
    async with session_scope() as session:
        for item in (first, second, first):
            session.add(
                Event(
                    project_id=project["id"],
                    work_item_id=item,
                    type="tranibor.workitem.state_changed",
                    payload={"from": "review", "to": "done"},
                    ts=utcnow() - timedelta(hours=1),
                )
            )
    conversation = await about(PERSON, ("organisation", None))
    upstream.model.call("platform_whats_changed", {}).say("Two tickets moved [1].")
    await as_user(client, PERSON)
    answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "What changed this week?"})
    assert answer.status_code == 200, answer.text

    body = answer.json()
    assert [s["title"][:18] for s in body["sources"]] == ["What changed since"], body["sources"]
    (changes,) = body["sources"]
    assert changes["title_key"] == "ask.source.changes_since"
    assert changes["title"] == f"What changed since {changes['params']['since']}"
    assert body["reach"]["work_items"] == 2 and body["reach"]["projects"] == 1, body["reach"]


async def test_a_project_discussion_says_states_kinds_and_the_project_in_words_never_their_codes(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94, after review: the card of a project discussion, its overview and its changes give the model
    the project's name and each state and kind in words. A code (`needs_human`, `scope_change`) or the
    `org:slug` key there is what the model reads back to the person (seen on dev 2026-12-03)."""
    from datetime import timedelta

    from sqlalchemy import update
    from tranibor_api.db.models import Event, HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await installed(client, offline)
    await person(client)
    stale = await _item(project["id"], "REC-13", "Late supplier", waiting=True)
    moved = await _item(project["id"], "REC-14", "Early supplier", waiting=False)
    async with session_scope() as session:
        await session.execute(
            update(WorkItem)
            .where(WorkItem.id == stale)
            .values(state="needs_human", created_at=utcnow() - timedelta(days=30))
        )
        await session.execute(update(WorkItem).where(WorkItem.id == moved).values(state="ready"))
        await session.execute(
            update(HumanRequest).where(HumanRequest.work_item_id == stale).values(kind="scope_change")
        )
        session.add(
            Event(
                project_id=project["id"],
                work_item_id=moved,
                type="tranibor.workitem.state_changed",
                payload={"from": "needs_human", "to": "ready"},
                ts=utcnow() - timedelta(hours=1),
            )
        )
    conversation = await about(PERSON, ("project", project["id"]))
    upstream.model.call("platform_project_overview", {}).call("platform_whats_changed", {}).call(
        "platform_whats_changed", {"work_item": "REC-14"}
    ).call("platform_describe_workflow", {}).say("Done [1][2][3][4].")
    await as_user(client, PERSON)
    answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "How is the project?"})
    assert answer.status_code == 200, answer.text

    (_, opening) = upstream.model.requests[0]
    card = str(opening["messages"][-1]["content"])
    overview, changes, of_ticket, workflow = tool_messages(upstream)
    assert card.startswith("<focus_card>") and "Project Billing API:" in card, card
    assert "1 Needs a human" in card and "[Needs a human]" in card, card
    assert "(a change of scope to approve)" in card, card
    assert overview.split("\n")[2].startswith("Project Billing API: 1 Needs a human, 1 Ready"), overview
    assert '"state": "Needs a human"' in overview and "a change of scope to approve" in overview, overview
    assert "REC-14: Needs a human → Ready" in changes and " in Billing API since " in changes, changes
    assert "REC-14: Needs a human → Ready" in of_ticket, "a ticket's own changes too"
    # After the second adversarial review: how the project works says its states in words too.
    assert " of Billing API, starting at “" in workflow and "- Needs a human → " in workflow, workflow
    for said in (card, overview, changes, of_ticket, workflow):
        assert "needs_human" not in said and "scope_change" not in said, said
        assert "northwind:billing-api" not in said, "a project is named, never by its `org:slug` key"


async def test_a_ticket_card_names_its_project_and_says_its_state_changes_in_words(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94, after review: the card of a ticket discussion, rewritten by this story, says the project's
    name and each state change of the ticket's last events in words, never the codes or `org:slug`."""
    from datetime import timedelta

    from sqlalchemy import update
    from tranibor_api.db.models import Event, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await installed(client, offline)
    await person(client)
    item = await _item(project["id"], "REC-14", "Early supplier", waiting=False)
    async with session_scope() as session:
        await session.execute(update(WorkItem).where(WorkItem.id == item).values(state="ready"))
        session.add(
            Event(
                project_id=project["id"],
                work_item_id=item,
                type="tranibor.workitem.state_changed",
                payload={"from": "needs_human", "to": "ready"},
                ts=utcnow() - timedelta(hours=1),
            )
        )
    conversation = await about(PERSON, ("work_item", item))
    upstream.model.say("Ready.")
    await as_user(client, PERSON)
    answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "Where is it?"})
    assert answer.status_code == 200, answer.text

    (_, opening) = upstream.model.requests[0]
    card = str(opening["messages"][-1]["content"])
    assert "Ticket REC-14 — Early supplier (Billing API); state: Ready" in card, card
    assert "state changed: Needs a human → Ready" in card, card
    assert "needs_human" not in card and "northwind:billing-api" not in card, card


async def test_a_ticket_read_and_its_card_say_what_waits_and_each_event_in_words_never_their_codes(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-94, after the second adversarial review: `platform_get_work_item`, the read a discussion makes
    most, said `waiting for a person (scope_change)` and gave its timeline as `"kind": "state_change"`,
    `"title": "ready → needs_human"` and `human request: scope_change`; the ticket card said a decision event
    as `decision: human request: scope_change`. Both now say what waits, each state change and each
    decision in words: in an organisation discussion's read and on a ticket discussion's card."""
    from datetime import timedelta

    from sqlalchemy import update
    from tranibor_api.db.models import Event, HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await installed(client, offline)
    await person(client)
    item = await _item(project["id"], "REC-14", "Early supplier", waiting=True)
    async with session_scope() as session:
        await session.execute(update(WorkItem).where(WorkItem.id == item).values(state="needs_human"))
        await session.execute(
            update(HumanRequest).where(HumanRequest.work_item_id == item).values(kind="scope_change")
        )
        session.add(
            HumanRequest(
                work_item_id=item,
                project_id=project["id"],
                kind="approval",
                payload={"question": "Merge?"},
                requested_at=utcnow() - timedelta(hours=3),
                decided_at=utcnow() - timedelta(hours=2),
                decision={"kind": "approve"},
            )
        )
        session.add(
            Event(
                project_id=project["id"],
                work_item_id=item,
                type="tranibor.workitem.state_changed",
                payload={"from": "ready", "to": "needs_human"},
                ts=utcnow() - timedelta(minutes=30),
            )
        )

    organisation = await about(PERSON, ("organisation", None))
    upstream.model.call("platform_get_work_item", {"work_item": "REC-14"}).say("REC-14 waits [1].")
    await as_user(client, PERSON)
    answer = await client.post(f"{ME}/{organisation}/messages", json={"input": "Where is REC-14?"})
    assert answer.status_code == 200, answer.text
    (read,) = tool_messages(upstream)
    assert "waiting for a person (a change of scope to approve): decide at" in read, read
    assert '"event": "state changed: Ready → Needs a human"' in read, read
    assert '"event": "waiting for a person: a change of scope to approve"' in read, read
    assert '"event": "a person decided: approved"' in read, read

    ticket = await about(PERSON, ("work_item", item))
    upstream.model.say("It waits.")
    answer = await client.post(f"{ME}/{ticket}/messages", json={"input": "Where is it?"})
    assert answer.status_code == 200, answer.text
    card = str(upstream.model.requests[-1][1]["messages"][-1]["content"])
    assert "state changed: Ready → Needs a human" in card, card
    assert "waiting for a person: a change of scope to approve" in card, card

    for said in (read, card):
        for code in ("scope_change", "needs_human", "state_change", "human request", "decision:"):
            assert code not in said, f"{code!r} in {said}"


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
    # S63-126: additive `summary_phrase`, the keyed plain title (an old client ignores it)
    assert proposals == [
        {
            "action_id": action["id"],
            "summary": action["summary"],
            "summary_phrase": action["summary_phrase"],
        }
    ]
    assert action["summary_phrase"]["key"] == "title.item_action.pause"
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
