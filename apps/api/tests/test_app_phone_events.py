"""A phone is registered and reports what arrived on it: `registerMyAppDevice`, `reportPhoneEvents` (S112-51).

The app is the fixture `field-desk` (`kits/app_scenes.py`): a message and a missed call both open its
`request` workflow."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import structlog
from httpx import AsyncClient
from sqlalchemy import select, text
from starlette.requests import Request
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits import app_scenes as screens
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

NUMBER = "+33612345678"
#: What would give the number away, whatever form it is written in.
TRACES = ("612345678", "6 12 34 56 78")
ALL = {"name": "Phone", "messages": True, "missed_calls": True, "sends": True}


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _items(scene: screens.Scene) -> list[Any]:
    from tranibor_api.db.models import WorkItem

    return await _rows(WorkItem, WorkItem.project_id == scene.project_id)


async def _messages(scene: screens.Scene) -> list[Any]:
    from tranibor_api.db.models.apps import WorkItemMessage

    return await _rows(WorkItemMessage, WorkItemMessage.project_id == scene.project_id)


async def _open(user_id: str, installation_id: str, client: str = "phone") -> tuple[str, str]:
    """A new app session of the person: its id and its signed value."""
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = await session.get(User, user_id)
        assert user is not None
        opened = await open_app_session(
            session,
            user,
            installation_id=installation_id,
            client=client,
            request=Request(
                {"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"}
            ),
            settings=get_settings(),
        )
        return opened.id, app_session_value(opened, get_settings())


async def _on_a_phone(scene: screens.Scene) -> screens.Scene:
    """The same person, signed in on a phone (again: a new session each time)."""
    _sid, value = await _open(scene.user_id, scene.installation_id)
    return replace(scene, headers={"Authorization": f"Bearer cha_{value}"})


async def _register(client: AsyncClient, scene: screens.Scene, **said: Any) -> Any:
    return await client.put(scene.url("/device"), headers=scene.headers, json={**ALL, **said})


async def _phone(
    client: AsyncClient, slug: str = "acme", *, document: dict[str, Any] | None = None, **said: Any
) -> screens.Scene:
    """A customer whose person has a registered phone."""
    scene = await _on_a_phone(await screens._scene(slug, document=document))
    answer = await _register(client, scene, **said)
    assert answer.status_code == 200, answer.text
    return scene


def _event(
    ident: str,
    kind: str = "message",
    *,
    number: str = NUMBER,
    ago: timedelta = timedelta(minutes=5),
    **more: Any,
) -> dict[str, Any]:
    said = {"id": f"event-{ident:>04}", "kind": kind, "number": number, "at": (utcnow() - ago).isoformat()}
    if kind == "message":
        said["text"] = f"Message {ident}"
    return {**said, **more}


async def _report(client: AsyncClient, scene: screens.Scene, *events: dict[str, Any]) -> Any:
    return await client.post(
        scene.url("/device/events"), headers=scene.headers, json={"events": list(events)}
    )


async def _outcomes(client: AsyncClient, scene: screens.Scene, *events: dict[str, Any]) -> list[str]:
    answer = await _report(client, scene, *events)
    assert answer.status_code == 200, answer.text
    items = answer.json()["items"]
    assert [one["id"] for one in items] == [one["id"] for one in events]
    return [one["outcome"] + (f":{one['reason']}" if one.get("reason") else "") for one in items]


def _manifest(**phone: Any) -> dict[str, Any]:
    document = screens._manifest()
    document["phone"] = phone
    return document


_MESSAGES = {"workflow": "request", "fields": {"number": "number", "name": "name", "text": "text"}}


# ───────────────────────────── the phone ─────────────────────────────


async def test_a_phone_is_registered_once_per_session(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppDevice

    scene = await _on_a_phone(await screens._scene())
    first = await _register(client, scene, app_version="1.0")
    again = await _register(client, scene, name="Work phone", sends=False)

    assert first.status_code == again.status_code == 200, again.text
    assert first.json()["asked"] == ["messages", "missed_calls", "sends"]
    assert again.json() == {**first.json(), "name": "Work phone", "sends": False}
    (device,) = await _rows(AppDevice)
    assert (device.name, device.messages, device.sends) == ("Work phone", True, False)
    assert (device.user_id, device.installation_id) == (scene.user_id, scene.installation_id)


async def test_a_browser_session_registers_no_phone(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppDevice
    from tranibor_api.doors import APP_COOKIE

    scene = await screens._scene()  # its session was opened with `client: browser`
    for answer in (await _register(client, scene), await _report(client, scene, _event("1"))):
        assert (answer.status_code, answer.json()["code"]) == (403, "phone_only"), answer.text

    # A phone's session presented as a cookie: a page in a browser holds it so.
    _sid, value = await _open(scene.user_id, scene.installation_id)
    held = {"Cookie": f"{APP_COOKIE}={value}", "Origin": "http://localhost:3000"}
    answer = await client.put(scene.url("/device"), json=ALL, headers=held)
    assert (answer.status_code, answer.json().get("code")) == (403, "phone_only"), answer.text
    assert await _rows(AppDevice) == []


async def test_a_version_that_asks_more_turns_nothing_on(client: AsyncClient) -> None:
    scene = await _on_a_phone(await screens._scene(document=_manifest(messages=_MESSAGES)))
    answer = await _register(client, scene)
    assert answer.json() | {"id": "", "name": ""} == {
        "id": "",
        "name": "",
        "messages": True,
        "missed_calls": False,
        "sends": False,
        "asked": ["messages"],
    }
    from tranibor_api.services import plugin_files

    richer = screens._manifest()
    plugin_files._apps[(scene.org_id, scene.digest, "field-desk")] = plugin_files.AppFiles(
        document=richer, texts={}, pages={}, icon=b""
    )
    assert await _outcomes(client, scene, _event("1", "missed_call")) == ["refused:switched_off"]


async def test_another_person_has_a_phone_of_their_own(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppDevice, AppGrant, User

    scene = await _phone(client)
    other_id = await screens._add(User(email="other@example.org", display_name="other"))
    await screens._add(
        AppGrant(org_id=scene.org_id, installation_id=scene.installation_id, user_id=other_id, role="owner")
    )
    other = await _on_a_phone(replace(scene, user_id=other_id))

    # No device of theirs yet: the first person's is not used for them.
    answer = await _report(client, other, _event("1"))
    assert (answer.status_code, answer.json()["code"]) == (409, "no_device"), answer.text
    assert (await _register(client, other, name="Office", messages=False)).status_code == 200

    devices = {device.user_id: device for device in await _rows(AppDevice)}
    assert (devices[scene.user_id].name, devices[scene.user_id].messages) == ("Phone", True)
    assert (devices[other_id].name, devices[other_id].messages) == ("Office", False)


async def test_ending_the_session_ends_the_device(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppDevice

    scene = await _phone(client)
    assert (await client.post(scene.url("/sign-out"), headers=scene.headers)).status_code == 204
    assert await _rows(AppDevice) == []
    assert (await _report(client, scene, _event("1"))).status_code == 401


async def test_a_suspended_app_takes_nothing(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation

    scene = await _phone(client)
    await screens._set(AppInstallation, scene.installation_id, suspended_at=utcnow())
    answer = await _report(client, scene, _event("1"))
    assert (answer.status_code, answer.json()["code"]) == (409, "app_suspended"), answer.text
    assert await _items(scene) == []


# ───────────────────────────── what arrived ─────────────────────────────


async def test_a_message_opens_a_request(client: AsyncClient) -> None:
    scene = await _phone(client)
    at = utcnow() - timedelta(hours=1)
    document = _manifest(
        messages={
            "workflow": "request",
            "fields": {"number": "number", "town": "at", "text": "kind", "name": "name"},
        }
    )
    from tranibor_api.services import plugin_files

    plugin_files._apps[(scene.org_id, scene.digest, "field-desk")] = plugin_files.AppFiles(
        document=document, texts={"en": {}}, pages={}, icon=b""
    )
    assert await _outcomes(client, scene, _event("1", name="Camille", at=at.isoformat())) == ["opened"]

    (item,) = await _items(scene)
    assert item.title == "Message · Camille"
    assert not item.body_snapshot
    assert item.initiated_by == "trigger:phone"
    assert item.fields == {"number": NUMBER, "town": at.isoformat(), "text": "message", "name": "Camille"}


async def test_the_title_is_in_the_language_of_the_customer(client: AsyncClient) -> None:
    document = screens._manifest()
    document["texts"]["fr"]["Missed call"] = "Appel manqué"  # lang: fr-ok
    scene = await _on_a_phone(await screens._scene(document=document, language="fr"))
    assert (await _register(client, scene)).status_code == 200
    assert await _outcomes(client, scene, _event("1", "missed_call")) == ["opened"]
    (item,) = await _items(scene)
    assert item.title == "Appel manqué"  # lang: fr-ok


async def test_the_same_event_twice_opens_one_request(client: AsyncClient) -> None:
    scene = await _phone(client)
    event = _event("1")
    assert await _outcomes(client, scene, event) == ["opened"]
    assert await _outcomes(client, scene, event) == ["duplicate"]
    assert await _outcomes(client, scene, event, event) == ["duplicate", "duplicate"]
    assert len(await _items(scene)) == 1
    assert await _messages(scene) == []


async def test_two_messages_of_one_number_join(client: AsyncClient) -> None:
    scene = await _phone(client)
    assert await _outcomes(client, scene, _event("1"), _event("2", name="Camille")) == ["opened", "appended"]
    (item,) = await _items(scene)
    (message,) = await _messages(scene)
    assert (message.work_item_id, message.via, message.sender, message.text) == (
        item.id,
        "message",
        "Camille",
        "Message 2",
    )
    assert await _outcomes(client, scene, _event("3", number="+33699999999")) == ["opened"]


async def test_a_missed_call_then_a_message_join(client: AsyncClient) -> None:
    scene = await _phone(client)
    call = _event("1", "missed_call", ago=timedelta(hours=1))
    assert await _outcomes(client, scene, call, _event("2")) == ["opened", "appended"]
    assert len(await _items(scene)) == 1


async def test_a_missed_call_and_a_message_of_two_workflows_do_not_join(client: AsyncClient) -> None:
    document = _manifest(
        messages=_MESSAGES, missed_calls={"workflow": "quote", "fields": {"client": "number"}}
    )
    scene = await _phone(client, document=document)
    call = _event("1", "missed_call", ago=timedelta(hours=1))
    assert await _outcomes(client, scene, call, _event("2")) == ["opened", "opened"]
    assert len(await _items(scene)) == 2


async def test_two_phones_of_one_business_join(client: AsyncClient) -> None:
    scene = await _phone(client)
    office = await _on_a_phone(scene)
    assert (await _register(client, office, name="Office")).status_code == 200
    assert await _outcomes(client, scene, _event("owner", "missed_call")) == ["opened"]
    assert await _outcomes(client, office, _event("office", "missed_call")) == ["appended"]
    assert len(await _items(scene)) == 1


async def test_a_new_sign_in_does_not_repeat_what_was_sent(client: AsyncClient) -> None:
    scene = await _phone(client)
    events = [_event("1"), _event("2")]
    assert await _outcomes(client, scene, *events) == ["opened", "appended"]
    again = await _on_a_phone(scene)
    assert (await _register(client, again)).status_code == 200
    assert await _outcomes(client, again, *events) == ["duplicate", "duplicate"]
    assert len(await _messages(scene)) == 1


async def test_when_open_ignore_adds_nothing(client: AsyncClient) -> None:
    scene = await _phone(client, document=_manifest(messages={**_MESSAGES, "when_open": "ignore"}))
    assert await _outcomes(client, scene, _event("1"), _event("2")) == ["opened", "duplicate"]
    assert await _messages(scene) == []


def _ten() -> list[dict[str, Any]]:
    numbers = ["+33612345678", "+33698765432", "+4915112345678"]
    return [
        _event(
            f"{n}",
            "missed_call" if n % 3 == 0 else "message",
            number=numbers[n % 3 if n < 8 else 0],
            ago=timedelta(minutes=60 - n),
        )
        for n in range(10)
    ]


def _made(items: list[Any], messages: list[Any]) -> list[Any]:
    said = {item.id: (item.title, json.dumps(item.fields, sort_keys=True)) for item in items}
    return sorted(
        (said[item.id], sorted(m.text for m in messages if m.work_item_id == item.id)) for item in items
    )


async def test_ten_events_sent_twice_in_two_orders_make_the_same_work_items(client: AsyncClient) -> None:
    events = _ten()
    shuffled = [events[n] for n in (9, 3, 7, 1, 5, 0, 8, 2, 6, 4)]
    one = await _phone(client, "one")
    two = await _phone(client, "two")

    await _outcomes(client, one, *events)
    assert set(await _outcomes(client, one, *shuffled)) == {"duplicate"}
    await _outcomes(client, two, *shuffled)
    assert set(await _outcomes(client, two, *events)) == {"duplicate"}

    made = _made(await _items(one), await _messages(one))
    assert len(made) == 3
    assert made == _made(await _items(two), await _messages(two))
    # The number is under the installation: two customers do not name it alike.
    keys = [{item.tracker_key.rsplit(".", 1)[-1] for item in await _items(scene)} for scene in (one, two)]
    assert not keys[0] & keys[1]
    assert all(len(group) == 12 for group in keys[0] | keys[1])


# ───────────────────────────── what is refused ─────────────────────────────


async def test_a_kind_switched_off_is_refused_by_the_server_too(client: AsyncClient) -> None:
    scene = await _phone(client, missed_calls=False)
    events = (_event("1", "missed_call"), _event("2"))
    assert await _outcomes(client, scene, *events) == ["refused:switched_off", "opened"]
    assert len(await _items(scene)) == 1


async def test_a_kind_the_app_does_not_declare_is_refused(client: AsyncClient) -> None:
    scene = await _phone(client, document=_manifest(messages=_MESSAGES))
    assert await _outcomes(client, scene, _event("1", "missed_call")) == ["refused:not_declared"]


async def test_old_future_and_unreadable_events_are_refused_and_the_batch_goes_on(
    client: AsyncClient,
) -> None:
    scene = await _phone(client)
    events = (
        _event("old", ago=timedelta(days=7, minutes=1)),
        _event("future", ago=-timedelta(minutes=10)),
        _event("hidden", number=""),
        _event("local", number="0612345678"),
        _event("lines", number="+33612345678\n"),
        _event("week", ago=timedelta(days=6, hours=23)),
        _event("skew", ago=-timedelta(minutes=2), number="+33698765432"),
    )
    assert await _outcomes(client, scene, *events) == [
        "refused:too_old",
        "refused:in_the_future",
        "refused:bad_number",
        "refused:bad_number",
        "refused:bad_number",
        "opened",
        "opened",
    ]


async def test_an_event_the_workflow_cannot_take_is_refused(client: AsyncClient) -> None:
    document = _manifest(messages={"workflow": "quote", "fields": {"client": "name"}})
    scene = await _phone(client, document=document)
    events = (_event("1"), _event("2", name="Camille"))
    assert await _outcomes(client, scene, *events) == ["refused:not_accepted", "opened"]


async def test_what_a_stranger_wrote_is_cleaned_and_cut(client: AsyncClient) -> None:
    scene = await _phone(client)
    hostile = _event("1", name="Ca\u202emille\r\n\x1b[31m" + "x" * 300, text="a\x00b\u2066c\nd" + "y" * 5000)
    assert await _outcomes(client, scene, hostile) == ["opened"]
    (item,) = await _items(scene)
    assert item.fields["text"].startswith("abc\ndy") and len(item.fields["text"]) <= 4000
    assert item.fields["name"].startswith("Ca mille [31m") and len(item.fields["name"]) <= 120
    assert not {"\n", "\x1b", "\u202e"} & set(item.title)


async def test_more_than_fifty_events_are_refused(client: AsyncClient) -> None:
    scene = await _phone(client)
    answer = await _report(client, scene, *[_event(f"{n}") for n in range(51)])
    assert answer.status_code == 422, answer.text


async def test_the_number_is_in_no_key_and_no_log(
    client: AsyncClient, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    from tranibor_api.db.models import AuditLog, Event, WebhookDelivery
    from tranibor_api.db.models.apps import AppRequest

    caplog.set_level(logging.DEBUG, logger="tranibor_api")
    scene = await _phone(client)
    with structlog.testing.capture_logs() as logged:
        # A phone with no contact for a number often gives the number as its name.
        events = (_event("1", name=NUMBER), _event("2", name="06 12 34 56 78", id=f"+{NUMBER}-2"))
        answer = await _report(client, scene, *events)
        assert [one["outcome"] for one in answer.json()["items"]] == ["opened", "appended"], answer.text
        # A request the contract refuses is answered without repeating what was sent.
        broken = await client.post(
            scene.url("/device/events"),
            headers=scene.headers,
            json={"events": [{**_event("3"), "kind": NUMBER, "extra": NUMBER, "at": NUMBER}]},
        )
        assert broken.status_code == 422, broken.text

    (item,) = await _items(scene)
    assert item.title == "Message"
    keys = [item.tracker_key]
    keys += [str((d.delivery_id, d.payload_digest, d.event_type)) for d in await _rows(WebhookDelivery)]
    events_rows = [str(row.__dict__) for row in await _rows(Event)]
    audit_rows = [str(row.__dict__) for row in await _rows(AuditLog)]
    assert events_rows and audit_rows
    out = capsys.readouterr()
    said = [*keys, *events_rows, *audit_rows, broken.text, str(logged), caplog.text, out.out, out.err]
    said += [str(row.__dict__) for row in await _rows(AppRequest)]
    for trace in TRACES:
        assert not [one for one in said if trace in one]


# ───────────────────────────── the limits ─────────────────────────────


async def _counted(scene: screens.Scene, *, device: int = 0, installation: int = 0) -> None:
    """As if the phone had sent `device` events this hour, the customer `installation` today."""
    from tranibor_api.db.models import AppDevice, AppInstallation

    now = utcnow()
    (row,) = await _rows(AppDevice, AppDevice.installation_id == scene.installation_id)
    await screens._set(
        AppDevice,
        row.id,
        events_hour=now.replace(minute=0, second=0, microsecond=0),
        events_this_hour=device,
    )
    await screens._set(
        AppInstallation, scene.installation_id, events_day=now.date(), events_today=installation
    )


@pytest.mark.parametrize(
    ("held", "longest"),
    [({"device": 299}, 3600), ({"installation": 999}, 86400)],
    ids=["a phone's hour", "a customer's day"],
)
async def test_over_the_limit_the_phone_keeps_its_events(
    client: AsyncClient, held: dict[str, int], longest: int
) -> None:
    scene = await _phone(client)
    await _counted(scene, **held)

    partly = await _report(client, scene, _event("1"), _event("2"), _event("3"))
    assert partly.status_code == 200, partly.text
    assert [one["id"] for one in partly.json()["items"]] == ["event-0001"]

    refused = await _report(client, scene, _event("2"))
    assert refused.status_code == 429, refused.text
    assert 0 < int(refused.headers["Retry-After"]) <= longest
    assert len(await _items(scene)) == 1 and await _messages(scene) == []


async def test_an_hour_later_the_phone_is_heard_again(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppDevice

    scene = await _phone(client)
    await _counted(scene, device=300)
    (row,) = await _rows(AppDevice)
    await screens._set(AppDevice, row.id, events_hour=utcnow() - timedelta(hours=2))
    assert await _outcomes(client, scene, _event("1")) == ["opened"]
    (row,) = await _rows(AppDevice)
    assert row.events_this_hour == 1 and row.last_seen_at is not None


async def test_receipts_of_what_was_committed_reach_the_phone(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.errors import conflict
    from tranibor_api.services import received

    scene = await _phone(client)
    taken = received.receive

    async def _fails_on_the_second(*args: Any, **kwargs: Any) -> Any:
        if kwargs["message"].text == "Message 2":
            raise conflict("the project cannot take it now")
        return await taken(*args, **kwargs)

    monkeypatch.setattr(received, "receive", _fails_on_the_second)
    events = (_event("1", ago=timedelta(minutes=9)), _event("2", ago=timedelta(minutes=8)), _event("3"))
    answer = await _report(client, scene, *events)
    assert answer.status_code == 200, answer.text
    assert [one["id"] for one in answer.json()["items"]] == ["event-0001"]
    assert len(await _items(scene)) == 1

    alone = await _report(client, scene, _event("2"))
    assert alone.status_code == 409, alone.text


# ───────────────────────────── on PostgreSQL ─────────────────────────────


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_wall_holds_after_each_commit(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.db.project_wall import PROJECT
    from tranibor_api.services import received

    neighbour = await screens._scene("neighbour")
    await screens._item(neighbour)
    scene = await _phone(client)
    taken = received.receive
    walls: list[str] = []

    async def _looks(session: Any, *args: Any, **kwargs: Any) -> Any:
        walls.append(str((await session.execute(text(f"SELECT {PROJECT}"))).scalar()))
        return await taken(session, *args, **kwargs)

    monkeypatch.setattr(received, "receive", _looks)
    events = (_event("1", ago=timedelta(minutes=9)), _event("2"), _event("3", number="+33698765432"))
    assert await _outcomes(client, scene, *events) == ["opened", "appended", "opened"]
    assert walls == [scene.project_id] * 3


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_phones_with_batches_in_opposite_orders(client: AsyncClient) -> None:
    scene = await _phone(client)
    office = await _on_a_phone(scene)
    assert (await _register(client, office, name="Office")).status_code == 200
    numbers = [f"+3361234{n:04}" for n in range(6)]
    now = utcnow()

    def _batch(who: str, order: list[str]) -> list[dict[str, Any]]:
        return [
            _event(f"{who}-{n}", number=number, at=(now - timedelta(minutes=30 - n)).isoformat())
            for n, number in enumerate(order)
        ]

    first, second = await asyncio.wait_for(
        asyncio.gather(
            _report(client, scene, *_batch("owner", numbers)),
            _report(client, office, *_batch("office", numbers[::-1])),
        ),
        timeout=60,
    )
    for answer in (first, second):
        assert answer.status_code == 200, answer.text
        assert len(answer.json()["items"]) == 6
    assert len(await _items(scene)) == 6 and len(await _messages(scene)) == 6


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_requests_at_once_count_alike(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation

    scene = await _phone(client)
    office = await _on_a_phone(scene)
    assert (await _register(client, office, name="Office")).status_code == 200
    await screens._set(
        AppInstallation, scene.installation_id, events_day=datetime.now(UTC).date(), events_today=997
    )
    answers = await asyncio.gather(
        _report(client, scene, *[_event(f"a{n}", number=f"+3361111{n:04}") for n in range(5)]),
        _report(client, office, *[_event(f"b{n}", number=f"+3362222{n:04}") for n in range(5)]),
    )
    taken = sum(len(one.json()["items"]) for one in answers if one.status_code == 200)
    assert {one.status_code for one in answers} <= {200, 429}
    assert taken == 3 and len(await _items(scene)) == 3
    (installation,) = await _rows(AppInstallation, AppInstallation.id == scene.installation_id)
    assert installation.events_today == 1000
