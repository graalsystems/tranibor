"""The personal notice outbox and its delivery (S89-68, ADR 0246 §1, §3, §4, §5).

The channels are the suite's recorders; the Slack and e-mail channels run for real, against a recorder.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_core import utcnow

pytestmark = pytest.mark.asyncio

LEA = "lea@northwind.example"
TEAM = "T0NORTH"


class Recorder:
    """A channel that answers what it is told to, and keeps what it was sent."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers) or ["sent"]
        self.sent: list[dict[str, Any]] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if answer == "sent":
            self.sent.append({"to": who.user.email, **payload})
        return str(answer)


@pytest.fixture(autouse=True)
def _reset() -> Any:
    from tranibor_api.services import personal_notices

    yield
    personal_notices.set_channels(None)
    personal_notices.set_notifier_factory(None)


def _channels(**named: Recorder) -> None:
    from tranibor_api.services import personal_notices

    personal_notices.set_channels(
        {name: named.get(name) or Recorder("not_reachable") for name in personal_notices.CHANNELS}
    )


async def _scene(app: Any, org: str) -> tuple[str, str]:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        user = User(email=LEA, display_name="Lea")
        session.add(user)
        await session.flush()
        session.add(Membership(org_id=organisation.id, user_id=user.id, role="member"))
        return organisation.id, user.id


def _payload(**refs: str) -> dict[str, Any]:
    return {
        "kind": "human_step",
        "title": "A step is waiting for you",
        "line": "billing-api · K-1",
        "url": "https://console.example/p/billing-api/items/1",
        "refs": refs,
    }


async def _queue(org_id: str, user_id: str, reference: str = "r1", **refs: str) -> bool:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        return await personal_notices.queue(
            session,
            org_id=org_id,
            user_id=user_id,
            kind="human_step",
            reference=reference,
            payload=_payload(**refs),
        )


async def _deliver(**kwargs: Any) -> dict[str, int]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        return await personal_notices.deliver_due(session, **kwargs)


async def _rows() -> list[Any]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (await session.execute(select(PersonalNotice).order_by(PersonalNotice.reference))).scalars()
        )


async def test_a_retried_act_queues_one_notice(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    assert await _queue(org_id, user_id) is True
    assert await _queue(org_id, user_id) is False
    assert len(await _rows()) == 1


async def test_an_unknown_kind_queues_nothing_and_does_not_raise(app: Any, org: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    org_id, user_id = await _scene(app, org)
    async with session_scope(orgs="*") as session:
        queued = await personal_notices.queue(
            session, org_id=org_id, user_id=user_id, kind="gossip", reference="x", payload={}
        )
    assert queued is False and await _rows() == []


async def test_the_next_channel_takes_a_notice_the_first_cannot(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    await _queue(org_id, user_id)
    slack = Recorder("sent")
    _channels(slack=slack)
    counts = await _deliver()
    assert counts["sent"] == 1
    (row,) = await _rows()
    assert (row.status, row.channel) == ("sent", "slack")
    assert [o["outcome"] for o in row.outcomes] == ["not_reachable", "sent"]
    assert slack.sent[0]["to"] == LEA and slack.sent[0]["line"] == "billing-api · K-1"


async def test_the_person_s_order_is_followed(app: Any, org: str) -> None:
    from tranibor_api.db.models import NoticeChannel
    from tranibor_api.db.session import session_scope

    org_id, user_id = await _scene(app, org)
    async with session_scope(orgs="*") as session:
        session.add(NoticeChannel(org_id=org_id, user_id=user_id, channels=["email", "slack"]))
    await _queue(org_id, user_id)
    slack, email = Recorder("sent"), Recorder("sent")
    _channels(slack=slack, email=email)
    await _deliver()
    assert email.sent and not slack.sent


async def test_an_empty_order_tells_the_person_nothing_outside_the_console(app: Any, org: str) -> None:
    from tranibor_api.db.models import NoticeChannel
    from tranibor_api.db.session import session_scope

    org_id, user_id = await _scene(app, org)
    async with session_scope(orgs="*") as session:
        session.add(NoticeChannel(org_id=org_id, user_id=user_id, channels=[]))
    await _queue(org_id, user_id)
    slack = Recorder("sent")
    _channels(slack=slack)
    await _deliver()
    assert not slack.sent
    assert (await _rows())[0].status == "undelivered"


async def test_undelivered_is_recorded(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    await _queue(org_id, user_id)
    _channels()
    counts = await _deliver()
    assert counts["undelivered"] == 1
    (row,) = await _rows()
    assert row.status == "undelivered" and row.closed_at is not None
    assert [o["channel"] for o in row.outcomes] == ["web_push", "slack", "email"]


async def test_a_failing_channel_is_retried_then_the_next_takes_over(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    await _queue(org_id, user_id)
    slack = Recorder(RuntimeError("down"))
    email = Recorder("sent")
    _channels(slack=slack, email=email)
    now = utcnow()
    for attempt in range(5):
        counts = await _deliver(now=now + timedelta(hours=attempt))
        if attempt < 4:
            assert counts["waiting"] == 1, attempt
            assert not email.sent
    (row,) = await _rows()
    assert (row.status, row.channel) == ("sent", "email")
    assert [o["outcome"] for o in row.outcomes].count("failed") == 5


async def test_a_notice_not_yet_due_waits(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    await _queue(org_id, user_id)
    slack = Recorder(RuntimeError("down"))
    _channels(slack=slack)
    await _deliver()
    again = await _deliver()  # a second pass at once: the delay has not passed
    assert sum(again.values()) == 0


async def test_a_decided_step_is_moot(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    await _queue(org_id, user_id, request_id="no-such-request")
    slack = Recorder("sent")
    _channels(slack=slack)
    counts = await _deliver()
    assert counts["moot"] == 1 and not slack.sent
    assert (await _rows())[0].status == "moot"


async def test_several_things_become_one_message(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    for n in range(5):
        await _queue(org_id, user_id, reference=f"r{n}")
    slack = Recorder("sent")
    _channels(slack=slack)
    await _deliver()
    assert len(slack.sent) == 1 and slack.sent[0]["kind"] == "several"
    assert "5" in slack.sent[0]["line"]
    assert {r.status for r in await _rows()} == {"sent"}


async def test_three_things_are_three_messages(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    for n in range(3):
        await _queue(org_id, user_id, reference=f"r{n}")
    slack = Recorder("sent")
    _channels(slack=slack)
    await _deliver()
    assert len(slack.sent) == 3


async def test_old_closed_rows_are_forgotten(app: Any, org: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    org_id, user_id = await _scene(app, org)
    await _queue(org_id, user_id)
    _channels(slack=Recorder("sent"))
    await _deliver()
    async with session_scope(orgs="*") as session:
        assert await personal_notices.forget_old(session) == 0
        assert await personal_notices.forget_old(session, now=utcnow() + timedelta(days=31)) == 1


# ─────────────────────────────── the real Slack and e-mail channels ───────────────────────────────


class Notifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []

    async def send(self, channel: str, message: Any) -> None:
        self.sent.append((channel, message))


async def _connectors(org_id: str, user_id: str, *, verified: bool, team: str = TEAM) -> Notifier:
    from tranibor_api.db.models import LinkedAccount, Organization, OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, org_id)
        assert organisation is not None
        organisation.settings = {"notice_connectors": {"slack": "slack-app", "email": "mail"}}
        session.add(
            OrgConnector(
                org_id=org_id,
                name="slack-app",
                kind="chat",
                type="slack",
                config={"team_id": TEAM},
                secret_refs={},
            )
        )
        session.add(
            OrgConnector(org_id=org_id, name="mail", kind="notify", type="email", config={}, secret_refs={})
        )
        session.add(
            LinkedAccount(
                org_id=org_id,
                user_id=user_id,
                provider="slack",
                base_url=f"https://slack.com/{team}",
                external_id="U123",
                login="lea",
                verified=verified,
            )
        )
    notifier = Notifier()
    personal_notices.set_notifier_factory(lambda channel, config: notifier)
    return notifier


@pytest.fixture
def _bot_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.services import personal_notices

    async def resolved(session: Any, connector: Any) -> dict[str, Any]:
        return {"bot_token": "xoxb-test"} if connector.kind == "chat" else {}

    monkeypatch.setattr(personal_notices, "_resolved", resolved)


def _only(name: str) -> None:
    from tranibor_api.db.models import NoticeChannel  # noqa: F401
    from tranibor_api.services import personal_notices

    real = personal_notices._DEFAULT_CHANNELS
    personal_notices.set_channels({n: real[n] if n == name else Recorder("not_reachable") for n in real})


async def test_a_slack_direct_message_goes_to_the_proven_id_with_a_link_only(
    app: Any, org: str, _bot_token: None
) -> None:
    org_id, user_id = await _scene(app, org)
    notifier = await _connectors(org_id, user_id, verified=True)
    await _queue(org_id, user_id)
    _only("slack")
    await _deliver()
    ((to, message),) = notifier.sent
    assert to == "U123" and message.url and not message.actions


async def test_an_unverified_slack_account_is_not_reachable(app: Any, org: str, _bot_token: None) -> None:
    org_id, user_id = await _scene(app, org)
    notifier = await _connectors(org_id, user_id, verified=False)
    await _queue(org_id, user_id)
    _only("slack")
    await _deliver()
    assert notifier.sent == [] and (await _rows())[0].status == "undelivered"


async def test_a_slack_account_of_another_team_is_not_reachable(app: Any, org: str, _bot_token: None) -> None:
    org_id, user_id = await _scene(app, org)
    notifier = await _connectors(org_id, user_id, verified=True, team="T0OTHER")
    await _queue(org_id, user_id)
    _only("slack")
    await _deliver()
    assert notifier.sent == []


async def test_without_a_connector_slack_and_email_are_not_reachable(app: Any, org: str) -> None:
    org_id, user_id = await _scene(app, org)
    await _queue(org_id, user_id)
    await _deliver()
    assert (await _rows())[0].status == "undelivered"


async def test_email_goes_to_my_own_address_only(app: Any, org: str, _bot_token: None) -> None:
    org_id, user_id = await _scene(app, org)
    notifier = await _connectors(org_id, user_id, verified=False)
    await _queue(org_id, user_id)
    _only("email")
    await _deliver()
    ((to, message),) = notifier.sent
    assert to == LEA and "billing-api" in message.body


async def test_a_canary_in_the_question_reaches_no_channel() -> None:
    from tranibor_api.services.personal_notices import payload_of

    parameters = payload_of.__code__.co_varnames[
        : payload_of.__code__.co_argcount + payload_of.__code__.co_kwonlyargcount
    ]
    assert not {"question", "title", "text", "summary", "body"} & set(parameters)


async def test_a_marked_item_is_withheld_on_every_channel() -> None:
    from tranibor_api.services.personal_notices import payload_of
    from tranibor_core.restricted import WITHHELD

    marked = payload_of("human_step", project_slug="p", tracker_key="K-1", url="u", marked=True)
    assert marked["line"] == WITHHELD and "K-1" not in str(marked)


async def test_a_reassignment_tells_the_new_assignee_and_nobody_else(
    client: Any, project: dict[str, Any], app: Any
) -> None:
    from .kits.human_actor import _member, _waiting_ticket, _workflow

    person_only = _workflow("{type: human, user: lea@northwind.dev}")
    item_id, request_id = await _waiting_ticket(client, project["id"], person_only)
    await _member(client, "lea@northwind.dev", "contributor", [])
    await _member(client, "max@northwind.dev", "contributor", [])
    path = f"/api/v1/work-items/{item_id}/human-requests/{request_id}/assignee"
    moved = await client.post(path, json={"user": "max@northwind.dev", "reason": "on leave"})
    assert moved.status_code == 200, moved.text
    (row,) = await _rows()
    assert (row.kind, row.reference) == ("human_step", request_id)
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        owner = await session.get(User, row.user_id)
    assert owner is not None and owner.email == "max@northwind.dev"
    again = await client.post(path, json={"user": "max@northwind.dev", "reason": "again"})
    assert again.status_code == 200 and len(await _rows()) == 1
