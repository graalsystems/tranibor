"""The chat door: `POST /webhooks/chat/{org}/{connector}` (S89-64, ADR 0267 §5, §7 and §8).

A vendor posts a delivery. The door verifies it at the installation (Slack's `v0` signature, the workspace),
answers within three seconds, deduplicates on the connector and the vendor's event id, addresses the
event only through VERIFIED links of the connector's instance, and journals what it decided, never the
text. These tests post to the real route with a real signature, over the real connector, secret and
links; no session is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from .conftest import login

ORG = "/api/v1/orgs/northwind"
DOOR = "/api/v1/webhooks/chat/northwind/slack-main"
TEAM = "T0NORTH"
INSTANCE = f"https://slack.com/{TEAM}"
SECRET = "8f742231b10e8888abcd99yyyzzz85a5"  # Slack's documentation example, not a credential
TEXT = "please look at the Q3 numbers, margin 41.7 percent"  # what no row may ever hold
BOT = "U0BOT"


def sign(body: bytes, *, ts: int | None = None, secret: str = SECRET) -> dict[str, str]:
    stamp = int(time.time()) if ts is None else ts
    digest = hmac.new(secret.encode(), b"v0:" + str(stamp).encode() + b":" + body, hashlib.sha256).hexdigest()
    return {
        "X-Slack-Request-Timestamp": str(stamp),
        "X-Slack-Signature": f"v0={digest}",
        "Content-Type": "application/json",
    }


def message(event_id: str, text: str, *, author: str = "U0AUTHOR", team: str = TEAM) -> bytes:
    return json.dumps(
        {
            "token": "legacy-verification-token-slack-still-posts",
            "team_id": team,
            "type": "event_callback",
            "event_id": event_id,
            "event_time": int(time.time()),
            "authorizations": [{"team_id": team, "user_id": BOT, "is_bot": True}],
            "event": {
                "type": "message",
                "channel_type": "channel",
                "user": author,
                "user_team": team,
                "text": text,
                "channel": "C1",
            },
        }
    ).encode()


@pytest.fixture(autouse=True)
def _the_minute_does_not_turn_mid_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """The journal collapses repeats within a minute: pin the intake's clock to the middle of one, so a test
    that runs across a minute boundary does not see two rows where it expects one."""
    from tranibor_api.services import chat_intake
    from tranibor_core import utcnow

    monkeypatch.setattr(chat_intake, "utcnow", lambda: utcnow().replace(second=30, microsecond=0))


@pytest.fixture
async def door(app: Any) -> AsyncIterator[AsyncClient]:
    """A client with no session: the door is open to whoever signs."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def _member(client: AsyncClient, email: str) -> str:
    added = await client.post(f"{ORG}/members", json={"email": email, "role": "contributor"})
    assert added.status_code == 201, added.text
    return str(added.json()["user_id"])


async def _configure(client: AsyncClient, *, name: str = "slack-main", team: str = TEAM) -> None:
    created = await client.post(
        f"{ORG}/connectors",
        json={
            "name": name,
            "kind": "chat",
            "type": "slack",
            "config": {"team_id": team},
            "secret_values": {"signing_secret": SECRET},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text


async def _link(
    user_id: str,
    slack_id: str,
    *,
    verified: bool = True,
    instance: str = INSTANCE,
    org_slug: str = "northwind",
    provider: str = "slack",
) -> None:
    from tranibor_api.db.models import LinkedAccount, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == org_slug))
        ).scalar_one()
        session.add(
            LinkedAccount(
                org_id=org_id,
                user_id=user_id,
                provider=provider,
                base_url=instance,
                external_id=slack_id,
                login=slack_id,
                verified=verified,
                verified_at=utcnow() if verified else None,
                connector=provider if verified else None,
                created_by="x@northwind.dev",
            )
        )


async def _org_id(slug: str) -> str:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return str(
            (await session.execute(select(Organization.id).where(Organization.slug == slug))).scalar_one()
        )


async def _second_organisation(monkeypatch: pytest.MonkeyPatch, name: str = "slack-main") -> str:
    """The community edition opens one organisation through the API, so the second is written directly,
    with a chat connector of its own whose signing secret is an environment reference."""
    from tranibor_api.db.models import Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    monkeypatch.setenv("CONNECTOR_S89_64_SECOND", SECRET)
    async with session_scope() as session:
        other = Organization(slug="second", name="Second")
        session.add(other)
        await session.flush()
        session.add(
            OrgConnector(
                org_id=other.id, name=name, kind="chat", type="slack", config={"team_id": TEAM},
                secret_refs={"signing_secret": "env:CONNECTOR_S89_64_SECOND"},
            )
        )  # fmt: skip
        return other.id


async def _rows() -> list[Any]:
    from tranibor_api.db.models import ChatEventRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        found = (
            await session.execute(select(ChatEventRecord).order_by(ChatEventRecord.received_at))
        ).scalars()
        return list(found)


def _by(rows: list[Any], outcome: str) -> list[Any]:
    return [r for r in rows if r.outcome == outcome]


@pytest.fixture
async def ready(client: AsyncClient, admin: str) -> dict[str, str]:
    """An organisation with a Slack connector and two members whose Slack accounts are PROVEN."""
    await _configure(client)
    members = {
        "ann": await _member(client, "ann@northwind.dev"),
        "bob": await _member(client, "bob@northwind.dev"),
    }
    await _link(members["ann"], "U0ANN")
    await _link(members["bob"], "U0BOB")
    return members


# ───────────────────────────── addressing ─────────────────────────────


async def test_an_event_reaches_only_the_member_whose_account_is_proven(
    client: AsyncClient, door: AsyncClient, ready: dict[str, str]
) -> None:
    carol = await _member(client, "carol@northwind.dev")
    dave = await _member(client, "dave@northwind.dev")
    erin = await _member(client, "erin@northwind.dev")
    await _link(carol, "U0CAROL", verified=False)  # an administrator's declaration is not a proof
    await _link(dave, "U0DAVE", instance="https://slack.com/T0ELSEWHERE")  # the same tool, another workspace
    await _link(erin, "U0ERIN")
    frank = await _member(client, "frank@northwind.dev")
    await _link(
        frank, "U0FRANK", provider="github"
    )  # proven, same id and instance, but another tool's account
    removed = await client.delete(f"{ORG}/members/{erin}")
    assert removed.status_code in (200, 204), removed.text  # a former member

    body = message("Ev001", f"<@U0ANN> <@U0BOB> <@U0CAROL> <@U0DAVE> <@U0ERIN> <@U0FRANK> <@U0NOBODY> {TEXT}")
    answer = await door.post(DOOR, content=body, headers=sign(body))

    assert answer.status_code == 200 and answer.json() == {"status": "accepted"}
    rows = await _rows()
    routed = _by(rows, "no_rule")
    assert sorted(r.user_id for r in routed) == sorted([ready["ann"], ready["bob"]]), (
        "two mentioned members make two rows, each addressed to its own member"
    )
    assert len(_by(rows, "unmatched")) == 5, (
        "a declared link, another workspace, a former member, another provider's account, nobody"
    )
    assert all(r.user_id is None for r in _by(rows, "unmatched"))
    assert all(r.event_id == "Ev001" and r.kind == "mention" for r in rows)
    for name in ("U0CAROL", "U0DAVE", "U0ERIN", "U0FRANK", "U0NOBODY"):
        assert name not in await _journal_text(), "the vendor id of a person no link names is written nowhere"


async def test_an_account_of_another_organisation_does_not_route_here(
    client: AsyncClient, door: AsyncClient, ready: dict[str, str]
) -> None:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(Organization(slug="other", name="Other"))
        stranger = User(email="stranger@other.dev", display_name="Stranger")
        session.add(stranger)
        await session.flush()
        stranger_id = stranger.id
    await _link(stranger_id, "U0STRANGER", org_slug="other")

    body = message("Ev002", "<@U0STRANGER>")
    answer = await door.post(DOOR, content=body, headers=sign(body))

    assert answer.status_code == 200
    [row] = await _rows()
    assert row.outcome == "unmatched" and row.user_id is None


async def test_a_name_in_a_shared_channel_is_not_taken_for_our_member(
    door: AsyncClient, ready: dict[str, str]
) -> None:
    """Slack Connect: the delivery does not say whose workspace a mentioned id is of, and the same id may be
    a guest's. An instance nobody stated is not the connector's, so it matches no link."""
    shared = json.loads(message("Ev004", "<@U0ANN>"))
    shared["is_ext_shared_channel"] = True
    body = json.dumps(shared).encode()

    answer = await door.post(DOOR, content=body, headers=sign(body))

    assert answer.status_code == 200
    [row] = await _rows()
    assert row.outcome == "unmatched" and row.user_id is None


async def test_a_direct_message_is_addressed_to_its_author(door: AsyncClient, ready: dict[str, str]) -> None:
    body = json.dumps(
        {
            "team_id": TEAM,
            "type": "event_callback",
            "event_id": "Ev003",
            "event_time": int(time.time()),
            "event": {
                "type": "message",
                "channel_type": "im",
                "user": "U0ANN",
                "user_team": TEAM,
                "text": TEXT,
                "channel": "D1",
            },
        }
    ).encode()

    answer = await door.post(DOOR, content=body, headers=sign(body))

    assert answer.status_code == 200
    [row] = await _rows()
    assert (row.outcome, row.user_id, row.kind) == ("no_rule", ready["ann"], "direct_message")


async def test_a_member_mentioned_twice_is_one_row(door: AsyncClient, ready: dict[str, str]) -> None:
    body = message("Ev005", "<@U0ANN> and <@U0ANN> again")

    assert (await door.post(DOOR, content=body, headers=sign(body))).status_code == 200

    [row] = await _rows()
    assert (row.outcome, row.user_id) == ("no_rule", ready["ann"])


# ───────────────────────────── verification ─────────────────────────────


async def test_a_delivery_nobody_vouches_for_is_refused_and_journaled_without_its_content(
    door: AsyncClient, ready: dict[str, str]
) -> None:
    body = message("Ev010", f"<@U0ANN> {TEXT}")
    now = int(time.time())
    tampered = body.replace(b"U0ANN", b"U0BOB")
    attempts = {
        "bad_signature": (body, sign(body, secret="not-the-signing-secret")),
        "changed body": (tampered, sign(body)),
        "stale": (body, sign(body, ts=now - 3600)),
        "future": (body, sign(body, ts=now + 3600)),
        "missing_signature": (body, {"Content-Type": "application/json"}),
        "other workspace": (message("Ev011", "<@U0ANN>", team="T0OTHER"), None),
    }
    for label, (content, headers) in attempts.items():
        answer = await door.post(DOOR, content=content, headers=headers or sign(content))
        assert answer.status_code == 401, label

    rows = await _rows()
    assert {r.outcome for r in rows} == {"refused"}
    assert {r.reason for r in rows} == {"bad_signature", "stale", "missing_signature", "foreign_instance"}
    assert all(r.user_id is None and r.event_id is None for r in rows)
    assert not any(r.outcome == "no_rule" for r in rows), "nothing was addressed"
    assert TEXT not in await _journal_text()


async def test_a_refused_delivery_does_not_grow_the_journal_without_bound(
    door: AsyncClient, ready: dict[str, str]
) -> None:
    body = message("Ev012", "<@U0ANN>")
    for _ in range(5):
        assert (await door.post(DOOR, content=body, headers=sign(body, secret="x"))).status_code == 401
    assert len(await _rows()) == 1


async def test_a_url_verification_is_answered_only_once_it_is_signed(
    door: AsyncClient, ready: dict[str, str]
) -> None:
    body = json.dumps(
        {"type": "url_verification", "challenge": "3eZbrw1aBm2rZgRNFdxV2595E9CY3gmdALWMmHkvFXO7tYXAYM8P"}
    ).encode()

    unsigned = await door.post(DOOR, content=body, headers={"Content-Type": "application/json"})
    signed = await door.post(DOOR, content=body, headers=sign(body))

    assert unsigned.status_code == 401 and "3eZbrw" not in unsigned.text
    assert signed.status_code == 200 and signed.json() == {
        "challenge": "3eZbrw1aBm2rZgRNFdxV2595E9CY3gmdALWMmHkvFXO7tYXAYM8P"
    }


async def test_the_door_knows_only_the_organisations_chat_connectors(
    client: AsyncClient, door: AsyncClient, ready: dict[str, str]
) -> None:
    other = await client.post(
        f"{ORG}/connectors",
        json={"name": "slack-oidc", "kind": "chat_account", "type": "slack-oidc",
              "config": {"client_id": "c", "allowed_tenants": [TEAM]},
              "secret_values": {"client_secret": "s"}, "allow_egress": True},
    )  # fmt: skip
    assert other.status_code == 201, other.text
    body = message("Ev020", "<@U0ANN>")
    for path in (
        "/api/v1/webhooks/chat/northwind/nothing",
        "/api/v1/webhooks/chat/nowhere/slack-main",
        "/api/v1/webhooks/chat/northwind/slack-oidc",
    ):
        assert (await door.post(path, content=body, headers=sign(body))).status_code == 404, path
    assert await _rows() == []


async def test_a_chat_connector_of_another_organisation_or_kind_does_not_answer_here(
    client: AsyncClient, door: AsyncClient, ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers import chat_events

    await _second_organisation(monkeypatch, "slack-elsewhere")
    async with session_scope() as session:
        main = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "slack-main"))
        ).scalar_one()
        session.add(
            OrgConnector(  # same type and secret, but not a chat connector
                org_id=main.org_id, name="slack-notify", kind="notify", type=main.type,
                config=main.config, secret_refs=main.secret_refs,
            )
        )  # fmt: skip
    body = message("Ev021", "<@U0ANN>")

    for path in (
        "/api/v1/webhooks/chat/northwind/slack-elsewhere",  # a chat connector, of the other organisation
        "/api/v1/webhooks/chat/northwind/slack-notify",  # same organisation, same type, another kind
    ):
        assert (await door.post(path, content=body, headers=sign(body))).status_code == 404, path
    assert await _rows() == []

    narrowed: list[Any] = []
    real = chat_events.limit_to_organisations

    async def spy(session: Any, slugs: Any) -> None:
        narrowed.append(list(slugs))
        await real(session, slugs)

    monkeypatch.setattr(chat_events, "limit_to_organisations", spy)
    assert (await door.post(DOOR, content=body, headers=sign(body))).status_code == 200
    assert narrowed == [["northwind"]], (
        "the route has no principal: its session is narrowed to the organisation"
    )


async def test_an_oversized_delivery_is_refused_before_it_is_read(
    door: AsyncClient, ready: dict[str, str]
) -> None:
    from tranibor_api.routers.chat_events import MAX_BODY

    body = b"x" * (MAX_BODY + 1)

    answer = await door.post(DOOR, content=body, headers=sign(body))

    assert answer.status_code == 413
    assert await _rows() == []


async def test_a_connector_whose_secret_cannot_be_read_answers_503_and_says_why(
    door: AsyncClient, ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.routers import chat_events
    from tranibor_core.secrets import SecretNotFound

    async def unreadable(*args: Any, **kwargs: Any) -> Any:
        raise SecretNotFound("signing_secret")

    monkeypatch.setattr(chat_events, "resolved_configuration", unreadable)
    body = message("Ev022", "<@U0ANN>")

    for _ in range(3):
        assert (await door.post(DOOR, content=body, headers=sign(body))).status_code == 503

    [row] = await _rows()
    assert (row.outcome, row.reason) == ("refused", "unusable"), "journaled once a minute, not per post"


# ───────────────────────────── deduplication ─────────────────────────────


async def test_a_retry_of_the_same_event_is_processed_once(door: AsyncClient, ready: dict[str, str]) -> None:
    body = message("Ev030", "<@U0ANN> <@U0BOB>")
    first = await door.post(DOOR, content=body, headers=sign(body))
    retried = await door.post(DOOR, content=body, headers={**sign(body), "X-Slack-Retry-Num": "1"})
    another = message("Ev031", "<@U0ANN>")
    later = await door.post(DOOR, content=another, headers=sign(another))

    assert [r.json()["status"] for r in (first, retried, later)] == ["accepted", "duplicate", "accepted"]
    rows = await _rows()
    assert len(_by(rows, "no_rule")) == 3, "ann and bob once for Ev030, ann for Ev031: the retry added none"
    [duplicate] = _by(rows, "duplicate")
    assert duplicate.event_id == "Ev030" and duplicate.user_id is None


async def test_the_same_event_id_of_two_connectors_is_two_events(
    client: AsyncClient, door: AsyncClient, ready: dict[str, str]
) -> None:
    await _configure(client, name="slack-second")
    body = message("Ev040", "<@U0ANN>")
    for name in ("slack-main", "slack-second"):
        answer = await door.post(f"/api/v1/webhooks/chat/northwind/{name}", content=body, headers=sign(body))
        assert answer.json() == {"status": "accepted"}
    assert len(_by(await _rows(), "no_rule")) == 2


async def test_the_dedup_key_is_scoped_to_the_organisation(
    door: AsyncClient, ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _second_organisation(monkeypatch)
    body = message("Ev041", "<@U0ANN>")

    first = await door.post(DOOR, content=body, headers=sign(body))
    other = await door.post("/api/v1/webhooks/chat/second/slack-main", content=body, headers=sign(body))

    assert first.json() == other.json() == {"status": "accepted"}, (
        "one organisation's event is not the other's replay"
    )
    by_org = {r.org_id: r.outcome for r in await _rows()}
    assert by_org == {await _org_id("northwind"): "no_rule", await _org_id("second"): "unmatched"}


# ───────────────────────────── the journal ─────────────────────────────


async def _journal_text() -> str:
    """Every row of every table the door writes or could leak into, as text."""
    from tranibor_api.db.models import AuditLog, ChatEventRecord, WebhookDelivery
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        found: list[Any] = []
        for model in (ChatEventRecord, WebhookDelivery, AuditLog):
            found += list((await session.execute(select(model))).scalars())
    return " ".join(str(vars(row)) for row in found)


async def test_the_journal_holds_outcomes_never_the_text(door: AsyncClient, ready: dict[str, str]) -> None:
    body = message("Ev050", f"<@U0ANN> {TEXT}")
    assert (await door.post(DOOR, content=body, headers=sign(body))).status_code == 200
    interaction = json.dumps(
        {"type": "block_actions", "team": {"id": TEAM}, "actions": [{"value": TEXT}]}
    ).encode()
    assert (await door.post(DOOR, content=interaction, headers=sign(interaction))).json() == {
        "status": "ignored"
    }

    stored = await _journal_text()

    assert TEXT not in stored and "legacy-verification-token" not in stored and SECRET not in stored
    assert "X-Slack-Signature" not in stored and "v0=" not in stored
    rows = await _rows()
    assert sorted(r.outcome for r in rows) == ["ignored", "no_rule"], "a button is journaled `ignored`"
    from tranibor_api.db.models import ChatEventRecord

    assert {c.name for c in ChatEventRecord.__table__.columns} == {
        "id", "org_id", "connector", "source", "event_id", "kind", "user_id", "rule_id", "outcome", "reason",
        "received_at",
    }, "no column can hold a payload, a text or a header"  # fmt: skip


async def test_ignored_deliveries_and_replays_do_not_grow_the_journal_without_bound(
    door: AsyncClient, ready: dict[str, str]
) -> None:
    """A signed workspace can post buttons and replays as it likes: each collapses to one row a minute."""
    for n in range(4):
        button = json.dumps({"type": "block_actions", "team": {"id": TEAM}, "actions": [{"n": n}]}).encode()
        assert (await door.post(DOOR, content=button, headers=sign(button))).json() == {"status": "ignored"}
    body = message("Ev055", "<@U0ANN>")
    answers = [(await door.post(DOOR, content=body, headers=sign(body))).json()["status"] for _ in range(5)]

    rows = await _rows()
    assert answers == ["accepted"] + ["duplicate"] * 4
    assert (len(_by(rows, "ignored")), len(_by(rows, "duplicate")), len(_by(rows, "no_rule"))) == (1, 1, 1)


# ───────────────────────────── the deadline ─────────────────────────────


async def test_the_door_answers_within_three_seconds_and_keeps_nothing_it_did_not_finish(
    door: AsyncClient, ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import chat_intake

    assert chat_intake.DEADLINE_S < 3, "Slack's limit"
    started = asyncio.Event()

    async def never(*args: Any, **kwargs: Any) -> Any:
        started.set()
        await asyncio.sleep(30)

    body = message("Ev060", "<@U0ANN>")
    with monkeypatch.context() as slowed:
        slowed.setattr(chat_intake, "DEADLINE_S", 0.2)
        slowed.setattr(chat_intake, "route", never)
        began = time.monotonic()
        slow = await door.post(DOOR, content=body, headers=sign(body))
        elapsed = time.monotonic() - began
    retried = await door.post(DOOR, content=body, headers={**sign(body), "X-Slack-Retry-Num": "1"})

    assert started.is_set() and slow.status_code == 503 and elapsed < 3
    assert [r.outcome for r in await _rows()] == ["no_rule"], (
        "the rolled-back delivery claimed nothing: the retry is processed, not a duplicate"
    )
    assert retried.json() == {"status": "accepted"}


async def test_the_door_needs_no_session_and_a_session_adds_nothing(
    client: AsyncClient, ready: dict[str, str]
) -> None:
    await login(client, "ann@northwind.dev")
    body = message("Ev070", "<@U0ANN>")
    unsigned = await client.post(DOOR, content=body, headers={"Content-Type": "application/json"})
    assert unsigned.status_code == 401, "being signed in is not a signature"
