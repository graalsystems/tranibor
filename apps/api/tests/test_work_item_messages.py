# SPDX-License-Identifier: Apache-2.0
"""What arrives on a work item after it was opened is kept on it (S112-64, ADR 0394, ADR 0395)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core import outside

from .conftest import SUITE_ON_POSTGRES
from .test_triggers import _call, _project, _received, _token

pytestmark = pytest.mark.asyncio

POSTGRES_ONLY = pytest.mark.skipif(
    not SUITE_ON_POSTGRES, reason="advisory and row locks: PostgreSQL only (TRANIBOR_TEST_SUITE_ON_POSTGRES)"
)
SMS = {
    "name": "sms",
    "title": "Message from {/from}",
    "body": "{/text}",
    "key": "/from",
    "workflow": "change",
    "when_open": "append",
}
AT = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


async def _desk(client: AsyncClient, *, when_open: str = "append") -> tuple[dict[str, Any], str]:
    project = await _project(client)
    config = (await client.get(f"/api/v1/projects/{project['id']}")).json()["config"]
    triggers = [*config["triggers"], {**SMS, "when_open": when_open}]
    saved = await client.patch(
        f"/api/v1/projects/{project['id']}", json={"config": {**config, "triggers": triggers}}
    )
    assert saved.status_code == 200, saved.text
    return project, (await _token(client, project, "sms"))["token"]


async def _rows(item_id: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models.apps import WorkItemMessage
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(WorkItemMessage)
            .where(WorkItemMessage.work_item_id == item_id)
            .order_by(WorkItemMessage.at, WorkItemMessage.created_at, WorkItemMessage.id)
        )
        return list(found.scalars())


async def _items(project_id: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(select(WorkItem).where(WorkItem.project_id == project_id))
        return list(found.scalars())


def _signals() -> list[Any]:
    from tranibor_api.temporal import get_temporal

    return list(get_temporal().signals)  # type: ignore[attr-defined]


async def test_a_second_message_is_kept_and_shown(client: AsyncClient, admin: str) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    project, token = await _desk(client)
    first = (await _call(client, "sms", token, {"from": "+33600", "text": "The tap leaks"})).json()
    (item,) = await _items(project["id"])
    before = (await client.get(f"/api/v1/work-items/{item.id}")).json()
    second = await _call(client, "sms", token, {"from": "+33600", "text": "It is the kitchen one"})

    assert second.status_code == 202, second.text
    assert (first["outcome"], second.json()["outcome"]) == ("created_work_item", "appended")
    assert "received_messages" not in before
    shown = (await client.get(f"/api/v1/work-items/{item.id}")).json()
    assert shown["body_snapshot"] == "The tap leaks"
    (message,) = shown["received_messages"]
    assert (message["via"], message["sender"]) == ("event", "sms")
    assert message["text"] == "Message from +33600\n\nIt is the kitchen one"
    listed = (await client.get(f"/api/v1/projects/{project['id']}/work-items")).json()["items"]
    assert all("received_messages" not in entry for entry in listed)
    async with session_scope(orgs="*") as session:
        said = (
            await session.execute(select(Event).where(Event.type == "tranibor.workitem.message_received"))
        ).scalars()
        ((told,),) = ([e] for e in said)
        assert told.work_item_id == item.id and "kitchen" not in str(told.payload)


async def test_a_webhook_s_second_delivery_is_appended(client: AsyncClient, admin: str) -> None:
    project, token = await _desk(client)
    await _call(client, "sms", token, {"from": "+33600", "text": "one"})
    await _call(client, "sms", token, {"from": "+33600", "text": "two"})

    (item,) = await _items(project["id"])
    (row,) = await _rows(item.id)
    assert (row.via, row.sender, row.project_id) == ("event", "sms", project["id"])
    assert row.text == "Message from +33600\n\ntwo"
    last = (await _received(client, project))[-1]
    assert last["outcome"] == "appended" and last["work_item_key"] == item.tracker_key


async def test_the_same_delivery_twice_is_kept_once(client: AsyncClient, admin: str) -> None:
    project, token = await _desk(client)
    await _call(client, "sms", token, {"from": "+33600", "text": "one"})
    for _ in range(2):
        await _call(client, "sms", token, {"from": "+33600", "text": "two"}, **{"Idempotency-Key": "d-2"})

    (item,) = await _items(project["id"])
    assert len(await _rows(item.id)) == 1


async def test_ignore_is_unchanged(client: AsyncClient, admin: str) -> None:
    project, token = await _desk(client, when_open="ignore")
    await _call(client, "sms", token, {"from": "+33600", "text": "one"})
    second = (await _call(client, "sms", token, {"from": "+33600", "text": "two"})).json()

    (item,) = await _items(project["id"])
    assert second["outcome"] == "already_open" and await _rows(item.id) == []


async def test_a_wait_on_an_external_event_is_not_satisfied_by_a_message(
    client: AsyncClient, admin: str
) -> None:
    project, token = await _desk(client)
    await _call(client, "sms", token, {"from": "+33600", "text": "one"})
    before = _signals()
    second = (await _call(client, "sms", token, {"from": "+33600", "text": "approved"})).json()

    (item,) = await _items(project["id"])
    assert second["outcome"] == "appended" and _signals() == before
    assert (item.state, item.closed_at) == ("triage", None)


async def test_a_delivery_for_a_closed_item_reopens_it_and_is_kept(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    project, token = await _desk(client)
    await _call(client, "sms", token, {"from": "+33600", "text": "one"})
    (item,) = await _items(project["id"])
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item.id)
        assert row is not None
        row.closed_at, row.state = datetime.now(UTC), "done"
    again = (await _call(client, "sms", token, {"from": "+33600", "text": "it leaks again"})).json()

    assert again["outcome"] == "reopened"
    assert [r.text.endswith("it leaks again") for r in await _rows(item.id)] == [True]


async def test_a_long_text_is_cut_and_the_two_hundred_first_and_last_are_kept(
    client: AsyncClient, admin: str
) -> None:
    from structlog.testing import capture_logs
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import work_item_messages

    project, token = await _desk(client)
    await _call(client, "sms", token, {"from": "+33600", "text": "one"})
    (item,) = await _items(project["id"])
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item.id)
        assert row is not None
        with capture_logs() as logs:
            for n in range(203):
                await work_item_messages.append(
                    session,
                    row,
                    via="message",
                    source_id=f"m-{n}",
                    sender="+33600",
                    text=f"{n:03d}" + "x" * 5000,
                    at=AT + timedelta(seconds=n),
                )
    kept = await _rows(item.id)
    assert [int(r.text[:3]) for r in kept] == [*range(100), *range(103, 203)]
    assert {len(r.text) for r in kept} == {4000}
    assert [e["event"] for e in logs].count("work_item_messages_trimmed") == 3


async def _receive(project_id: str, delivery: str, text: str, **over: Any) -> tuple[str, str | None]:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import received, work_item_messages

    given: dict[str, Any] = {
        "source": "phone",
        "workflow": "change",
        "group": "+33612345678",
        "fields": {},
        "title": "Message",
        "body": "",
        "when_open": "append",
    } | over
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        message = work_item_messages.Received(via="message", sender="+33612345678", text=text, at=AT)
        receipt = await received.receive(session, project, delivery=delivery, message=message, **given)
        return receipt.outcome, receipt.item.id if receipt.item is not None else None


async def test_a_phone_or_a_mailbox_receives_once(client: AsyncClient, admin: str) -> None:
    project = await _project(client)

    opened = await _receive(project["id"], "e-1", "one")
    again = await _receive(project["id"], "e-1", "one")
    joined = await _receive(project["id"], "e-2", "two")
    replayed = await _receive(project["id"], "e-2", "two")
    other_workflow = await _receive(
        project["id"], "e-3", "three", workflow="incident", fields={"number": "1"}
    )
    other_number = await _receive(project["id"], "e-4", "four", group="33612345678")
    ignored = await _receive(project["id"], "e-5", "five", when_open="ignore")

    assert [r[0] for r in (opened, again, joined, replayed)] == [
        "opened",
        "duplicate",
        "appended",
        "duplicate",
    ]
    assert opened[1] == again[1] == joined[1] == replayed[1] == ignored[1]
    assert ignored[0] == "duplicate"
    assert {other_workflow[0], other_number[0]} == {"opened"}
    assert len({opened[1], other_workflow[1], other_number[1]}) == 3
    assert [r.text for r in await _rows(str(opened[1]))] == ["two"]
    items = {i.id: i for i in await _items(project["id"])}
    first = items[str(opened[1])]
    assert first.tracker_key.startswith("DESK-phone.change.33612345678.")
    assert first.initiated_by == "trigger:phone"


async def test_a_key_of_digits_does_not_move_the_numbering(client: AsyncClient, admin: str) -> None:
    project = await _project(client)
    _, item_id = await _receive(project["id"], "e-1", "one", group="336123456789")
    filed = await client.post(
        f"/api/v1/projects/{project['id']}/work-items",
        json={"title": "By hand", "workflow": "change", "start": False},
    )

    assert filed.status_code == 201, filed.text
    assert filed.json()["tracker_key"] == "DESK-1", item_id


async def test_a_run_s_ticket_holds_what_the_step_was_given(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token
    from tranibor_api.services import work_item_messages

    project, token = await _desk(client)
    await _call(client, "sms", token, {"from": "+33600", "text": "one"})
    await _call(client, "sms", token, {"from": "+33600", "text": "two"})
    (item,) = await _items(project["id"])
    given = work_item_messages.with_messages(outside.as_data("one"), await _rows(item.id))
    async with session_scope(orgs="*") as session:
        session.add(
            Run(
                id="run-s112",
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="implement",
                transition_id="t-implement",
                status="running",
                stage_input={"work_item": {"body": given}},
            )
        )
    # Arrived while the step runs: it is not interrupted, and reads nothing the guard did not read.
    await _call(client, "sms", token, {"from": "+33600", "text": "three"})
    bearer = mint_run_token("run-s112", project_slug="desk", work_item_key=item.tracker_key, ttl_minutes=30)
    served = await client.get(
        "/api/v1/internal/runs/run-s112/ticket", headers={"Authorization": f"Bearer {bearer}"}
    )

    assert served.status_code == 200, served.text
    assert served.json()["body"] == given and "three" not in served.json()["body"]


@POSTGRES_ONLY
async def test_two_messages_at_the_same_instant_make_one_item_with_both_texts(
    client: AsyncClient, admin: str
) -> None:
    project = await _project(client)

    for round_ in range(5):
        group = f"3360000000{round_}"
        answers = await asyncio.gather(
            _receive(project["id"], f"a-{round_}", "first", group=group),
            _receive(project["id"], f"b-{round_}", "second", group=group),
        )
        assert sorted(a[0] for a in answers) == ["appended", "opened"]
        assert answers[0][1] == answers[1][1]
        assert len(await _rows(str(answers[0][1]))) == 1
    assert len(await _items(project["id"])) == 5


@POSTGRES_ONLY
async def test_two_webhook_deliveries_at_the_same_instant_make_one_item_with_both_texts(
    client: AsyncClient, admin: str
) -> None:
    project, token = await _desk(client)

    answers = await asyncio.gather(
        _call(client, "sms", token, {"from": "+33600", "text": "first"}),
        _call(client, "sms", token, {"from": "+33600", "text": "second"}),
    )

    assert sorted(a.json()["outcome"] for a in answers) == ["appended", "created_work_item"]
    (item,) = await _items(project["id"])
    (row,) = await _rows(item.id)
    assert {item.body_snapshot, row.text.splitlines()[-1]} == {"first", "second"}


@POSTGRES_ONLY
async def test_a_message_that_arrives_while_the_item_closes_is_not_lost(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    project = await _project(client)
    _, item_id = await _receive(project["id"], "e-1", "one")

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(WorkItem).where(WorkItem.id == item_id).values(closed_at=datetime.now(UTC), state="done")
        )
        await session.flush()
        arriving = asyncio.create_task(_receive(project["id"], "e-2", "two"))
        done, _ = await asyncio.wait({arriving}, timeout=1.5)
        assert not done, "the message waits for the close instead of joining an item that is closing"
    outcome, joined = await asyncio.wait_for(arriving, timeout=30)

    (item,) = await _items(project["id"])
    assert (outcome, joined) == ("opened", item_id)
    assert item.closed_at is None and item.recurrence == 1
    assert [r.text for r in await _rows(item_id)] == ["two"]
