"""Web Push from the installation: the routes, what is pushed, what the payload holds (S89-45, ADR 0194).

A person registers a device from their own session; the installation sends, straight to the push service,
what already waits for them (`/me/pending`), as a payload of references only. A fake sender stands in for the
push service: it records the plaintext the real one would encrypt (RFC 8291 is held by
`packages/adapters/tests/test_web_push.py`).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.notify.web_push import FakeWebPushSender, generate_vapid_private_key
from tranibor_core import utcnow

from .conftest import login
from .kits.human_actor import _decide, _member, _session
from .kits.human_requests import _request

LEA = "lea@northwind.dev"
MAX = "max@northwind.dev"
PATH = "/api/v1/me/push-subscriptions"
# A real P-256 point and a 16-octet secret: the keys a browser would hand over.
P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
CANARY = "CANARY-the-question-text-never-leaves-the-platform"


@pytest.fixture(autouse=True)
def vapid(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from tranibor_api.services import web_fetch, web_push

    monkeypatch.setenv("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY", generate_vapid_private_key())

    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]

    web_fetch.set_resolver(public)
    yield
    web_fetch.set_resolver(None)
    web_push.set_sender(None)


@pytest.fixture
def sender() -> Iterator[FakeWebPushSender]:
    from tranibor_api.services import web_push

    fake = FakeWebPushSender()
    web_push.set_sender(fake)
    yield fake
    web_push.set_sender(None)


def _body(
    name: str = "Lea's phone", endpoint: str = "https://push.example/send/abc", **extra: Any
) -> dict[str, Any]:
    return {"endpoint": endpoint, "keys": {"p256dh": P256DH, "auth": AUTH}, "device_name": name, **extra}


async def _person(app: Any, client: AsyncClient, email: str) -> AsyncClient:
    if not client.cookies.get("tranibor_session"):
        await login(client, "admin@northwind.dev")
    await _member(client, email, "contributor", [])
    return await _session(app, email)


async def _pass() -> int:
    from tranibor_api.services import web_push

    return await web_push.run_pass()


async def _subscribe(person: AsyncClient, **kwargs: Any) -> dict[str, Any]:
    response = await person.post(PATH, json=_body(**kwargs))
    assert response.status_code in {200, 201}, response.text
    return dict(response.json())


def _payloads(sender: FakeWebPushSender) -> list[dict[str, Any]]:
    """What was sent, each checked against the contract's closed schema (`additionalProperties: false`)."""
    import jsonschema
    from tranibor_contracts import load_schema

    schema = load_schema("web-push-payload.schema.json")
    payloads = [json.loads(sent.payload) for sent in sender.sent]
    for payload in payloads:
        jsonschema.validate(payload, schema, format_checker=jsonschema.FormatChecker())
    return payloads


# ───────────────────────────── the routes ─────────────────────────────


async def test_the_key_route_answers_the_installations_public_key(client: AsyncClient, admin: str) -> None:
    from tranibor_api.config import get_settings, vapid_public_key

    response = await client.get("/api/v1/push/vapid-public-key")
    assert response.status_code == 200, response.text
    assert response.json() == {"key": vapid_public_key(get_settings().web_push_vapid_private_key)}
    assert len(response.json()["key"]) == 87, "an uncompressed P-256 point, base64url"


async def test_without_a_key_web_push_is_off(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY", "")
    reset_settings_cache()
    key = await client.get("/api/v1/push/vapid-public-key")
    assert key.status_code == 404 and key.json()["code"] == "web_push_off"
    created = await client.post(PATH, json=_body())
    assert created.status_code == 409 and created.json()["code"] == "web_push_off"


async def test_a_key_of_another_curve_refuses_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from tranibor_api.config import Settings

    other = ec.generate_private_key(ec.SECP384R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    for bad in (other.decode(), "not a key"):
        with pytest.raises(ValueError, match="WEB_PUSH_VAPID_PRIVATE_KEY"):
            Settings(web_push_vapid_private_key=bad)
    with pytest.raises(ValueError, match="WEB_PUSH_SUBJECT"):
        Settings(web_push_subject="ftp://x")


async def test_the_routes_need_a_session(client: AsyncClient, org: str) -> None:
    assert (await client.get(PATH)).status_code == 401
    assert (await client.post(PATH, json=_body())).status_code == 401
    assert (await client.get("/api/v1/push/vapid-public-key")).status_code == 401


async def test_an_api_token_is_refused_with_403(client: AsyncClient, admin: str) -> None:
    token = (await client.post("/api/v1/me/tokens", json={"name": "ci"})).json()["token"]
    client.cookies.clear()
    header = {"Authorization": f"Bearer {token}"}
    for method, path in (("GET", PATH), ("POST", PATH), ("GET", "/api/v1/push/vapid-public-key")):
        response = await client.request(
            method, path, headers=header, json=_body() if method == "POST" else None
        )
        assert response.status_code == 403, f"{method} {path}: {response.status_code}"


@pytest.mark.parametrize(
    ("credential", "kind", "session_id"),
    [
        ("api_token", "user", "s1"),  # a token that carries a session id all the same
        ("frame", "user", "s1"),  # an embedded frame
        ("runner", "user", "s1"),  # an outpost's runner credential
        ("", "user", "s1"),  # a run, a door's token: a principal built any other way
        ("cookie", "machine", "s1"),  # a machine account, even with a cookie
        ("surface", "run", "s1"),
        ("cookie", "user", None),  # a cookie opened before sessions were recorded
        ("surface", "user", None),
    ],
)
def test_only_a_persons_own_session_may_register_a_device(
    credential: str, kind: str, session_id: str | None
) -> None:
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.routers.push_subscriptions import _person_session

    principal = Principal(
        user_id="u", email="u@x.dev", kind=kind, credential=credential, session_id=session_id
    )
    with pytest.raises(ApiError) as refused:
        _person_session(principal)
    assert refused.value.status_code == 403


@pytest.mark.parametrize("credential", ["cookie", "surface"])
def test_a_persons_cookie_or_surface_session_may_register_a_device(credential: str) -> None:
    from tranibor_api.rbac import Principal
    from tranibor_api.routers.push_subscriptions import _person_session

    principal = Principal(user_id="u", email="u@x.dev", credential=credential, session_id="s1")
    assert _person_session(principal) == "s1"


async def test_a_device_is_registered_listed_and_confirmed_by_posting_it_again(
    client: AsyncClient, org: str, app: Any
) -> None:
    lea = await _person(app, client, LEA)
    first = await lea.post(PATH, json=_body(kinds=["human_step"]))
    assert first.status_code == 201, first.text
    again = await lea.post(PATH, json=_body("Lea's new name"))
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    listed = (await lea.get(PATH)).json()["items"]
    assert len(listed) == 1 and listed[0]["device_name"] == "Lea's new name"
    assert listed[0]["host"] == "push.example" and listed[0]["current"] is True
    text = json.dumps(listed) + first.text
    assert "send/abc" not in text and P256DH not in text and AUTH not in text, (
        "no path, no key after creation"
    )


@pytest.mark.parametrize(
    "mutation",
    [
        {"endpoint": "http://push.example/x"},
        {"endpoint": "https://push.example:8443/x"},
        {"endpoint": "https://u:p@push.example/x"},
        {"endpoint": "https://192.0.2.7/x"},
        {"keys": {"p256dh": "AAAA", "auth": AUTH}},
        {"keys": {"p256dh": P256DH, "auth": "AAAA"}},
    ],
)
async def test_a_bad_endpoint_or_key_is_422_before_anything_is_stored(
    client: AsyncClient, org: str, app: Any, mutation: dict[str, Any]
) -> None:
    lea = await _person(app, client, LEA)
    response = await lea.post(PATH, json={**_body(), **mutation})
    assert response.status_code == 422, response.text
    assert (await lea.get(PATH)).json()["items"] == []


async def test_a_host_that_resolves_to_a_private_address_is_422(
    client: AsyncClient, org: str, app: Any
) -> None:
    from tranibor_api.services import web_fetch

    async def private(host: str) -> list[str]:
        return ["93.184.216.34", "10.0.0.8"]

    web_fetch.set_resolver(private)
    lea = await _person(app, client, LEA)
    assert (await lea.post(PATH, json=_body())).status_code == 422


async def test_an_eleventh_device_is_409(client: AsyncClient, org: str, app: Any) -> None:
    lea = await _person(app, client, LEA)
    for number in range(10):
        await _subscribe(lea, name=f"d{number}", endpoint=f"https://push.example/send/{number}")
    assert (await lea.post(PATH, json=_body("eleven", "https://push.example/send/11"))).status_code == 409


async def test_an_endpoint_posted_by_another_person_moves_to_them(
    client: AsyncClient, org: str, app: Any
) -> None:
    lea = await _person(app, client, LEA)
    max_ = await _person(app, client, MAX)
    await _subscribe(lea)
    moved = await max_.post(PATH, json=_body("Max's"))
    assert moved.status_code == 201, moved.text
    assert (await lea.get(PATH)).json()["items"] == [], "the earlier row is deleted"
    assert len((await max_.get(PATH)).json()["items"]) == 1


async def test_a_refused_move_leaves_the_other_persons_device_alone(
    client: AsyncClient, org: str, app: Any
) -> None:
    """Person B is at ten devices and posts A's endpoint: 409, and A's subscription still exists."""
    lea = await _person(app, client, LEA)
    max_ = await _person(app, client, MAX)
    await _subscribe(lea)
    for number in range(10):
        await _subscribe(max_, name=f"d{number}", endpoint=f"https://push.example/send/m{number}")
    refused = await max_.post(PATH, json=_body("Max's"))
    assert refused.status_code == 409, refused.text
    assert len((await lea.get(PATH)).json()["items"]) == 1, "nothing moved"
    assert len((await max_.get(PATH)).json()["items"]) == 10


async def test_a_move_that_cannot_be_stored_leaves_the_other_persons_device_alone(
    client: AsyncClient, org: str, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delete and the insert are one transaction: a failing audit write rolls both back."""
    from tranibor_api.routers import push_subscriptions

    lea = await _person(app, client, LEA)
    max_ = await _person(app, client, MAX)
    await _subscribe(lea)
    real = push_subscriptions.record

    async def failing(*args: Any, **kwargs: Any) -> None:
        if args[2] == "push.subscription.create":
            raise RuntimeError("the insert's own audit failed")
        await real(*args, **kwargs)

    monkeypatch.setattr(push_subscriptions, "record", failing)
    assert (await max_.post(PATH, json=_body("Max's"))).status_code == 500
    monkeypatch.setattr(push_subscriptions, "record", real)
    assert len((await lea.get(PATH)).json()["items"]) == 1, "the earlier row was not deleted"
    assert (await max_.get(PATH)).json()["items"] == []


async def test_two_first_registrations_of_one_endpoint_make_one_device(
    client: AsyncClient, org: str, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other post inserts the row between this one's read and its insert: this one confirms it (200)."""
    from tranibor_api.db.models import PushSubscription
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers import push_subscriptions

    lea = await _person(app, client, LEA)
    real = push_subscriptions.in_platform_scope
    raced: list[bool] = []

    async def other_tab_wins() -> None:
        import hashlib

        from sqlalchemy import select
        from tranibor_api.db.models import User

        endpoint = "https://push.example/send/abc"
        async with session_scope(orgs="*") as other:
            user_id = (await other.execute(select(User.id).where(User.email == LEA))).scalar_one()
            other.add(
                PushSubscription(
                    user_id=user_id,
                    endpoint=endpoint,
                    endpoint_hash=hashlib.sha256(endpoint.encode()).hexdigest(),
                    host="push.example",
                    p256dh=P256DH,
                    auth=AUTH,
                    device_name="the other tab",
                    kinds=[],
                    confirmed_at=utcnow(),
                )
            )

    @asynccontextmanager
    async def racing(session: Any) -> AsyncIterator[None]:
        if not raced:
            raced.append(True)
            await other_tab_wins()
        async with real(session):
            yield

    monkeypatch.setattr(push_subscriptions, "in_platform_scope", racing)
    response = await lea.post(PATH, json=_body("this tab"))
    assert response.status_code == 200, response.text
    assert raced, "the race was staged"
    (device,) = (await lea.get(PATH)).json()["items"]
    assert device["device_name"] == "this tab"


async def test_two_posts_of_one_endpoint_at_once_are_not_a_500(
    client: AsyncClient, org: str, app: Any
) -> None:
    lea = await _person(app, client, LEA)
    first, second = await asyncio.gather(lea.post(PATH, json=_body()), lea.post(PATH, json=_body()))
    assert {first.status_code, second.status_code} <= {200, 201}, (first.text, second.text)
    assert len((await lea.get(PATH)).json()["items"]) == 1


async def test_confirming_a_device_keeps_the_kinds_it_chose_unless_the_body_carries_them(
    client: AsyncClient, org: str, app: Any
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea, kinds=["launch", "human_step"])
    again = await lea.post(PATH, json=_body())  # the console's post at every load: no `kinds`
    assert again.status_code == 200 and again.json()["kinds"] == ["human_step", "launch"]
    changed = await lea.post(PATH, json=_body(kinds=["governed_action"]))
    assert changed.json()["kinds"] == ["governed_action"]
    cleared = await lea.post(PATH, json=_body(kinds=[]))
    assert cleared.json()["kinds"] == [], "an explicit empty list asks for every kind"


async def test_a_person_never_ends_or_tests_anothers_device(client: AsyncClient, org: str, app: Any) -> None:
    lea = await _person(app, client, LEA)
    max_ = await _person(app, client, MAX)
    mine = await _subscribe(lea)
    assert (await max_.delete(f"{PATH}/{mine['id']}")).status_code == 404
    assert (await max_.post(f"{PATH}/{mine['id']}/test")).status_code == 404
    assert (await lea.delete(f"{PATH}/{mine['id']}")).status_code == 204
    assert (await lea.get(PATH)).json()["items"] == []


async def test_creation_deletion_and_a_move_are_audited(client: AsyncClient, org: str, app: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    lea = await _person(app, client, LEA)
    max_ = await _person(app, client, MAX)
    created = await _subscribe(lea)
    await max_.post(PATH, json=_body("Max's"))
    assert (await lea.delete(f"{PATH}/{created['id']}")).status_code == 404  # already moved: nothing recorded
    live = await _subscribe(lea, name="again", endpoint="https://push.example/send/2")
    assert (await lea.delete(f"{PATH}/{live['id']}")).status_code == 204
    async with session_scope() as session:
        actions = (
            (await session.execute(select(AuditLog.action).where(AuditLog.action.like("push.%"))))
            .scalars()
            .all()
        )
    assert sorted(actions) == [
        "push.subscription.create",
        "push.subscription.create",
        "push.subscription.create",
        "push.subscription.delete",
        "push.subscription.move",
    ]


async def test_a_test_message_is_sent_and_asked_for_once_a_minute(
    client: AsyncClient, org: str, app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    mine = await _subscribe(lea)
    assert (await lea.post(f"{PATH}/{mine['id']}/test")).status_code == 202
    again = await lea.post(f"{PATH}/{mine['id']}/test")
    assert again.status_code == 429, again.text
    assert await _pass() == 1
    (payload,) = _payloads(sender)
    assert payload["kind"] == "test" and payload["title"] == "Test notification"
    assert sender.sent[0].urgent is False


# ───────────────────────────── what is pushed ─────────────────────────────


async def test_a_waiting_step_is_pushed_once_as_references_only(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    item_id, key, request_id = await _request(client, project["id"], CANARY, user=LEA, summary=CANARY)
    assert await _pass() == 1
    (payload,) = _payloads(sender)
    assert payload["kind"] == "human_step" and payload["title"] == "A step waits for your decision"
    assert payload["ref"] == {"kind": "human_step", "id": request_id} and payload["org"] == "northwind"
    assert payload["line"] == f"billing-api / {key}"
    assert payload["url"] == f"/p/billing-api/items/{item_id}#decision"
    assert set(payload) == {"v", "kind", "title", "line", "org", "ref", "url", "at"}
    assert CANARY not in sender.sent[0].payload.decode(), "the step's question never leaves the platform"
    assert sender.sent[0].urgent is True
    # a replay sends nothing twice
    assert await _pass() == 0 and len(sender.sent) == 1


async def test_two_passes_at_once_send_one_message(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    await _request(client, project["id"], "Ship", user=LEA)
    await asyncio.gather(_pass(), _pass())
    assert len(sender.sent) == 1, "a second replica sends nothing twice"


async def test_what_waited_before_the_device_was_registered_is_not_pushed(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _request(client, project["id"], "Old", user=LEA)
    await _subscribe(lea)
    assert await _pass() == 0 and sender.sent == []


async def test_a_step_for_someone_else_is_never_pushed_to_this_person(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _member(client, MAX, "contributor", [])
    await _subscribe(lea)
    await _request(client, project["id"], "For Max", user=MAX)
    assert await _pass() == 0 and sender.sent == []


async def test_a_device_only_gets_the_kinds_it_asked_for(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea, kinds=["governed_action"])
    await _request(client, project["id"], "A step", user=LEA)
    assert await _pass() == 0


async def test_a_marked_work_item_is_withheld_as_the_line(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core.restricted import WITHHELD

    lea = await _person(app, client, LEA)
    await _member(client, LEA, "org_admin", [])  # who manages the organisation reads a marked item
    await _subscribe(lea)
    item_id, key, _ = await _request(client, project["id"], "Marked", user=LEA)
    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        item.restricted_knowledge = ["hr"]
    assert await _pass() == 1
    (payload,) = _payloads(sender)
    assert payload["line"] == WITHHELD and key not in sender.sent[0].payload.decode()


async def test_more_than_three_new_items_become_one_message(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    for number in range(5):
        await _request(client, project["id"], f"Item {number}", user=LEA)
    assert await _pass() == 1
    (payload,) = _payloads(sender)
    assert payload["kind"] == "several" and payload["line"] == "5 items wait for you"
    assert await _pass() == 0


async def test_a_several_message_counts_what_waits_now_not_every_burst_ever_covered(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    first = [(await _request(client, project["id"], f"A{n}", user=LEA))[0] for n in range(5)]
    assert await _pass() == 1
    assert _payloads(sender)[-1]["line"] == "5 items wait for you"
    for item_id in first:
        assert (await _decide(app, LEA, item_id)).status_code in {200, 201, 202}
    for number in range(4):
        await _request(client, project["id"], f"B{number}", user=LEA)
    assert await _pass() == 1
    assert _payloads(sender)[-1]["kind"] == "several"
    assert _payloads(sender)[-1]["line"] == "4 items wait for you", "the decided burst is not counted"


async def test_a_several_message_whose_items_are_all_decided_is_moot(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_push

    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    ids = [(await _request(client, project["id"], f"A{n}", user=LEA))[0] for n in range(5)]
    async with session_scope() as session:
        await web_push.enqueue_pending(session, web_push.utcnow())
    for item_id in ids:
        await _decide(app, LEA, item_id)
    assert await _pass() == 0 and sender.sent == []


async def test_a_second_replica_that_read_the_same_due_rows_takes_nothing(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    """Both takers read the due rows before either claims; the compare-and-swap lets exactly one through."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_push
    from tranibor_core import utcnow

    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    await _request(client, project["id"], "Ship", user=LEA)
    async with session_scope() as session:
        await web_push.enqueue_pending(session, utcnow())
    both_read = asyncio.Event()
    first_done = asyncio.Event()
    reads: list[str] = []

    class Gate:
        """A session whose first `get` waits: for the other's read (the first), for the first's commit."""

        def __init__(self, session: Any, name: str) -> None:
            self.session, self.name, self.waited = session, name, False

        def __getattr__(self, attribute: str) -> Any:
            return getattr(self.session, attribute)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            if not self.waited:
                self.waited = True
                reads.append(self.name)
                if self.name == "first":
                    await both_read.wait()
                else:
                    both_read.set()
                    await first_done.wait()
            return await self.session.get(*args, **kwargs)

    async def taker(name: str) -> list[Any]:
        async with session_scope(orgs="*") as session:
            work = await web_push.take(Gate(session, name), utcnow())  # type: ignore[arg-type]
        if name == "first":
            first_done.set()
        return work

    first_task = asyncio.create_task(taker("first"))
    await asyncio.sleep(0.2)
    second_task = asyncio.create_task(taker("second"))
    first_work, second_work = await asyncio.gather(first_task, second_task)
    assert reads == ["first", "second"], "both read the due rows before either claimed"
    assert len(first_work) == 1 and second_work == [], "the swap on the due time lets one taker through"


async def test_a_subscription_of_a_revoked_session_is_swept(client: AsyncClient, org: str, app: Any) -> None:
    from sqlalchemy import select, update
    from tranibor_api.db.models import PushSubscription, UserSession
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    lea = await _person(app, client, LEA)
    other = await _session(app, LEA)
    await _subscribe(lea, name="kept", endpoint="https://push.example/send/1")
    await _subscribe(other, name="revoked", endpoint="https://push.example/send/2")
    async with session_scope(orgs="*") as session:
        sid = (
            await session.execute(
                select(PushSubscription.session_id).where(PushSubscription.device_name == "revoked")
            )
        ).scalar_one()
        await session.execute(update(UserSession).where(UserSession.id == sid).values(revoked_at=utcnow()))
    await _pass()
    assert [d["device_name"] for d in (await lea.get(PATH)).json()["items"]] == ["kept"]


async def test_an_item_decided_before_it_is_sent_is_moot(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import PushDelivery
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_push
    from tranibor_core import utcnow

    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    item_id, _, _ = await _request(client, project["id"], "Ship", user=LEA)
    async with session_scope() as session:
        await web_push.enqueue_pending(session, utcnow())
    assert (await _decide(app, LEA, item_id)).status_code in {200, 201, 202}
    assert await _pass() == 0 and sender.sent == []
    async with session_scope() as session:
        assert (await session.execute(select(PushDelivery.status))).scalars().all() == ["moot"]


async def test_a_proposal_from_an_event_is_pushed(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    """A proposal an event rule filed waits in `/me/pending` like the rest (S89-67): it is pushed too."""
    from sqlalchemy import select
    from tranibor_api.db.models import EventProposal, Project, PushSubscription, User
    from tranibor_api.db.session import session_scope

    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    async with session_scope(orgs="*") as session:
        user_id = (await session.execute(select(User.id).where(User.email == LEA))).scalar_one()
        registered = (await session.execute(select(PushSubscription.created_at))).scalar_one()
        row = await session.get(Project, project["id"])
        assert row is not None
        proposal = EventProposal(
            org_id=row.org_id,
            user_id=user_id,
            project_id=row.id,
            rule_id="r",
            connector="c",
            event_id="e",
            source="slack",
            workflow="w",
            title=CANARY,
            # Explicit: SQLite rounds `now()` to the second, so the row would look older than the device.
            created_at=registered + timedelta(seconds=1),
            expires_at=utcnow() + timedelta(days=7),
        )
        session.add(proposal)
        await session.flush()
        proposal_id = proposal.id
    assert await _pass() == 1
    (payload,) = _payloads(sender)
    assert payload["kind"] == "event_proposal" and payload["title"] == "An event proposes to start work"
    assert payload["ref"] == {"kind": "event_proposal", "id": proposal_id} and payload["org"] == "northwind"
    assert payload["line"] == "in billing-api"
    assert payload["url"] == f"/space?proposal={proposal_id}"
    assert CANARY not in sender.sent[0].payload.decode(), "the proposal's title never leaves the platform"
    assert sender.sent[0].urgent is True
    assert await _pass() == 0 and len(sender.sent) == 1
    chosen = await _subscribe(lea, kinds=["event_proposal"])
    assert chosen["kinds"] == ["event_proposal"], "a device may ask for these alone"


@pytest.mark.parametrize("failure", ["exception", "database_error"])
async def test_one_message_that_cannot_be_built_does_not_stop_the_others(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    sender: FakeWebPushSender,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """One broken row is recorded and left; a failed statement must not abort the pass on PostgreSQL."""
    from sqlalchemy import select, text
    from tranibor_api.db.models import PushDelivery
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_push

    lea = await _person(app, client, LEA)
    max_ = await _person(app, client, MAX)
    await _subscribe(lea)
    await _subscribe(max_, name="Max's", endpoint="https://push.example/send/max")
    _, _, broken = await _request(client, project["id"], "For Lea", user=LEA)
    _, _, sound = await _request(client, project["id"], "For Max", user=MAX)
    real = web_push.payload_for_item

    async def failing(session: Any, item: Any) -> dict[str, Any]:
        if item.id != broken:
            return await real(session, item)
        if failure == "database_error":
            await session.execute(text("SELECT * FROM no_such_table"))
        raise LookupError("no payload")

    monkeypatch.setattr(web_push, "payload_for_item", failing)
    assert await _pass() == 1
    (payload,) = _payloads(sender)
    assert payload["ref"]["id"] == sound
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(PushDelivery.reference, PushDelivery.status))).all()
    assert sorted(tuple(row) for row in rows) == sorted([(broken, "failed"), (sound, "sent")])
    shown = (await lea.get(PATH)).json()["items"][0]["last_failure"]
    # The driver names a failed statement its own way: SQLite and PostgreSQL differ.
    expected = {"LookupError"} if failure == "exception" else {"OperationalError", "ProgrammingError"}
    assert shown.removeprefix("payload ") in expected
    assert await _pass() == 0, "a failed message is not taken again"


def test_every_pending_kind_has_a_title() -> None:
    """A kind `/me/pending` can list and the push cannot name stops the messages of everyone."""
    from typing import get_args

    from tranibor_api.schemas.pending import PendingKind
    from tranibor_api.schemas.push import WANTED_KINDS, PushKind
    from tranibor_api.services import web_push
    from tranibor_api.services.notice_words import PUSH_TITLES_FR
    from tranibor_contracts import load_schema

    kinds = set(get_args(PendingKind))
    schema = load_schema("web-push-payload.schema.json")
    assert kinds <= set(web_push.TITLES), "no title"
    assert kinds == set(web_push.LISTED_KINDS), "not treated as a listed kind"
    assert kinds <= set(PUSH_TITLES_FR), "no French title"
    assert kinds <= set(get_args(PushKind)) and kinds <= set(WANTED_KINDS), "a device cannot ask for it"
    assert kinds <= set(schema["properties"]["kind"]["enum"]), "the contract refuses it"


# ───────────────────────────── the push service's answers ─────────────────────────────


async def test_a_gone_subscription_is_deleted(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    sender.answers = [410]
    await _request(client, project["id"], "Ship", user=LEA)
    await _pass()
    assert (await lea.get(PATH)).json()["items"] == []


async def test_a_5xx_is_retried_with_a_growing_delay_then_dropped_and_shown(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    from sqlalchemy import select, update
    from tranibor_api.db.models import PushDelivery
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_push
    from tranibor_core import utcnow

    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    sender.answers = [503] * web_push.MAX_ATTEMPTS
    await _request(client, project["id"], "Ship", user=LEA)
    delays: list[float] = []
    for _ in range(web_push.MAX_ATTEMPTS):
        assert await _pass() == 1
        async with session_scope() as session:
            row = (await session.execute(select(PushDelivery))).scalar_one()
            if row.status == "queued":
                from tranibor_core.domain import aware

                due = aware(row.next_attempt_at)
                assert due is not None
                delays.append((due - utcnow()).total_seconds())
            await session.execute(
                update(PushDelivery).values(next_attempt_at=utcnow() - timedelta(seconds=1))
            )
    assert delays == sorted(delays) and delays[-1] > delays[0] * 2, "the delay grows"
    assert await _pass() == 0, "after five attempts the message is dropped"
    assert len(sender.sent) == web_push.MAX_ATTEMPTS
    shown = (await lea.get(PATH)).json()["items"][0]
    assert shown["last_failure"] == "retry 503" or shown["last_failure"] == "retry 503".strip()
    async with session_scope() as session:
        assert (await session.execute(select(PushDelivery.status))).scalars().all() == ["dropped"]


async def test_a_refused_message_is_not_retried_and_the_failure_is_shown(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    sender.answers = [400]
    await _request(client, project["id"], "Ship", user=LEA)
    await _pass()
    await _pass()
    assert len(sender.sent) == 1
    assert (await lea.get(PATH)).json()["items"][0]["last_failure"] == "refused 400"


# ───────────────────────────── a subscription lives with its session ─────────────────────────────


async def test_signing_out_ends_the_devices_of_that_session(client: AsyncClient, org: str, app: Any) -> None:
    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    assert (await lea.post("/api/v1/auth/logout")).status_code == 204
    from sqlalchemy import func, select
    from tranibor_api.db.models import PushSubscription
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        assert (await session.execute(select(func.count()).select_from(PushSubscription))).scalar_one() == 0


async def test_ending_a_session_from_my_account_ends_its_devices_and_only_its(
    client: AsyncClient, org: str, app: Any
) -> None:
    lea = await _person(app, client, LEA)
    other = await _session(app, LEA)
    await _subscribe(lea, name="first", endpoint="https://push.example/send/1")
    mine = await _subscribe(other, name="second", endpoint="https://push.example/send/2")
    sessions = (await lea.get("/api/v1/me/sessions", params={"current": True})).json()["items"]
    assert (await lea.delete(f"/api/v1/me/sessions/{sessions[0]['id']}")).status_code == 204
    from sqlalchemy import select
    from tranibor_api.db.models import PushSubscription
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        left = (await session.execute(select(PushSubscription.id))).scalars().all()
    assert left == [mine["id"]]


async def test_ending_the_other_sessions_ends_their_devices(client: AsyncClient, org: str, app: Any) -> None:
    lea = await _person(app, client, LEA)
    other = await _session(app, LEA)
    await _subscribe(lea, name="kept", endpoint="https://push.example/send/1")
    await _subscribe(other, name="ended", endpoint="https://push.example/send/2")
    assert (await lea.post("/api/v1/me/sessions/end-others")).status_code == 200
    assert [d["device_name"] for d in (await lea.get(PATH)).json()["items"]] == ["kept"]


async def test_a_subscription_not_confirmed_for_thirty_days_is_sent_nothing_and_deleted(
    client: AsyncClient, project: dict[str, Any], app: Any, sender: FakeWebPushSender
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import PushSubscription
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    await _request(client, project["id"], "Ship", user=LEA)
    async with session_scope() as session:
        await session.execute(update(PushSubscription).values(confirmed_at=utcnow() - timedelta(days=31)))
    assert await _pass() == 0 and sender.sent == []
    assert (await lea.get(PATH)).json()["items"] == []


async def test_confirming_again_keeps_a_device_alive(
    client: AsyncClient, org: str, app: Any, sender: FakeWebPushSender
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import PushSubscription
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    lea = await _person(app, client, LEA)
    await _subscribe(lea)
    async with session_scope() as session:
        await session.execute(update(PushSubscription).values(confirmed_at=utcnow() - timedelta(days=29)))
    await _subscribe(lea)  # the console posts again at every load
    async with session_scope() as session:
        await session.execute(update(PushSubscription).values(created_at=utcnow() - timedelta(days=31)))
    await _pass()
    assert len((await lea.get(PATH)).json()["items"]) == 1


async def test_the_relay_is_not_on_the_path() -> None:
    """The sender knows no relay: its only network is the endpoint's own address (ADR 0194 §5)."""
    import inspect

    from tranibor_adapters.notify import web_push

    source = inspect.getsource(web_push)
    assert "relay" not in source.lower().replace("the relay is not on this path: nothing here knows it", "")
