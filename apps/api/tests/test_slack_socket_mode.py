"""Slack's Socket Mode feeds the chat door's intake (S89-65, ADR 0273 §6).

The loop, the sink, the intake, the journal and the connector's sealed secrets are the real ones; only the
WebSocket and `apps.connections.open` are scripted. What is proved: an envelope is acknowledged BEFORE it is
processed, an event is routed once whatever number of connections, replicas and redeliveries carry it, and the
supervisor opens a connection only for a connector in mode `socket`, only when the switch is on.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.chat import slack_socket

from .conftest import login  # noqa: F401 - the suite's fixtures
from .kits.chat_door import BOT, INSTANCE, ORG, TEAM, _by, _link, _member, _rows

APP_TOKEN = "xapp-1-A0APP-123-secretsecretsecret"  # shape of Slack's, not a credential


def envelope(envelope_id: str, event_id: str, author: str = "U0ANN", team: str = TEAM) -> str:
    return json.dumps(
        {
            "envelope_id": envelope_id,
            "type": "events_api",
            "accepts_response_payload": False,
            "payload": {
                "team_id": team,
                "type": "event_callback",
                "event_id": event_id,
                "event_time": int(time.time()),
                "authorizations": [{"team_id": team, "user_id": BOT, "is_bot": True}],
                "event": {
                    "type": "message",
                    "channel_type": "im",
                    "user": author,
                    "user_team": team,
                    "text": "a text no row may hold",
                    "channel": "D1",
                },
            },
        }
    )


class Wire:
    """A scripted WebSocket: reads what it was given, then ends; keeps what was sent, in order."""

    def __init__(self, journal: list[str], *messages: str) -> None:
        self.incoming = list(messages)
        self.sent: list[dict[str, Any]] = []
        self.journal = journal

    async def recv(self) -> str:
        if not self.incoming:
            raise slack_socket.SocketClosedError("closed")
        return self.incoming.pop(0)

    async def send(self, data: str) -> None:
        self.sent.append(json.loads(data))
        self.journal.append(f"ack {json.loads(data)['envelope_id']}")


def connector_of(wires: list[Wire], spent: asyncio.Event) -> Any:
    """`connect` serving the given wires one after the other. The loop reads a connection to its end, and
    hands each envelope to the sink, before it asks for the next one: a connection asked for once every wire
    is used means all of them were read and processed. It sets `spent`, and that connection never comes, so
    the loop waits there until the test cancels it (it does not spin through refusals meanwhile)."""
    queue = list(wires)

    @asynccontextmanager
    async def connect(address: str) -> AsyncIterator[Wire]:
        if not queue:
            spent.set()
            await asyncio.Event().wait()
        yield queue.pop(0)

    return connect


async def opener(token: str) -> str:
    assert token == APP_TOKEN
    return "wss://wss-primary.slack.com/link/?ticket=t"


async def _no_wait(seconds: float) -> None:
    await asyncio.sleep(0)


@pytest.fixture
async def ready(client: AsyncClient, admin: str) -> dict[str, str]:
    """An organisation whose Slack connector is in mode `socket` with a sealed app-level token, and a member
    whose Slack account is PROVEN."""
    created = await client.post(
        f"{ORG}/connectors",
        json={
            "name": "slack-main",
            "kind": "chat",
            "type": "slack",
            "config": {"team_id": TEAM, "mode": "socket"},
            "secret_values": {"app_token": APP_TOKEN},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text
    ann = await _member(client, "ann@northwind.dev")
    await _link(ann, "U0ANN")
    return {"ann": ann}


def _settings(**changes: Any) -> Any:
    from tranibor_api.config import get_settings

    return get_settings().model_copy(update=changes)


async def _sink() -> Any:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.chat_socket import Sink

    async with session_scope() as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
    return Sink(org_id, "northwind", "slack-main", "slack")


#: A bound on how long a loop may take to use its wires, so a loop that never does fails the test instead of
#: hanging it. Not a pause: the run ends as soon as every wire was read (#3126).
SPENT_WITHIN_S = 30.0


async def _run(sink: Any, wires: list[Wire]) -> None:
    """Serves `wires` and returns once every one of them was read and its envelopes processed. A fixed window
    of 300 ms cancelled a loop on a loaded runner before it reached its last connection (#3126)."""
    spent = asyncio.Event()
    task = asyncio.create_task(
        slack_socket.serve(
            app_token=APP_TOKEN,
            connector="slack-main",
            instance=INSTANCE,
            sink=sink,
            connect=connector_of(wires, spent),
            opener=opener,
            sleep=_no_wait,
        )
    )
    waiter = asyncio.create_task(spent.wait())
    await asyncio.wait({waiter, task}, timeout=SPENT_WITHIN_S, return_when=asyncio.FIRST_COMPLETED)
    waiter.cancel()
    if task.done():
        await task  # `serve` only ends by cancellation: what ended it is raised here
    assert spent.is_set(), f"the loop did not use its wires within {SPENT_WITHIN_S} s"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_an_envelope_is_acknowledged_and_routed_once(
    ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acknowledged before the intake runs; and when Slack redelivers it, on the same connection, on the next
    one after a reconnect, or on another replica's, it is processed once."""
    from tranibor_api.services import chat_intake

    journal: list[str] = []
    real = chat_intake.intake

    async def watched(session: Any, org_id: str, event: Any) -> str:
        journal.append(f"intake {event.event_id}")
        return await real(session, org_id, event)

    monkeypatch.setattr(chat_intake, "intake", watched)
    hello = json.dumps({"type": "hello"})
    first = Wire(journal, hello, envelope("env-1", "Ev1"), envelope("env-1", "Ev1"))
    # A reconnect: Slack delivers the envelope it was not sure we got, on the new connection.
    second = Wire(journal, hello, envelope("env-1", "Ev1"), json.dumps({"type": "disconnect"}))
    # Another replica's connection, same event.
    other_replica = Wire(journal, hello, envelope("env-9", "Ev1"))
    sink = await _sink()
    await asyncio.gather(_run(sink, [first, second]), _run(sink, [other_replica]))
    rows = await _rows()
    assert len(_by(rows, "no_rule")) == 1, [(r.outcome, r.event_id) for r in rows]
    assert all(r.user_id == ready["ann"] for r in _by(rows, "no_rule"))
    assert _by(rows, "duplicate") and not _by(rows, "unmatched")
    # Every envelope was acknowledged, each time it came, and always before its event reached the intake.
    assert sorted(a["envelope_id"] for w in (first, second, other_replica) for a in w.sent) == [
        "env-1", "env-1", "env-1", "env-9",
    ]  # fmt: skip
    for position, line in enumerate(journal):
        if line.startswith("intake"):
            # the ack of the envelope being processed is somewhere before this line
            assert any(earlier.startswith("ack") for earlier in journal[:position])
    assert journal[journal.index("intake Ev1") - 1].startswith("ack")


async def test_no_text_token_or_payload_is_kept(ready: dict[str, str]) -> None:
    from tranibor_api.db.models import ChatEventRecord, WebhookDelivery
    from tranibor_api.db.session import session_scope

    journal: list[str] = []
    wire = Wire(journal, json.dumps({"type": "hello"}), envelope("e", "EvT"))
    await _run(await _sink(), [wire])
    async with session_scope() as session:
        everything = [
            str(vars(r))
            for model in (ChatEventRecord, WebhookDelivery)
            for r in (await session.execute(select(model))).scalars()
        ]
    blob = " ".join(everything)
    assert "a text no row may hold" not in blob and APP_TOKEN not in blob


async def test_an_envelope_of_another_workspace_is_refused_and_journaled(ready: dict[str, str]) -> None:
    journal: list[str] = []
    wire = Wire(journal, json.dumps({"type": "hello"}), envelope("e", "EvF", team="T0ELSE"))
    await _run(await _sink(), [wire])
    rows = await _rows()
    assert [r.reason for r in _by(rows, "refused")] == ["foreign_instance"]
    assert not _by(rows, "no_rule") and not _by(rows, "unmatched")
    assert wire.sent == [{"envelope_id": "e"}]  # acknowledged all the same: Slack must not resend it


async def test_an_envelope_that_is_not_an_event_is_acknowledged_and_ignored(ready: dict[str, str]) -> None:
    journal: list[str] = []
    button = json.dumps(
        {
            "envelope_id": "b",
            "type": "interactive",
            "payload": {"type": "block_actions", "team": {"id": TEAM}},
        }
    )
    wire = Wire(journal, json.dumps({"type": "hello"}), button)
    await _run(await _sink(), [wire])
    assert wire.sent == [{"envelope_id": "b"}]
    assert len(_by(await _rows(), "ignored")) == 1


async def test_the_supervisor_holds_a_connection_only_for_a_connector_in_socket_mode(
    client: AsyncClient, ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The connector in `socket` mode gets its connection (and its token reaches only the opener); one in
    mode `events` gets none; deleting the first closes its connection."""
    from tranibor_api.services import chat_socket

    created = await client.post(
        f"{ORG}/connectors",
        json={
            "name": "slack-events",
            "kind": "chat",
            "type": "slack",
            "config": {"team_id": "T0OTHER", "mode": "events"},
            "secret_values": {"signing_secret": "s" * 24, "app_token": "xapp-unused"},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text
    opened: list[str] = []
    closed: list[str] = []

    async def spy_opener(token: str) -> str:
        opened.append(token)
        return "wss://wss-primary.slack.com/link/?ticket=t"

    @asynccontextmanager
    async def idle(address: str) -> AsyncIterator[Wire]:
        wire = Wire([], json.dumps({"type": "hello"}))

        class Held(Wire):
            async def recv(self) -> str:
                if self.incoming:
                    return self.incoming.pop(0)
                try:
                    await asyncio.sleep(3600)
                finally:
                    closed.append(address)
                raise AssertionError("unreachable")

        held = Held([], *wire.incoming)
        yield held

    settings = _settings(chat_socket=True, chat_socket_scan_s=1.0)
    task = asyncio.create_task(chat_socket.supervise(settings, connect=idle, opener=spy_opener))
    for _ in range(100):
        if opened:
            break
        await asyncio.sleep(0.02)
    assert opened == [APP_TOKEN]
    await asyncio.sleep(0.1)
    assert opened == [APP_TOKEN]  # one connection, not one per scan
    removed = await client.delete(f"{ORG}/connectors/slack-main")
    assert removed.status_code in (200, 204), removed.text
    for _ in range(200):
        if closed:
            break
        await asyncio.sleep(0.02)
    assert closed, "the connection of a deleted connector was left open"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_the_supervisor_replaces_a_connection_when_the_token_changes_and_closes_it_back_in_events_mode(
    client: AsyncClient, ready: dict[str, str]
) -> None:
    """A new app-level token replaces the connection (the old one is closed, a new one is opened with the new
    token); a connector switched back to `events` loses its connection and gets no new one."""
    from tranibor_api.services import chat_socket

    opened: list[str] = []
    closed: list[str] = []

    async def spy_opener(token: str) -> str:
        opened.append(token)
        return f"wss://wss-primary.slack.com/link/?ticket={token}"

    @asynccontextmanager
    async def idle(address: str) -> AsyncIterator[Any]:
        class Held(Wire):
            async def recv(self) -> str:
                if self.incoming:
                    return self.incoming.pop(0)
                try:
                    await asyncio.sleep(3600)
                finally:
                    closed.append(address.rsplit("=", 1)[1])
                raise AssertionError("unreachable")

        yield Held([], json.dumps({"type": "hello"}))

    async def until(condition: Any) -> None:
        for _ in range(300):
            if condition():
                return
            await asyncio.sleep(0.02)
        raise AssertionError(f"not reached: opened={opened} closed={closed}")

    task = asyncio.create_task(
        chat_socket.supervise(
            _settings(chat_socket=True, chat_socket_scan_s=0.05), connect=idle, opener=spy_opener
        )
    )
    await until(lambda: opened == [APP_TOKEN])
    rotated = "xapp-1-A0APP-123-rotatedrotatedrotated"
    patched = await client.patch(
        f"{ORG}/connectors/slack-main", json={"secret_values": {"app_token": rotated}}
    )
    assert patched.status_code == 200, patched.text
    await until(lambda: opened == [APP_TOKEN, rotated] and closed == [APP_TOKEN])
    back = await client.patch(
        f"{ORG}/connectors/slack-main",
        json={
            "config": {"team_id": TEAM, "mode": "events"},
            "secret_values": {"signing_secret": "s" * 24},
            "allow_egress": True,
        },
    )
    assert back.status_code == 200, back.text
    await until(lambda: closed == [APP_TOKEN, rotated])
    await asyncio.sleep(0.3)  # several scans: nothing opens for a connector in `events` mode
    assert opened == [APP_TOKEN, rotated]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_a_failing_intake_is_tried_again_and_a_lost_event_is_journaled(
    ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The envelope is acknowledged already, so the sink tries again on ANY failure (a database error, not
    only a timeout): the second attempt routes the event once. When every attempt fails nothing escapes the
    sink, no event is routed, and the loss is a `refused` row (`intake_failed`) in the journal."""
    from sqlalchemy.exc import OperationalError
    from tranibor_api.services import chat_intake, chat_socket

    monkeypatch.setattr(chat_socket, "RETRY_PAUSE_S", 0.0)
    real = chat_intake.intake
    calls: list[str] = []
    failures = {"left": 1}

    async def flaky(session: Any, org_id: str, event: Any) -> str:
        calls.append(event.event_id)
        if failures["left"] > 0:
            failures["left"] -= 1
            raise OperationalError("insert", {}, Exception("connection reset"))
        return await real(session, org_id, event)

    monkeypatch.setattr(chat_intake, "intake", flaky)
    hello = json.dumps({"type": "hello"})
    await _run(await _sink(), [Wire([], hello, envelope("env-1", "EvR"))])
    rows = await _rows()
    assert calls == ["EvR", "EvR"]  # a timeout is not the only failure that is tried again
    assert len(_by(rows, "no_rule")) == 1 and not _by(rows, "refused")
    # Every attempt fails: no exception out of the sink, no routed row, one journaled loss.
    calls.clear()
    failures["left"] = 99
    await _run(await _sink(), [Wire([], hello, envelope("env-2", "EvL"))])
    rows = await _rows()
    assert calls == ["EvL"] * chat_socket.ATTEMPTS
    assert len(_by(rows, "no_rule")) == 1  # still only the first event's
    assert [r.reason for r in _by(rows, "refused")] == ["intake_failed"]
    assert all(r.event_id is None for r in _by(rows, "refused"))


async def test_off_starts_no_loop_and_on_starts_one(
    ready: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import chat_socket

    started: list[str] = []

    async def fake_supervise(settings: Any, **_: Any) -> None:
        started.append("supervise")
        await asyncio.sleep(3600)

    monkeypatch.setattr(chat_socket, "supervise", fake_supervise)
    # Off: the default outside a personal installation, and when the operator says so in one.
    assert chat_socket.start(_settings(env="dev")) is None
    assert chat_socket.start(_settings(env="personal", chat_socket=False)) is None
    await asyncio.sleep(0.05)
    assert started == []
    # On: by the operator, and by the personal posture when nothing is said.
    for settings in (_settings(env="dev", chat_socket=True), _settings(env="personal")):
        task = chat_socket.start(settings)
        assert task is not None
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert started == ["supervise", "supervise"]


@pytest.mark.usefixtures("client")  # its own database: the lifespan opens the engine of the settings in force
async def test_the_application_starts_the_loop_only_when_the_switch_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api import main
    from tranibor_api.services import chat_socket

    calls: list[bool] = []
    monkeypatch.setattr(chat_socket, "start", lambda settings=None: calls.append(True) or None)
    async with main.lifespan(main.create_app() if hasattr(main, "create_app") else main.app):
        pass
    assert calls == [True]  # the lifespan asks the switch exactly once; `start` decides
