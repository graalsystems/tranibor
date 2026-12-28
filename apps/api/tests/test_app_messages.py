"""The people of an app are told on their devices that something waits (S112-27, ADR 0391, ADR 0194).

A device of an app is a push subscription that names its installation: registered, listed and ended by the
app's own routes, and told one thing, how much waits for its person there. No name, no value."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.notify.web_push import FakeWebPushSender, generate_vapid_private_key
from tranibor_core import utcnow

from .test_app_screens import TASK, Scene, _add, _ask, _item, _manifest, _scene, _set

# A real P-256 point and a 16-octet secret: the keys a browser would hand over.
P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
CONSOLE = "/api/v1/me/push-subscriptions"
CUSTOMER = "Zebulon Roofing"
CLIENT = "Camille-Canary"


@pytest.fixture(autouse=True)
def vapid(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services import web_fetch, web_push

    monkeypatch.setenv("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY", generate_vapid_private_key())
    reset_settings_cache()

    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]

    web_fetch.set_resolver(public)
    yield
    web_fetch.set_resolver(None)
    web_push.set_sender(None)
    reset_settings_cache()


@pytest.fixture
def sender() -> Iterator[FakeWebPushSender]:
    from tranibor_api.services import web_push

    fake = FakeWebPushSender()
    web_push.set_sender(fake)
    yield fake


def _body(endpoint: str = "https://push.example/send/app", **extra: Any) -> dict[str, Any]:
    return {"endpoint": endpoint, "keys": {"p256dh": P256DH, "auth": AUTH}, "device_name": "Phone", **extra}


def _app(summary_at: str | None = None, **notifications: Any) -> dict[str, Any]:
    document = _manifest()
    document["notifications"] = {**notifications, **({"summary_at": summary_at} if summary_at else {})}
    return document


async def _person(app_slug: str = "north", *, document: dict[str, Any] | None = None, **more: Any) -> Scene:
    from tranibor_api.db.models import AppInstallation

    scene = await _scene(app_slug, document=document or _app(), **more)
    await _set(AppInstallation, scene.installation_id, customer=CUSTOMER)
    return scene


async def _waits(scene: Scene, **more: Any) -> tuple[str, str]:
    """A reminder drafted and its owner asked."""
    fields = {"client": CLIENT, "amount": 4815, "due_on": "2026-12-12"}
    item = await _item(scene, "reminder", "drafted", fields)
    return item, await _ask(scene, item, "t-approve", kind="task", payload=TASK, **more)


async def _decide(request_id: str) -> None:
    from tranibor_api.db.models import HumanRequest

    await _set(HumanRequest, request_id, decided_at=utcnow(), decided_by="x", decision="approve")


async def _device(scene: Scene, *, since: datetime | None = None, name: str = "a") -> str:
    """A device of the app, as the app's route leaves it."""
    from tranibor_api.db.models import PushSubscription

    endpoint = f"https://push.example/send/{scene.app}/{name}"
    since = since or utcnow() - timedelta(days=1)
    return await _add(
        PushSubscription(
            user_id=scene.user_id,
            installation_id=scene.installation_id,
            endpoint=endpoint,
            endpoint_hash=hashlib.sha256(endpoint.encode()).hexdigest(),
            host="push.example",
            p256dh=P256DH,
            auth=AUTH,
            device_name=name,
            kinds=[],
            created_at=since,
            confirmed_at=utcnow(),
        )
    )


async def _enqueue(now: datetime) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_push

    async with session_scope(orgs="*") as session:
        await web_push.enqueue_pending(session, now)


async def _rows(device: str) -> list[tuple[str, str, str]]:
    from tranibor_api.db.models import PushDelivery
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(PushDelivery.kind, PushDelivery.reference, PushDelivery.status)
            .where(PushDelivery.subscription_id == device)
            .order_by(PushDelivery.created_at, PushDelivery.id)
        )
        return [tuple(row) for row in rows.all()]


async def _pass() -> int:
    from tranibor_api.services import web_push

    return await web_push.run_pass()


def _payloads(sender: FakeWebPushSender) -> list[dict[str, Any]]:
    """What was sent, each checked against the contract's closed schema."""
    import jsonschema
    from tranibor_contracts import load_schema

    schema = load_schema("web-push-payload.schema.json")
    payloads = [json.loads(sent.payload) for sent in sender.sent]
    for payload in payloads:
        jsonschema.validate(payload, schema, format_checker=jsonschema.FormatChecker())
    return payloads


# ───────────────────────────── the devices ─────────────────────────────


def _url(scene: Scene, id: str = "") -> str:
    return scene.url("/push-subscriptions") + (f"/{id}" if id else "")


async def _register(client: AsyncClient, scene: Scene, **body: Any) -> Any:
    return await client.post(_url(scene), headers=scene.headers, json=_body(**body))


async def test_a_device_of_an_app_is_its_installation_s_only(client: AsyncClient, admin: str) -> None:
    from tranibor_api.config import get_settings, vapid_public_key

    north, south = await _person("north"), await _person("south")
    client.cookies.clear()
    created = await _register(client, north)
    assert created.status_code == 201, created.text
    again = await _register(client, north)
    assert again.status_code == 200 and again.json()["id"] == created.json()["id"]
    listed = (await client.get(_url(north), headers=north.headers)).json()
    assert listed["public_key"] == vapid_public_key(get_settings().web_push_vapid_private_key)
    assert [(d["id"], d["current"]) for d in listed["items"]] == [(created.json()["id"], True)]
    assert (await client.get(_url(south), headers=south.headers)).json()["items"] == []
    # The other installation neither ends it nor takes its endpoint, though the wall hides the row from it.
    ended = await client.delete(_url(south, created.json()["id"]), headers=south.headers)
    assert ended.status_code == 404
    taken = await _register(client, south)
    assert taken.status_code == 409 and taken.json()["code"] == "endpoint_in_use", taken.text
    done = await client.delete(_url(north, created.json()["id"]), headers=north.headers)
    assert done.status_code == 204
    assert (await client.get(_url(north), headers=north.headers)).json()["items"] == []


async def test_the_console_and_an_app_touch_only_their_own(client: AsyncClient, admin: str) -> None:
    """One person with both: the console's session, the app's grant."""
    from tranibor_api.db.models import AppGrant, User
    from tranibor_api.db.session import session_scope

    scene = await _person()
    async with session_scope(orgs="*") as session:
        me = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        session.add(
            AppGrant(org_id=scene.org_id, installation_id=scene.installation_id, user_id=me.id, role="owner")
        )
    of_console = await client.post(CONSOLE, json=_body("https://push.example/send/console"))
    assert of_console.status_code == 201, of_console.text
    # The console's cookie opens the app too: the same person, the app's routes.
    of_app = await client.post(_url(scene), json=_body())
    assert of_app.status_code == 201, of_app.text
    console_id, app_id = of_console.json()["id"], of_app.json()["id"]
    assert [d["id"] for d in (await client.get(CONSOLE)).json()["items"]] == [console_id]
    assert [d["id"] for d in (await client.get(_url(scene))).json()["items"]] == [app_id]
    assert (await client.delete(f"{CONSOLE}/{app_id}")).status_code == 404
    assert (await client.post(f"{CONSOLE}/{app_id}/test")).status_code == 404
    assert (await client.delete(_url(scene, console_id))).status_code == 404
    for path, endpoint in ((CONSOLE, "app"), (_url(scene), "console")):
        crossed = await client.post(path, json=_body(f"https://push.example/send/{endpoint}"))
        assert crossed.status_code == 409 and crossed.json()["code"] == "endpoint_in_use", crossed.text


async def test_the_rules_of_an_endpoint_are_the_console_s(client: AsyncClient, admin: str) -> None:
    scene = await _person()
    client.cookies.clear()
    bad = await _register(client, scene, endpoint="http://127.0.0.1/x")
    assert bad.status_code == 422, bad.text
    for n in range(10):
        assert (await _register(client, scene, endpoint=f"https://push.example/{n}")).status_code == 201
    full = await _register(client, scene, endpoint="https://push.example/11")
    assert full.status_code == 409, full.text


async def test_an_endpoint_moves_to_the_next_person_of_the_same_app(client: AsyncClient, admin: str) -> None:
    first = await _person("north")
    client.cookies.clear()
    assert (await _register(client, first)).status_code == 201
    second = await _second_person(first)
    moved = await _register(client, second)
    assert moved.status_code == 201, moved.text
    assert (await client.get(_url(first), headers=first.headers)).json()["items"] == []


async def _second_person(scene: Scene) -> Scene:
    from dataclasses import replace

    from starlette.requests import Request
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AppGrant, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = User(email="second@example.org", display_name="Second")
        session.add(user)
        await session.flush()
        session.add(
            AppGrant(
                org_id=scene.org_id, installation_id=scene.installation_id, user_id=user.id, role="owner"
            )
        )
        opened = await open_app_session(
            session,
            user,
            installation_id=scene.installation_id,
            client="browser",
            request=Request(
                {"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"}
            ),
            settings=get_settings(),
        )
        value = app_session_value(opened, get_settings())
        return replace(scene, user_id=user.id, headers={"Authorization": f"Bearer cha_{value}"})


async def test_without_a_key_an_app_has_no_notices(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    scene = await _person()
    client.cookies.clear()
    monkeypatch.setenv("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY", "")
    reset_settings_cache()
    assert (await client.get(_url(scene), headers=scene.headers)).json() == {"public_key": None, "items": []}
    refused = await _register(client, scene)
    assert refused.status_code == 409 and refused.json()["code"] == "web_push_off"


# ───────────────────────────── the messages ─────────────────────────────


async def test_the_message_opens_the_app_and_names_nothing(
    client: AsyncClient, admin: str, sender: FakeWebPushSender
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    scene = await _person(language="fr")
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, scene.org_id)
        assert organisation is not None
        organisation.settings = {"language": "en"}  # the installation's language is the one that counts
    device = await _device(scene)
    _, request = await _waits(scene)
    assert await _pass() == 1
    (payload,) = _payloads(sender)
    assert payload["kind"] == "app_decisions"
    assert payload["title"] == "Des décisions vous attendent dans une application"  # lang: fr-ok
    assert payload["line"] == "1 à décider"  # lang: fr-ok
    assert payload["url"] == "/a/northwind/north/s"
    assert payload["ref"] == {"kind": "app_decisions", "id": scene.installation_id}
    said = json.dumps(payload, ensure_ascii=False)
    for secret in (CUSTOMER, "Zebulon", CLIENT, "4815", "kind reminder", "north-", "c-north"):
        assert secret not in said
    assert sender.sent[0].urgent is True
    assert await _rows(device) == [("app_decisions", request, "sent")]
    assert await _pass() == 0


@pytest.mark.parametrize(
    ("summary_at", "days"),
    [
        # Paris goes to summer time on 28 March 2027 and back on 31 October.
        ("07:30", (date(2027, 3, 27), date(2027, 3, 29))),
        ("07:30", (date(2027, 10, 30), date(2027, 11, 1))),
        # A time that does not exist on one night, and one that comes twice on the other.
        ("02:30", (date(2027, 3, 27), date(2027, 3, 29))),
        ("02:30", (date(2027, 10, 30), date(2027, 11, 1))),
    ],
)
async def test_a_summary_comes_once_a_day_at_the_customer_s_time(
    client: AsyncClient, admin: str, summary_at: str, days: tuple[date, date]
) -> None:
    paris = ZoneInfo("Europe/Paris")
    scene = await _person(document=_app(summary_at), time_zone="Europe/Paris")
    await _waits(scene)
    first, last = days
    now = datetime(first.year, first.month, first.day, tzinfo=paris).astimezone(UTC)
    end = datetime(last.year, last.month, last.day, 23, tzinfo=paris).astimezone(UTC)
    device = await _device(scene, since=now)
    said: list[datetime] = []
    while now <= end:
        before = len(await _rows(device))
        await _enqueue(now)
        if len(await _rows(device)) > before:
            said.append(now.astimezone(paris))
        now += timedelta(minutes=10)
    assert [s.date() for s in said] == [first + timedelta(days=n) for n in range(3)]
    for told in said:
        # 02:30 does not exist on 28 March: said as the clocks show 03:30.
        hour = summary_at
        if summary_at == "02:30" and told.date() == date(2027, 3, 28):
            hour = "03:30"
        assert told.strftime("%H:%M") == hour, told


async def test_the_same_three_are_said_again_tomorrow(client: AsyncClient, admin: str) -> None:
    scene = await _person(document=_app("07:30"), time_zone="UTC")
    for _ in range(3):
        await _waits(scene)
    morning = datetime(2027, 1, 5, 7, 30, tzinfo=UTC)
    device = await _device(scene, since=morning - timedelta(days=1))
    await _enqueue(morning - timedelta(minutes=1))
    assert await _rows(device) == []
    await _enqueue(morning)
    await _enqueue(morning + timedelta(hours=3))
    await _enqueue(morning + timedelta(days=1))
    assert await _rows(device) == [
        ("app_decisions", "2027-01-05", "queued"),
        ("app_decisions", "2027-01-06", "queued"),
    ]


async def test_nothing_that_waits_later_in_the_day_is_said_before_tomorrow(
    client: AsyncClient, admin: str
) -> None:
    scene = await _person(document=_app("07:30"), time_zone="UTC")
    morning = datetime(2027, 1, 5, 7, 30, tzinfo=UTC)
    device = await _device(scene, since=morning - timedelta(days=1))
    await _enqueue(morning)
    await _waits(scene)
    await _enqueue(morning + timedelta(hours=2))
    assert await _rows(device) == [("app_decisions", "2027-01-05", "moot")]
    # A device registered after the hour is told the next day, not at once.
    late = await _device(scene, since=morning + timedelta(hours=2), name="late")
    await _enqueue(morning + timedelta(hours=3))
    assert await _rows(late) == []


async def test_deciding_one_sends_nothing(client: AsyncClient, admin: str, sender: FakeWebPushSender) -> None:
    scene = await _person()
    device = await _device(scene)
    start = utcnow()
    asked = [(await _waits(scene, requested_at=start - timedelta(minutes=3 - n)))[1] for n in range(3)]
    await _enqueue(start)
    assert await _rows(device) == [("app_decisions", asked[2], "queued")]
    # The newest is decided: an older one is now the newest, and it is not news.
    await _decide(asked[2])
    await _enqueue(start + timedelta(minutes=11))
    await _decide(asked[1])
    await _enqueue(start + timedelta(minutes=22))
    assert [row[1] for row in await _rows(device)] == [asked[2]]


async def test_one_message_per_new_decision_ten_minutes_apart(client: AsyncClient, admin: str) -> None:
    scene = await _person()
    device = await _device(scene)
    start = utcnow()
    _, first = await _waits(scene, requested_at=start)
    await _enqueue(start)
    _, second = await _waits(scene, requested_at=start + timedelta(minutes=1))
    await _enqueue(start + timedelta(minutes=2))
    assert [row[1] for row in await _rows(device)] == [first]
    await _enqueue(start + timedelta(minutes=11))
    await _enqueue(start + timedelta(minutes=30))
    assert [row[1] for row in await _rows(device)] == [first, second]


async def test_what_waited_before_the_device_and_an_app_that_says_nothing(
    client: AsyncClient, admin: str
) -> None:
    quiet = await _person("quiet", document=_app(decisions=False))
    await _waits(quiet)
    scene = await _person("north")
    await _waits(scene, requested_at=utcnow() - timedelta(days=2))
    devices = [await _device(quiet), await _device(scene)]
    await _enqueue(utcnow())
    assert [await _rows(device) for device in devices] == [[], []]


async def test_a_retry_sends_the_app_s_message_again(
    client: AsyncClient, admin: str, sender: FakeWebPushSender
) -> None:
    from tranibor_api.db.models import PushDelivery
    from tranibor_api.db.session import session_scope

    async def due_again() -> None:
        async with session_scope(orgs="*") as session:
            row = (await session.execute(select(PushDelivery))).scalar_one()
            row.next_attempt_at = utcnow() - timedelta(seconds=1)

    from tranibor_api.db.models import Organization

    scene = await _person()
    # The organisation speaks French, the installation English: the app's message is the installation's.
    await _set(Organization, scene.org_id, settings={"language": "fr"})
    await _device(scene)
    _, request = await _waits(scene)
    sender.answers.extend([503, 503])
    assert await _pass() == 1
    await due_again()
    assert await _pass() == 1
    first, second = _payloads(sender)
    assert second["url"] == first["url"] == "/a/northwind/north/s"
    assert second["line"] == first["line"] == "1 to decide"
    assert second["title"] == first["title"] == "Decisions wait for you in an app"
    # Decided meanwhile: nothing is said.
    await _decide(request)
    await due_again()
    assert await _pass() == 0


async def test_what_is_counted_is_the_person_s_in_that_installation(
    client: AsyncClient, admin: str, sender: FakeWebPushSender
) -> None:
    """Two customers of one organisation, and a role that answers for nobody."""
    from tranibor_api.db.models import AppGrant, AppInstallation, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import signals

    north, south = await _person("north"), await _person("south")
    async with session_scope(orgs="*") as session:
        session.add(
            AppGrant(
                org_id=south.org_id,
                installation_id=south.installation_id,
                user_id=north.user_id,
                role="owner",
            )
        )
    for _ in range(2):
        await _waits(south)

    async def count(scene: Scene, user_id: str) -> int:
        async with session_scope(orgs="*") as session:
            installation = await session.get(AppInstallation, scene.installation_id)
            user = await session.get(User, user_id)
            assert installation is not None and user is not None
            return (await signals.waiting(session, installation, user)).count

    assert await count(north, north.user_id) == 0
    assert await count(south, north.user_id) == 2
    await _waits(north)
    assert await count(north, north.user_id) == 1
    assert await count(north, south.user_id) == 0, "no grant there"
    office = await _person("office-app", role="office")
    await _waits(office)
    assert await count(office, office.user_id) == 0
    await _set(AppInstallation, north.installation_id, suspended_at=utcnow())
    assert await count(north, north.user_id) == 0


async def test_an_app_person_gets_no_console_notice(
    client: AsyncClient, admin: str, sender: FakeWebPushSender
) -> None:
    from tranibor_api.db.models import HumanRequest, Organization, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user
    from tranibor_api.services import personal_notices
    from tranibor_api.services.my_pending import pending_for

    scene = await _person()
    await _device(scene)
    item, request = await _waits(scene)
    client.cookies.clear()
    assert (await client.get("/api/v1/me/pending", headers=scene.headers)).status_code == 403
    assert (await client.get(CONSOLE, headers=scene.headers)).status_code == 403
    async with session_scope(orgs="*") as session:
        user = await session.get(User, scene.user_id)
        organisation = await session.get(Organization, scene.org_id)
        row = await session.get(HumanRequest, request)
        work_item = await session.get(WorkItem, item)
        assert user and organisation and row and work_item
        assert await pending_for(session, await principal_for_user(session, user, narrow=False)) == []
        who = personal_notices.Recipient(organisation, user)
        assert await personal_notices.reach_of(session, who, "web_push") == "no_device"
        assert await personal_notices.tell_the_step(session, item=work_item, row=row) is False
    assert await _pass() == 1
    assert [p["kind"] for p in _payloads(sender)] == ["app_decisions"]
