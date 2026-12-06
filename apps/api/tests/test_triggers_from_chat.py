"""A project trigger may take a verified chat event and offer the item to the linked member (S89-87,
ADR 0267 section 15, ADR 0247 section 7).

A trigger bound to an organisation's chat connector has no URL and no token: the chat door's intake offers it
each event addressed to a member whose PROVEN account the event names, when that member's own rules did
nothing with it. It opens a work item in the project's internal tracker, born `offered` to that member (never
accepted: it acts for nobody until they accept), through the one trigger path (`triggers.fire`). A member who
may not hold the item is offered nothing and nothing is opened. Nothing of the event reaches the item but
what the trigger's own pointers take from its content (never its people), and nothing leaves a vendor id of a
person the platform cannot name.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import time
from typing import Any

import pytest
from httpx import AsyncClient

from .test_chat_door import TEXT, _rows
from .test_event_proposals import ANN, BOB, door, people  # noqa: F401
from .test_event_rules import (  # noqa: F401
    _items,
    _mention,
    _outcomes,
    _post,
    _the_minute_does_not_turn_mid_test,
    _write,
)
from .test_work_item_responsible_at_birth import _history, _holder, _user_id

TRIGGER = {
    "name": "chat-review",
    "title": "Review requested in {/where/channel}",
    "workflow": "review",
    "fields": {"portfolio": "/where/channel"},
    "connector": "slack-main",
}


async def _declare(
    admin: AsyncClient, *triggers: dict[str, Any], project: str = "billing-api"
) -> dict[str, Any]:
    """The project's configuration gains the triggers (as its administrator)."""
    found = (await admin.get("/api/v1/orgs/northwind/projects")).json()
    row = next(p for p in (found["items"] if isinstance(found, dict) else found) if p["slug"] == project)
    config = {**row["config"], "triggers": list(triggers)}
    patched = await admin.patch(f"/api/v1/projects/{row['id']}", json={"config": config})
    assert patched.status_code == 200, patched.text
    return dict(patched.json())


async def _received(admin: AsyncClient, project: dict[str, Any]) -> list[dict[str, Any]]:
    page = await admin.get(f"/api/v1/projects/{project['id']}/received-events")
    assert page.status_code == 200, page.text
    return list(reversed(page.json()["items"]))


def _event_id() -> str:
    return f"Ev-{time.monotonic_ns()}"


async def test_a_chat_event_opens_an_item_offered_to_the_member_the_proven_account_names(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    project = await _declare(client, TRIGGER)

    await _post(door, _mention("Ev-1", "U0ANN", channel="C7"))

    [item] = await _items()
    assert (item.title, item.fields, item.initiated_by) == (
        "Review requested in C7",
        {"portfolio": "C7"},
        "trigger:chat-review",
    )
    assert await _holder(item.id) == (ANN, "offered", "trigger"), (
        "offered, never accepted: it acts for nobody"
    )
    ((gesture, to, state, source, _via),) = await _history(item.id)
    assert (gesture, to, state, source) == ("birth", await _user_id(ANN), "offered", "trigger")
    [row] = await _rows()
    assert (row.outcome, row.reason, row.user_id) == ("routed", "trigger", await _user_id(ANN))
    [seen] = await _received(client, project)
    assert (seen["outcome"], seen["source"]) == ("created_work_item", "trigger:chat-review")
    assert TEXT not in str([item.title, item.body_snapshot, item.fields, seen])


async def test_a_member_who_may_not_hold_the_item_is_offered_nothing_and_nothing_opens(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    project = await _declare(client, TRIGGER)

    await _post(
        door, _mention("Ev-1", "U0BOB")
    )  # Bob is a viewer of the organisation, nothing in the project

    assert await _items() == []
    [row] = await _rows()
    assert (row.outcome, row.reason) == ("refused", "cannot_hold")
    [seen] = await _received(client, project)
    assert seen["outcome"] == "refused" and "no_item_control" in seen["summary"]


async def test_an_account_nobody_proves_opens_nothing(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    await _declare(client, TRIGGER)

    await _post(door, _mention("Ev-1", "U0NOBODY"))  # no link names this account

    assert await _items() == []
    assert _outcomes(await _rows()) == [("unmatched", None)]


async def test_two_members_mentioned_are_each_offered_their_own_item(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    from tranibor_api.db.models import User  # noqa: F401

    await _declare(client, TRIGGER | {"workflow": "review"})
    # Bob gets the right to control items in the project as well.
    from .agent_scopes_kit import add_member

    await add_member(client, BOB, "contributor", "billing-api")

    body = _mention("Ev-1", "U0ANN").replace(b"<@U0ANN>", b"<@U0ANN> <@U0BOB>")
    from .test_chat_door import sign
    from .test_event_rules import DOOR

    answer = await door.post(DOOR, content=body, headers=sign(body))
    assert answer.status_code == 200, answer.text

    held = sorted([(await _holder(i.id))[0] or "" for i in await _items()])
    assert held == [ANN, BOB], "one item each, offered to the one whose account was named"


async def test_a_person_s_own_rule_that_acts_leaves_the_trigger_unused(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    await _declare(client, TRIGGER)
    await _write(people["ann"], name="tell me", action="notify", **{"from": "anyone"})

    await _post(door, _mention("Ev-1", "U0ANN"))

    assert await _items() == [], "one routed event does at most one thing: the person's own rule decided"
    assert [r.outcome for r in await _rows()] == ["routed"] and (await _rows())[0].reason is None


async def test_a_trigger_that_does_not_match_or_is_bound_elsewhere_opens_nothing(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    await _declare(
        client,
        TRIGGER | {"name": "other-channel", "when": {"/where/channel": "C9"}},
        TRIGGER | {"name": "other-door", "connector": "slack-other"},
    )

    await _post(door, _mention("Ev-1", "U0ANN", channel="C1"))

    assert await _items() == []
    assert _outcomes(await _rows()) == [("no_rule", None)]


async def test_a_retry_of_the_same_event_opens_one_item(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    await _declare(client, TRIGGER)

    await _post(door, _mention("Ev-1", "U0ANN"))
    await _post(door, _mention("Ev-1", "U0ANN"))

    assert len(await _items()) == 1


async def test_what_an_item_takes_from_an_event_never_names_a_person(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """Pointers into the event's people take nothing: the actor's and the addressed ids are not in the payload
    a trigger maps, so a title or a field cannot carry a vendor id of anybody."""
    await _declare(
        client,
        TRIGGER
        | {
            "title": "By {/actor/id} to {/addressed/0/id} ({/text})",
            "fields": {"portfolio": "/where/channel", "author": "/actor/id"},
        },
    )

    await _post(door, _mention("Ev-1", "U0ANN", author="U0AUTHOR"))

    [item] = await _items()
    assert item.title == f"By to (<@U0ANN> {TEXT})", "the people's placeholders render as nothing"
    assert "U0AUTHOR" not in str([item.title, item.body_snapshot, item.fields])
    assert item.fields == {"portfolio": "C1"}, "a pointer into the actor takes nothing"


async def test_a_trigger_bound_to_a_chat_connector_has_no_door(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    project = await _declare(client, TRIGGER)

    minted = await client.post(f"/api/v1/projects/{project['id']}/triggers/chat-review/token")
    called = await door.post(
        "/api/v1/webhooks/triggers/northwind/billing-api/chat-review",
        json={"where": {"channel": "C1"}},
        headers={"Authorization": "Bearer chtrg_whatever"},
    )

    assert minted.status_code == 422, "a token for a trigger that has no URL would be a door nobody declared"
    assert called.status_code == 404 and await _items() == []


@pytest.mark.parametrize("extra", [{"responsible": ANN}, {"auth": "signature"}])
async def test_a_chat_trigger_does_not_also_name_its_holder_or_a_signature(
    client: AsyncClient, people: dict[str, AsyncClient], extra: dict[str, str]
) -> None:
    found = (await client.get("/api/v1/orgs/northwind/projects")).json()
    row = next(
        p for p in (found["items"] if isinstance(found, dict) else found) if p["slug"] == "billing-api"
    )
    patched = await client.patch(
        f"/api/v1/projects/{row['id']}", json={"config": {**row["config"], "triggers": [TRIGGER | extra]}}
    )
    assert patched.status_code == 422, patched.text


async def test_a_trigger_of_a_project_with_an_external_tracker_opens_nothing_and_says_so(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import tickets

    await _declare(client, TRIGGER)

    async def external(*_: Any) -> bool:
        return False

    monkeypatch.setattr(tickets, "tracker_is_internal", external)
    await _post(door, _mention("Ev-1", "U0ANN"))

    assert await _items() == []
    assert _outcomes(await _rows()) == [("refused", "trigger_refused")]


async def test_a_trigger_bound_to_a_chat_connector_cannot_be_fired_by_hand(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """Fired by hand it would open an item nobody holds: a chat event never makes one."""
    project = await _declare(client, TRIGGER)

    fired = await client.post(
        f"/api/v1/projects/{project['id']}/triggers/chat-review/fire", json={"where": {"channel": "C1"}}
    )

    assert fired.status_code == 422, fired.text
    assert await _items() == []


async def test_the_trigger_list_says_a_chat_trigger_has_no_url(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    project = await _declare(client, TRIGGER, {"name": "plain", "title": "{/summary}"})

    page = await client.get(f"/api/v1/projects/{project['id']}/triggers")

    assert page.status_code == 200, page.text
    listed = {t["name"]: t for t in page.json()["items"]}
    assert (listed["chat-review"]["url"], listed["chat-review"]["connector"]) == (None, "slack-main")
    assert listed["plain"]["url"].endswith("/plain") and listed["plain"]["connector"] is None


async def test_the_webhook_of_a_chat_trigger_answers_404_even_when_a_token_row_exists(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """A token minted when the trigger was a URL one, before a connector was added to it, opens no door."""
    from sqlalchemy import select
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import triggers as svc

    plain = {"name": "chat-review", "title": "{/summary}"}
    project = await _declare(client, plain)
    minted = await client.post(f"/api/v1/projects/{project['id']}/triggers/chat-review/token")
    assert minted.status_code == 201, minted.text
    token = minted.json()["token"]
    await _declare(client, TRIGGER)  # the same trigger, now bound to the chat connector
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(Project).where(Project.id == project["id"]))).scalar_one()
        assert await svc.token_row(session, row, "chat-review") is not None, "the token row is still there"

    called = await door.post(
        "/api/v1/webhooks/triggers/northwind/billing-api/chat-review",
        json={"where": {"channel": "C1"}},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert called.status_code == 404 and await _items() == []


async def test_a_personal_space_is_never_searched_for_a_chat_trigger(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    project = await _declare(client, TRIGGER)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Project)
            .where(Project.id == project["id"])
            .values(kind="personal", owner_user_id=await _user_id(ANN))
        )

    await _post(door, _mention("Ev-1", "U0ANN"))

    assert await _items() == [], "the only matching trigger sits in a personal space"
    assert _outcomes(await _rows()) == [("no_rule", None)]


async def _second_project(client: AsyncClient, slug: str, *, member: bool) -> dict[str, Any]:
    from .agent_scopes_kit import make_project
    from .kits.assistant_launches import publish_review

    project = await make_project(client, slug)
    await publish_review(client, project["id"])
    if member:
        from .agent_scopes_kit import add_member

        await add_member(client, ANN, "contributor", slug)
    return project


async def test_the_first_trigger_in_slug_then_declaration_order_is_the_only_one_that_acts(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    early = await _second_project(client, "aaa-api", member=True)
    late = await _declare(client, TRIGGER | {"name": "late"})
    early = await _declare(client, TRIGGER | {"name": "one"}, TRIGGER | {"name": "two"}, project="aaa-api")

    await _post(door, _mention("Ev-1", "U0ANN"))

    [item] = await _items()
    assert (item.project_id, item.initiated_by) == (early["id"], "trigger:one"), (
        "slug `aaa-api` before `billing-api`, then declaration order: the first match, and only it"
    )
    assert late["id"] != early["id"]


async def test_a_trigger_that_refuses_lets_the_next_one_route(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """Ann holds nothing in `aaa-api`: its trigger refuses (`cannot_hold`); `billing-api`'s still routes."""
    await _second_project(client, "aaa-api", member=False)
    await _declare(client, TRIGGER | {"name": "refuses"}, project="aaa-api")
    shared = await _declare(client, TRIGGER | {"name": "routes"})

    await _post(door, _mention("Ev-1", "U0ANN"))

    [item] = await _items()
    assert (item.project_id, item.initiated_by) == (shared["id"], "trigger:routes")
    assert _outcomes(await _rows()) == [("routed", "trigger")]


async def test_a_keyed_trigger_journals_already_open_then_reopened(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    from datetime import UTC, datetime

    from sqlalchemy import update
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    from .agent_scopes_kit import add_member
    from .test_chat_door import sign
    from .test_event_rules import DOOR

    await _declare(client, TRIGGER | {"key": "/where/channel"})
    await add_member(client, BOB, "contributor", "billing-api")

    body = _mention("Ev-1", "U0ANN").replace(b"<@U0ANN>", b"<@U0ANN> <@U0BOB>")
    answer = await door.post(DOOR, content=body, headers=sign(body))
    assert answer.status_code == 200, answer.text

    assert len(await _items()) == 1, "a keyed trigger offers the item to the first member only"
    by_user = {r.user_id: r.reason for r in await _rows()}
    assert sorted(by_user.values(), key=str) == ["already_open", "trigger"]
    assert by_user[await _user_id(ANN)] == "trigger"

    async with session_scope(orgs="*") as session:
        await session.execute(update(WorkItem).values(closed_at=datetime.now(UTC)))
    await _post(door, _mention("Ev-2", "U0ANN"))

    assert [r.reason for r in await _rows()][-1] == "reopened", "an ended item whose key comes back restarts"


async def test_the_trigger_dedups_a_delivery_of_its_own_per_event_and_member(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """Called twice for the same event and member, `from_chat` itself opens one item (the chat door's own
    event dedup is not in play here), and the second answer falls through to `no_rule`."""
    from sqlalchemy import select
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import triggers as svc
    from tranibor_contracts import ChatEvent

    project = await _declare(client, TRIGGER)
    event = ChatEvent.model_validate(
        {
            "source": "slack",
            "connector": "slack-main",
            "instance": "T1",
            "event_id": "Ev-direct",
            "kind": "mention",
            "actor": {"id": "U0AUTHOR"},
            "addressed": [{"id": "U0ANN", "why": "mentioned"}],
            "where": {"channel": "C1"},
            "text": TEXT,
            "ts": "2026-01-01T00:00:00Z",
        }
    )
    ann = await _user_id(ANN)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(Project).where(Project.id == project["id"]))).scalar_one()
        first = await svc.from_chat(session, row.org_id, event, ann)
    async with session_scope(orgs="*") as session:
        again = await svc.from_chat(session, row.org_id, event, ann)

    assert first == ("routed", "trigger") and again == ("no_rule", None)
    assert len(await _items()) == 1
