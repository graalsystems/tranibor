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

from .agent_scopes_kit import add_member, as_user, make_project
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import AUDIENCE, install, installation_id, set_groups
from .kits.conversations import _open, _record, _say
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


async def _filed(email: str, item_id: str, conversation: str | None = None) -> str:
    """A discussion of `email` (`conversation`, else a new one) that started the work item, as a confirmed
    proposal records it (and as `start_following` remembers it). The tests of the real confirm paths are
    below: this one only writes what they write."""
    from tranibor_api.db.models import AgentSessionRecord, ConversationAction, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_follow import start_following

    if conversation is None:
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
    assert first == [f"{item['tracker_key']} moved to waiting legal [Open]"]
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


# ---- the person's rights at read time: the project right and the organisation, not only the bases ----


async def _bound_to(conversation: str, project_id: str) -> None:
    """The discussion as `ask_assistant` opens it through a token bound to one project (S63-48)."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.origin = {"project_id": project_id, "writes": True}


async def test_an_item_of_a_project_the_discussion_does_not_read_is_silent(
    client: AsyncClient, project: dict[str, Any], offline: Path
) -> None:
    """A discussion a token bound to `reviews` opened reads the person as a member of `reviews` only, as its
    tools do: an item it follows in `billing-api` (open bases, so `readable_ids` lets it through) is kept out
    of the note and the counters by the project right alone; the `reviews` item still speaks.

    Through the console the project right cannot be lost on its own: `my_conversations.mine` wants an
    organisation role, and every organisation role reads every project (`rbac.ROLE_PERMISSIONS`)."""
    item = await _item(client, project, offline)
    reviews = await make_project(client, "reviews")
    await publish_simple_workflow(client, reviews)
    inside = await client.post(f"/api/v1/projects/{reviews['id']}/work-items", json={"title": "Review"})
    assert inside.status_code == 201, inside.text
    conversation = await _filed(ADMIN, item["id"])
    await _filed(ADMIN, inside.json()["id"], conversation)
    await _bound_to(conversation, reviews["id"])
    await _move(item["id"], state="waiting_legal", ask=True)
    await _move(inside.json()["id"], state="waiting_legal")

    row = await _row(client, conversation)
    assert (row["followed_waiting"], row["followed_changed"]) == (0, 1), "only the reviews item counts"
    assert await _notes(client, conversation) == [f"{inside.json()['tracker_key']} moved to waiting legal"]
    assert (await _record(conversation)).context["followed"][item["id"]]["seen_state"] == "inbox|none"


async def _subsidiary(client: AsyncClient) -> dict[str, Any]:
    """A second organisation with a project, the administrator reading both (`two_organisations`, made after
    the assistant is installed: the installation kit expects one organisation)."""
    from tranibor_api import edition

    from .conftest import login

    created = await client.post("/api/v1/orgs", json={"slug": "subsidiary", "name": "The subsidiary"})
    assert created.status_code == 201, created.text
    await login(client, ADMIN)
    other = await client.post(
        "/api/v1/orgs/subsidiary/projects",
        json={"slug": "ledger", "name": "Ledger", "config": {"slug": "ledger", "org": "subsidiary"}},
    )
    assert other.status_code == 201, other.text
    assert edition.is_enterprise()
    return dict(other.json())


async def test_an_item_of_another_organisation_is_silent(
    client: AsyncClient, project: dict[str, Any], offline: Path
) -> None:
    """The person reads both organisations; a northwind discussion holds a subsidiary item id (as a crafted
    or stale `context.followed` would). Only the organisation check keeps it out; the northwind item it also
    follows still speaks, so the read did happen."""
    from tranibor_api import edition

    from .kits.mcp_two_organisations import _item as _foreign_item

    mine = await _item(client, project, offline)
    edition.declare(edition.ENTERPRISE)
    try:
        ledger = await _subsidiary(client)
        foreign = await _foreign_item(ledger["id"], "LED-1", "Ledger close", waiting=False)
        conversation = await _filed(ADMIN, mine["id"])
        await _filed(ADMIN, foreign, conversation)
        assert (await _record(conversation)).context["followed"][foreign]["seen_state"] == "review|none"
        await _move(foreign, state="done", ask=True)
        await _move(mine["id"], state="waiting_legal")

        row = await _row(client, conversation)
        assert (row["followed_waiting"], row["followed_changed"]) == (0, 1), "only the northwind item counts"
        assert await _notes(client, conversation) == [f"{mine['tracker_key']} moved to waiting legal"]
        followed = (await _record(conversation)).context["followed"]
        assert followed[foreign]["seen_state"] == "review|none", "nothing recorded for the other organisation"
    finally:
        edition.reset()


# ---- the seed at filing time, through the real confirm paths (no read between Confirm and the change) ----


async def test_a_confirmed_work_item_proposal_is_followed_from_its_filing(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """Confirmed, then moved straight to a waiting step before anyone reads the discussion (as `tranibor
    decide` confirms from the inbox): the first read says so. Seeded at the first read instead, it would
    take the moved state for the filed one and say nothing."""
    from .kits.conversation_proposals import FORM, _confirm, _conversation, _propose, _set_up

    await _set_up(client, project, offline)
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    confirmed = await _confirm(client, conversation, action)
    assert confirmed.status_code == 200, confirmed.text
    filed = confirmed.json()["result"]
    await _move(filed["work_item_id"], state="waiting_legal", ask=True)

    assert await _notes(client, conversation) == [f"{filed['work_item_key']} moved to waiting legal [Open]"]


async def test_a_confirmed_launch_is_followed_from_its_filing(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from .kits.assistant_launches import LAUNCH, bind_launch, publish_review

    await install(client, offline)
    await publish_review(client, project["id"])
    assert (await bind_launch(client)).status_code == 200
    await _agent(client)
    await set_groups(ADMIN, [AUDIENCE])
    conversation = await _open("northwind", ADMIN, installation_id=await installation_id())
    upstream.model.call(
        f"launch__{LAUNCH}", {"title": "Review of the growth portfolio", "inputs": {"portfolio": "growth"}}
    ).say("I proposed the review; please confirm it.")
    assert (await _say(client, conversation, "Review my growth portfolio.")).status_code == 200
    (action,) = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]
    confirmed = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    filed = confirmed.json()["result"]
    await _move(filed["work_item_id"], state="waiting_legal", ask=True)

    assert await _notes(client, conversation) == [f"{filed['work_item_key']} moved to waiting legal [Open]"]


# ---- the two reviewer's defects: a read is a locked read-modify-write; Retry keeps the notes ----


async def test_a_read_that_started_from_a_stale_record_neither_repeats_a_note_nor_erases_a_message(
    client: AsyncClient, project: dict[str, Any], offline: Path
) -> None:
    """`append_notes` re-reads the row under `FOR UPDATE` (as `claim_turn` does), so a record loaded before
    another read or a turn wrote is not what it writes back. The suite runs on SQLite, where the lock itself
    cannot be observed: what is proved here is the re-read (a stale list would erase `Reply.` and a stale
    context would tell the first change again); the lock is the statement that makes it hold on PostgreSQL."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.conversation_follow import append_notes
    from tranibor_contracts import Role

    item = await _item(client, project, offline)
    conversation = await _filed(ADMIN, item["id"])
    await _move(item["id"], state="waiting_legal", ask=True)
    who = Principal(user_id="u-admin", email=ADMIN, org_roles={"northwind": Role.ORG_ADMIN})

    async with session_scope(orgs="*") as stale:
        seen_before = await stale.get(AgentSessionRecord, conversation)  # loaded before the other read wrote
        assert seen_before is not None and not any(is_note(m) for m in seen_before.messages)
        async with session_scope(orgs="*") as other:
            row = await other.get(AgentSessionRecord, conversation)
            assert row is not None
            assert await append_notes(other, who, row) == 1
            row.messages = [*row.messages, {"role": "assistant", "content": "Reply."}]
        await _move(item["id"], state="done")
        assert await append_notes(stale, who, seen_before) == 1, "only the second change is new"
    told = [m["content"] for m in (await _record(conversation)).messages]
    assert told.count(f"Note: {item['tracker_key']} moved to waiting legal [Open]") == 1
    assert "Reply." in told, "the stale list did not overwrite what the other writer stored"
    assert len(await _notes(client, conversation)) == 2


async def test_retry_keeps_a_note_that_followed_the_discarded_exchange(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _item(client, project, offline)
    conversation = await _filed(ADMIN, item["id"])
    upstream.model.say("Old answer.").say("New answer.")
    assert (await client.post(f"{ME}/{conversation}/messages", json={"input": "status?"})).status_code == 200
    await _move(item["id"], state="waiting_legal", ask=True)
    first = await _notes(client, conversation)
    assert len(first) == 1

    retried = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "status, again?", "replace_last": True}
    )
    assert retried.status_code == 200, retried.text
    assert await _notes(client, conversation) == first, "the note survives the Retry, once"


async def test_a_note_carries_a_stable_key_and_params_and_a_state_key_reads_as_words(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-110 (#2696): the console says the note from its catalogue; the English stays the fallback."""
    item = await _item(client, project, offline)
    conversation = await _filed(ADMIN, item["id"])
    await _move(item["id"], state="waiting_legal", ask=True)
    notes = [m for m in (await client.get(f"{ME}/{conversation}")).json()["messages"] if m["role"] == "note"]
    assert [n["content"] for n in notes] == [f"{item['tracker_key']} moved to waiting legal [Open]"]
    assert notes[0]["phrase"] == {
        "key": "note.moved_open",
        "params": {"key": item["tracker_key"], "state": "waiting legal"},
    }


async def test_a_read_with_nothing_new_takes_no_row_lock_and_a_change_takes_it(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-110: the snapshots are compared before FOR UPDATE; the locked re-check stays for a change."""
    from sqlalchemy.sql.selectable import Select

    item = await _item(client, project, offline)
    conversation = await _filed(ADMIN, item["id"])
    locks = 0
    real = Select.with_for_update

    def spy(self: Select[Any], *args: Any, **kwargs: Any) -> Select[Any]:
        nonlocal locks
        locks += 1
        return real(self, *args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Select, "with_for_update", spy)
        assert (await client.get(f"{ME}/{conversation}")).status_code == 200
        quiet = locks
        await _move(item["id"], state="waiting_legal", ask=True)
        assert (await client.get(f"{ME}/{conversation}")).status_code == 200
    assert quiet == 0, "a GET with nothing new locks no row"
    assert locks >= 1, "a change is written under the lock"


def test_the_phrases_are_read_back_from_the_english_text() -> None:
    from tranibor_api.services.conversation_phrases import (
        humanise_state,
        note_phrase,
        note_text,
        notice_phrase,
        task_ended_text,
    )

    assert humanise_state("waiting_legal") == "waiting legal"
    assert humanise_state("in-review") == "in review"
    assert note_phrase(note_text("REC-12", "Done", False)).model_dump() == {  # type: ignore[union-attr]
        "key": "note.moved",
        "params": {"key": "REC-12", "state": "Done"},
    }
    assert note_phrase("something else") is None
    link = "/assistants/work/abc"
    notice = notice_phrase(task_ended_text(link))
    assert notice is not None and notice.key == "notice.task_ended"
    assert notice.params == {"link": link}, "S63-94: the task's code name is no parameter of what is read"
    older = notice_phrase(f"The task `research` ended: [read its report]({link}).")
    assert older is not None and older.params == {"link": link}, "a notice journaled before reads the same"
    assert notice_phrase("The task is done") is None
