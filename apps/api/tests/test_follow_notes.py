"""A discussion follows what it started (S63-65): notes when read, `followed_waiting`, `followed_changed`.

The work item is filed by a `ConversationAction` of status `executed` whose result carries `work_item_id`
(what S63-61 and the launches write). Reading the discussion appends one note per change and costs no model
call; the list says what waits and what changed, writing nothing; an item the person cannot read is silent.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.services.conversation_follow import is_note

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import AUDIENCE, install, installation_id, set_groups
from .kits.conversations import _open, _record
from .kits.published_workflow import publish_simple_workflow
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

ME = "/api/v1/me/conversations"
ADMIN = "admin@northwind.dev"
READER = "reader@northwind.dev"


async def _item(client: AsyncClient, project: dict[str, Any], offline: Path) -> dict[str, Any]:
    await install(client, offline)
    await _agent(client)
    await publish_simple_workflow(client, project)
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Late supplier"}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _filed(email: str, item_id: str) -> str:
    """A discussion of `email` that started the work item, as a confirmed proposal records it (and as
    `start_following` remembers it)."""
    from tranibor_api.db.models import AgentSessionRecord, ConversationAction, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_follow import start_following

    await set_groups(email, [AUDIENCE])
    conversation = await _open("northwind", email, installation_id=await installation_id())
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        item = await session.get(WorkItem, item_id)
        assert record is not None and item is not None
        session.add(
            ConversationAction(
                org_id=record.org_id,
                conversation_id=record.id,
                user_id=record.user_id or "",
                need="tranibor",
                operation="propose_work_item",
                arguments={},
                summary="Start Late supplier",
                status="executed",
                result={"work_item_id": item.id, "work_item_key": item.tracker_key},
            )
        )
        await start_following(session, record, item)
    return conversation


async def _move(item_id: str, *, state: str | None = None, ask: bool = False, **fields: Any) -> None:
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        if state is not None:
            row.state = state
        for name, value in fields.items():
            setattr(row, name, value)
        if ask:
            session.add(
                HumanRequest(
                    work_item_id=row.id,
                    project_id=row.project_id,
                    kind="approval",
                    payload={},
                    requested_at=utcnow(),
                )
            )


async def _notes(client: AsyncClient, conversation: str) -> list[str]:
    body = (await client.get(f"{ME}/{conversation}")).json()
    return [m["content"] for m in body["messages"] if m["role"] == "note"]


async def _row(client: AsyncClient, conversation: str) -> dict[str, Any]:
    items = (await client.get(ME)).json()["items"]
    return next(i for i in items if i["id"] == conversation)


async def test_a_change_is_written_into_the_discussion_once_with_no_model_call(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _item(client, project, offline)
    conversation = await _filed(ADMIN, item["id"])
    before = len(upstream.model.requests)
    assert await _notes(client, conversation) == [], "nothing moved yet: no note"

    await _move(item["id"], state="waiting_legal", ask=True)
    first = await _notes(client, conversation)
    assert first == [f"{item['tracker_key']} moved to waiting_legal [Open]"]
    assert await _notes(client, conversation) == first, "a second read appends nothing"
    assert len(upstream.model.requests) == before, "a note costs no model call"

    record = await _record(conversation)
    told = [m["content"] for m in record.messages if is_note(m)]
    assert told == [f"Note: {first[0]}"], "the next turn reads it as a system message"
    assert record.context["followed"][item["id"]]["seen_state"] == "waiting_legal|open"

    await _move(item["id"], state="done")  # display name "Done"; the request is still open
    assert (await _notes(client, conversation))[-1] == f"{item['tracker_key']} moved to Done [Open]"
    assert len(await _notes(client, conversation)) == 2


async def test_the_row_says_what_waits_and_what_changed_and_the_list_writes_nothing(
    client: AsyncClient, project: dict[str, Any], offline: Path
) -> None:
    item = await _item(client, project, offline)
    conversation = await _filed(ADMIN, item["id"])
    quiet = await _row(client, conversation)
    assert (quiet["followed_waiting"], quiet["followed_changed"]) == (0, 0)

    await _move(item["id"], state="waiting_legal", ask=True)
    loud = await _row(client, conversation)
    assert (loud["followed_waiting"], loud["followed_changed"]) == (1, 1)
    again = await _row(client, conversation)
    assert (again["followed_waiting"], again["followed_changed"]) == (1, 1), "listing records nothing"
    assert [m for m in (await _record(conversation)).messages or [] if is_note(m)] == []

    await client.get(f"{ME}/{conversation}")
    read = await _row(client, conversation)
    assert (read["followed_waiting"], read["followed_changed"]) == (1, 0), "read: still waiting, no news"


async def test_an_item_the_person_cannot_read_is_silent(
    client: AsyncClient, project: dict[str, Any], offline: Path
) -> None:
    item = await _item(client, project, offline)
    await add_member(client, READER, "viewer")
    conversation = await _filed(READER, item["id"])
    await _move(item["id"], state="waiting_legal", ask=True, restricted_knowledge=["no-such-base"])
    await as_user(client, READER)

    assert await _notes(client, conversation) == [], "a closed work item says nothing of itself"
    row = await _row(client, conversation)
    assert (row["followed_waiting"], row["followed_changed"]) == (0, 0)
    assert (await _record(conversation)).context["followed"][item["id"]]["seen_state"] == "inbox|none"

    await _move(item["id"], restricted_knowledge=[])
    assert len(await _notes(client, conversation)) == 1, "readable again: the note says where it stands"


async def test_nothing_is_appended_while_a_turn_holds_the_discussion(
    client: AsyncClient, project: dict[str, Any], offline: Path
) -> None:
    from datetime import timedelta

    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    item = await _item(client, project, offline)
    conversation = await _filed(ADMIN, item["id"])
    await _move(item["id"], state="waiting_legal")
    async with session_scope(orgs="*") as session:
        record = (
            await session.execute(select(AgentSessionRecord).where(AgentSessionRecord.id == conversation))
        ).scalar_one()
        record.turn_lease_until = utcnow() + timedelta(minutes=5)

    assert await _notes(client, conversation) == [], "the turn would overwrite it"
    assert (await _row(client, conversation))["followed_changed"] == 1
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.turn_lease_until = None
    assert len(await _notes(client, conversation)) == 1
