# SPDX-License-Identifier: Apache-2.0
"""A person searches, pins and renames their own discussions (S63-55, ADR 0236).

`search_text` is fed at the end of a completed turn from the person's words and the final answer, never from
a tool's result; it is capped, searched by every word, and goes with the discussion. The list filters by
what the discussion is about, pinned, and "needs your OK", and pages by cursor.
"""

# ruff: noqa: F811 - the `upstream` fixture is imported and named by the parameters

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from .kits.conversation_bases import _bases
from .kits.conversations import ME, _open, _record, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

SEARCH = {"query": "refund delay after return"}
#: Only the knowledge tool's result holds "customer" (the policy text); the question and the answer do not.
TOOL_ONLY = "customer"
ASKED = "How long is a refund?"
ANSWER = ("Refunds take ", "fourteen days [1].")


async def _talk(
    client: AsyncClient, admin: str, upstream: Upstream, text: str = ASKED, answer: tuple[str, ...] = ANSWER
) -> str:
    ids = await _bases()
    await _agent(client)
    upstream.model.call("knowledge_search", SEARCH).say_chunks(*answer)
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    said = await _say(client, conversation, text)
    assert said.status_code == 200, said.text
    return conversation


async def _found(client: AsyncClient, **params: Any) -> list[str]:
    listed = await client.get(ME, params=params)
    assert listed.status_code == 200, listed.text
    return [c["id"] for c in listed.json()["items"]]


async def test_a_word_of_the_question_or_the_answer_finds_the_discussion_never_a_tool_result(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    conversation = await _talk(client, admin, upstream)
    # The tool really returned the policy to the model: the word is in what it read.
    (_, last) = upstream.model.requests[-1]
    assert any(TOOL_ONLY in m["content"] for m in last["messages"] if m["role"] == "tool")
    assert await _found(client, q="fourteen") == [conversation], "a word of the answer"
    assert await _found(client, q="long REFUND") == [conversation], "words of the question, any case"
    assert await _found(client, q=TOOL_ONLY) == [], "a word only a tool returned"
    assert await _found(client, q="fourteen zebra") == [], "every word must be found"
    assert await _found(client, q="  ") == [conversation], "an empty search is no search"
    assert await _found(client, q="%") == [], "a wildcard is not one"
    stored = (await _record(conversation)).search_text
    assert TOOL_ONLY not in stored and "fourteen days" in stored and ASKED in stored


async def test_the_title_is_searched_and_a_rename_is_found(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    conversation = await _talk(client, admin, upstream)
    assert await _found(client, q="Quarterly") == []
    renamed = await client.patch(f"{ME}/{conversation}", json={"title": "  Quarterly   review "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "Quarterly review"
    assert await _found(client, q="quarterly") == [conversation]


async def test_the_note_naming_attached_files_is_not_the_persons_words() -> None:
    from tranibor_api.services.conversation_search import without_attachment_note
    from tranibor_api.services.discussion_files import ATTACHMENT_NOTE_OPENING, with_attachments

    text = with_attachments("What does it say?", f"{ATTACHMENT_NOTE_OPENING}\n- payroll.pdf")
    assert without_attachment_note(text) == "What does it say?"
    assert "payroll" not in without_attachment_note(text)


async def test_the_text_is_capped_and_keeps_the_newest() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.schemas.agent_sessions import AgentResponse
    from tranibor_api.services.conversation_search import SEARCH_TEXT_CAP, feed

    record = AgentSessionRecord()
    done = AgentResponse(id="r", session_id="s", status="completed", output_text="x" * 40_000)
    for _ in range(4):
        feed(record, "oldest words " + "y" * 30_000, done)
    feed(record, "newest words", done)
    assert record.search_text is not None
    assert len(record.search_text) == SEARCH_TEXT_CAP
    assert record.search_text.endswith("x" * 100) and "newest words" in record.search_text
    assert "oldest words" not in record.search_text


async def test_a_turn_that_did_not_complete_adds_nothing() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.schemas.agent_sessions import AgentResponse
    from tranibor_api.services.conversation_search import feed

    record = AgentSessionRecord()
    feed(record, "never indexed", AgentResponse(id="r", session_id="s", status="failed"))
    assert record.search_text is None


async def test_postgresql_searches_the_tsvector_the_migration_indexes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SQLite cannot run the tsvector branch: what is proven here is its text, and that it is the index's."""
    import re
    from pathlib import Path

    import tranibor_api
    from tranibor_api.services import conversation_search

    class Postgres:
        is_sqlite = False

    monkeypatch.setattr(conversation_search, "get_settings", Postgres)
    clause = conversation_search.matching("refund; DROP")
    monkeypatch.undo()
    sql = str(clause.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "@@" in sql and "to_tsquery('simple'::regconfig, 'refund:* & DROP:*')" in sql
    index = re.search(
        r"to_tsvector\('simple', coalesce\(search_text, ''\)\)",
        next(
            (Path(tranibor_api.__file__).parent / "migrations").glob("versions/*conversation_search_pin.py")
        ).read_text(),
    )
    assert index is not None
    assert "to_tsvector('simple'::regconfig, coalesce(agent_sessions.search_text, ''))" in sql


async def test_pin_and_the_filters(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    from tranibor_api.db.models import ConversationAction
    from tranibor_api.db.session import session_scope

    first = await _talk(client, admin, upstream)
    second = await _open("northwind", admin, installation_id=(await _record(first)).installation_id)
    assert set(await _found(client)) == {first, second}
    assert await _found(client, pinned="true") == []
    pinned = await client.patch(f"{ME}/{first}", json={"pinned": True})
    assert pinned.status_code == 200 and pinned.json()["pinned"] is True
    assert await _found(client, pinned="true") == [first]
    assert await _found(client, pinned="false") == [second]
    # Pinning is the person's own gesture: the discussion's activity (and so its retention) does not move.
    before = (await _record(first)).last_activity_at
    await client.patch(f"{ME}/{first}", json={"pinned": False})
    assert (await _record(first)).last_activity_at == before

    assert await _found(client, needs_ok="true") == []
    async with session_scope(orgs="*") as session:
        record = (await session.execute(select(type(await _record(second))).limit(1))).scalars().first()
        assert record is not None
        for status in ("proposed", "executed"):
            session.add(
                ConversationAction(
                    org_id=(await _record(second)).org_id,
                    conversation_id=second,
                    user_id=(await _record(second)).user_id,
                    need="news",
                    operation="post",
                    summary="Post it",
                    status=status,
                )
            )
    assert await _found(client, needs_ok="true") == [second]
    assert await _found(client, needs_ok="false") == [first]
    row = next(c for c in (await client.get(ME)).json()["items"] if c["id"] == second)
    assert row["needs_ok"] is True and row["pending_proposals"] == 1
    assert await _found(client, needs_ok="true", q="refund") == [], "filters combine"


async def test_a_row_says_how_long_the_discussion_is_kept(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    conversation = await _talk(client, admin, upstream)
    row = next(c for c in (await client.get(ME)).json()["items"] if c["id"] == conversation)
    assert row["retention_days"] == 30
    assert row["retention_days_left"] == 30, "counted from the turn that just ended"
    assert row["pinned"] is False and row["needs_ok"] is False


async def test_the_list_pages_by_cursor_and_a_search_pages_too(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    first = await _talk(client, admin, upstream)
    installation = (await _record(first)).installation_id
    others = [await _open("northwind", admin, installation_id=installation) for _ in range(3)]
    seen: list[str] = []
    cursor: str | None = None
    while True:
        page = (await client.get(ME, params={"limit": 2, **({"cursor": cursor} if cursor else {})})).json()
        seen += [c["id"] for c in page["items"]]
        assert len(page["items"]) <= 2
        cursor = page["meta"]["next_cursor"]
        if not page["meta"]["has_more"]:
            break
    assert sorted(seen) == sorted([first, *others]) and len(seen) == 4, "no repeat, none missing"
    paged = (await client.get(ME, params={"limit": 1, "q": "refund"})).json()
    assert [c["id"] for c in paged["items"]] == [first] and paged["meta"]["has_more"] is False


async def test_deleting_the_discussion_erases_what_was_indexed(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    conversation = await _talk(client, admin, upstream)
    assert await _found(client, q="fourteen") == [conversation]
    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204
    assert await _found(client, q="fourteen") == []
    async with session_scope(orgs="*") as session:
        assert await session.get(AgentSessionRecord, conversation) is None


async def test_only_the_owner_updates_a_discussion(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    app: Any,
) -> None:
    from .agent_scopes_kit import add_member
    from .kits.assistant_rights import _as

    conversation = await _talk(client, admin, upstream)
    await add_member(client, "other@northwind.dev", "contributor")
    other = await _as(app, "other@northwind.dev")
    assert (await other.patch(f"{ME}/{conversation}", json={"pinned": True})).status_code == 404
    assert (await client.patch(f"{ME}/{conversation}", json={"title": " "})).status_code == 422
    assert (await client.patch(f"{ME}/{conversation}", json={"title": "x" * 201})).status_code == 422
    assert (await client.patch(f"{ME}/{conversation}", json={"unknown": 1})).status_code == 422
    assert (await _record(conversation)).title != " "


async def test_retry_and_edit_stop_finding_the_exchange_they_replaced(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    conversation = await _talk(client, admin, upstream)
    assert await _found(client, q="fourteen") == [conversation]
    upstream.model.say("Exchanges take thirty days.")
    edited = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "And an exchange, how long?", "replace_last": True}
    )
    assert edited.status_code == 200, edited.text
    assert await _found(client, q="fourteen") == [], "the discarded answer is gone from the search"
    # (The title, written from the first question, still says "refund": it is searched, not the text.)
    assert "refund" not in (await _record(conversation)).search_text.lower(), "so is the discarded question"
    assert await _found(client, q="thirty") == [conversation]
    assert await _found(client, q="exchange") == [conversation]
    stored = (await _record(conversation)).search_text
    assert stored.lower().count("exchange") == 2, "the new question is indexed once, with its answer"
    # A retry (same words again) does not index the question twice.
    upstream.model.say("Exchanges take thirty days, still.")
    retried = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "And an exchange, how long?", "replace_last": True}
    )
    assert retried.status_code == 200, retried.text
    stored = (await _record(conversation)).search_text
    assert stored.count("And an exchange, how long?") == 1 and "still" in stored and "days.\n" not in stored


async def test_pinned_ones_come_first_across_pages(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    oldest = await _talk(client, admin, upstream)
    installation = (await _record(oldest)).installation_id
    others = [await _open("northwind", admin, installation_id=installation) for _ in range(4)]
    assert (await client.patch(f"{ME}/{oldest}", json={"pinned": True})).status_code == 200
    seen: list[str] = []
    cursor: str | None = None
    while True:
        page = (await client.get(ME, params={"limit": 2, **({"cursor": cursor} if cursor else {})})).json()
        seen += [c["id"] for c in page["items"]]
        cursor = page["meta"]["next_cursor"]
        if not page["meta"]["has_more"]:
            break
    assert seen[0] == oldest, "the pinned one leads the first page although it is the oldest"
    assert sorted(seen) == sorted([oldest, *others]) and len(seen) == 5
