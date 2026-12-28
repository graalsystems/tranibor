"""An open screen of an app is told that something changed (S112-27, ADR 0391).

The stream is read as a browser reads it, through the application, chunk by chunk. On PostgreSQL
(`TRANIBOR_TEST_SUITE_ON_POSTGRES`) an event leaves at commit and comes back by the relay, and the stream's
own questions are asked behind the project's wall."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from tranibor_contracts import EventType
from tranibor_core import utcnow

from .test_app_screens import Scene, _add, _item, _manifest, _scene, _set

EVERY_SCREEN = ["today", "reminders", "new-quote"]


@pytest.fixture(autouse=True)
async def relay(app: Any) -> AsyncIterator[None]:
    """What `lifespan` starts on PostgreSQL: this replica's LISTEN. And the loop `sse_starlette` kept."""
    from sse_starlette.sse import AppStatus
    from tranibor_api.config import get_settings
    from tranibor_api.events import PostgresRelay

    if hasattr(AppStatus, "should_exit_event"):
        AppStatus.should_exit_event = None
    settings = get_settings()
    if settings.is_sqlite:
        yield
        return
    listening = PostgresRelay(settings.database_url)
    listening.start()
    await asyncio.wait_for(listening.attached.wait(), 10)
    yield
    await listening.stop()


class Stream:
    """One `streamAppEvents` as a proxy sees it."""

    def __init__(self, app: Any, scene: Scene, headers: dict[str, str] | None = None) -> None:
        self.chunks: asyncio.Queue[str] = asyncio.Queue()
        self.status = 0
        self.media = ""
        self._left = asyncio.Event()
        self._asked = False
        self._text = ""
        path = scene.url("/events/stream")
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "server": ("test", 80),
            "client": ("127.0.0.1", 1),
            "headers": [
                (b"host", b"test"),
                *((k.lower().encode(), v.encode()) for k, v in (headers or scene.headers).items()),
            ],
        }
        self.project_id = scene.project_id
        self.task = asyncio.create_task(app(scope, self._receive, self._send))

    async def _receive(self) -> dict[str, Any]:
        if not self._asked:
            self._asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self._left.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.media = dict(message["headers"]).get(b"content-type", b"").decode()
        else:
            self.chunks.put_nowait(message.get("body", b"").decode())

    async def block(self, wait: float = 2.0) -> str:
        """The next block of the stream: a message or a comment."""
        async with asyncio.timeout(wait):
            while "\r\n\r\n" not in self._text:
                self._text += await self.chunks.get()
        found, self._text = self._text.split("\r\n\r\n", 1)
        return found

    async def changed(self, wait: float = 2.0) -> dict[str, Any]:
        lines = dict(line.split(": ", 1) for line in (await self.block(wait)).split("\r\n"))
        assert lines["event"] == "changed", lines
        return dict(json.loads(lines["data"]))

    async def silent(self, wait: float = 1.5) -> None:
        with pytest.raises(TimeoutError):
            found = await self.block(wait)
            raise AssertionError(f"nothing was to be said: {found}")

    async def listening(self) -> Stream:
        from tranibor_api.events import get_bus

        async with asyncio.timeout(10):
            while not (self.status and get_bus().subscriber_count(f"project-id:{self.project_id}")):
                assert not self.task.done(), "the stream ended before it listened"
                await asyncio.sleep(0.01)
        assert self.status == 200
        return self

    async def close(self) -> None:
        self._left.set()
        async with asyncio.timeout(10):
            await self.task


@pytest.fixture
async def open_stream(app: Any) -> AsyncIterator[Any]:
    opened: list[Stream] = []

    async def open_(scene: Scene, headers: dict[str, str] | None = None) -> Stream:
        stream = Stream(app, scene, headers)
        opened.append(stream)
        return await stream.listening()

    yield open_
    for stream in opened:
        await stream.close()


async def _say(scene: Scene, type_: EventType, *, slug: str | None = None, **data: Any) -> None:
    """An event of the scene's project, written and published as the platform does it."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.events import persist_event

    async with session_scope(orgs="*") as session:
        await persist_event(
            session,
            type_,
            project_id=scene.project_id,
            project_slug=slug or f"c-{scene.app}",
            subject="SECRET-KEY-1",
            **data,
        )


async def test_a_decision_on_one_phone_refreshes_the_other(client: AsyncClient, open_stream: Any) -> None:
    scene = await _scene()
    item = await _item(scene, "reminder", "drafted", {"client": "Camille"})
    stream = await open_stream(scene)
    assert stream.media.startswith("text/event-stream")
    await _say(scene, EventType.WORKITEM_HUMAN_DECIDED, work_item_id=item, by="someone@example.org")
    said = await stream.changed(wait=2.0)
    assert said == {"screens": EVERY_SCREEN}, "screen ids only: no key, no title, no name"


async def test_a_role_with_fewer_screens_hears_only_its_own(client: AsyncClient, open_stream: Any) -> None:
    scene = await _scene(role="office")
    stream = await open_stream(scene)
    await _say(scene, EventType.ACTION_PROPOSED, title="SECRET-TITLE")
    assert await stream.changed() == {"screens": ["today", "new-quote"]}


async def test_another_project_is_not_heard_even_under_the_same_slug(
    client: AsyncClient, open_stream: Any
) -> None:
    mine, theirs = await _scene("acme"), await _scene("bravo")
    stream = await open_stream(mine)
    await _say(theirs, EventType.WORKITEM_STATE_CHANGED, slug="c-acme")
    await stream.silent()
    await _say(mine, EventType.WORKITEM_STATE_CHANGED)
    await stream.changed()


async def test_what_moves_no_card_is_not_said(client: AsyncClient, open_stream: Any) -> None:
    scene = await _scene()
    stream = await open_stream(scene)
    await _say(scene, EventType.RUN_PROGRESS)
    await _say(scene, EventType.COST_RECORDED)
    await _say(scene, EventType.NETWORK_DENIED)
    await stream.silent()


async def test_at_most_one_signal_a_second(client: AsyncClient, open_stream: Any) -> None:
    scene = await _scene()
    stream = await open_stream(scene)
    loop = asyncio.get_running_loop()
    await _say(scene, EventType.WORKITEM_CREATED)
    await stream.changed()
    first = loop.time()
    for _ in range(4):
        await _say(scene, EventType.WORKITEM_STATE_CHANGED)
    await stream.changed()
    assert loop.time() - first >= 0.9, "the second signal waits for its second"
    await stream.silent()


async def _discussion(scene: Scene, user_id: str) -> str:
    from tranibor_api.db.models import AgentSessionRecord

    return await _add(
        AgentSessionRecord(
            org_id=scene.org_id,
            project_id=scene.project_id,
            agent_slug="helper",
            agent_version=1,
            user_id=user_id,
            app_installation_id=scene.installation_id,
            expires_at=utcnow() + timedelta(days=1),
        )
    )


async def test_a_discussion_is_said_to_its_person_only(client: AsyncClient, open_stream: Any) -> None:
    from tranibor_api.db.models import User

    scene = await _scene()
    other = await _add(User(email="someone@example.org", display_name="Someone"))
    theirs, mine = await _discussion(scene, other), await _discussion(scene, scene.user_id)
    stream = await open_stream(scene)
    await _say(scene, EventType.CONVERSATION_ANSWERED, conversation_id=theirs)
    await stream.silent()
    await _say(scene, EventType.CONVERSATION_ANSWERED, conversation_id=mine)
    assert await stream.changed() == {"screens": [], "conversation": mine}


async def _end_the_grant(scene: Scene) -> None:
    from tranibor_api.db.models import AppGrant
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        grant = (
            await session.execute(select(AppGrant).where(AppGrant.user_id == scene.user_id))
        ).scalar_one()
        grant.ended_at = utcnow()


async def _change_the_role(scene: Scene) -> None:
    from tranibor_api.db.models import AppGrant
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        grant = (
            await session.execute(select(AppGrant).where(AppGrant.user_id == scene.user_id))
        ).scalar_one()
        grant.role = "office"


async def _of_the_session(scene: Scene, **values: Any) -> None:
    from tranibor_api.db.models import UserSession
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(UserSession).where(UserSession.user_id == scene.user_id))
        ).scalar_one()
        for name, value in values.items():
            setattr(row, name, value)


async def _revoke(scene: Scene) -> None:
    await _of_the_session(scene, revoked_at=utcnow())


async def _let_it_idle_out(scene: Scene) -> None:
    await _of_the_session(scene, idle_expires_at=utcnow() - timedelta(seconds=1))


async def _suspend(scene: Scene) -> None:
    from tranibor_api.db.models import AppInstallation

    await _set(AppInstallation, scene.installation_id, suspended_at=utcnow())


async def _move_the_version(scene: Scene) -> None:
    from tranibor_api.db.models import AppInstallation

    await _set(AppInstallation, scene.installation_id, plugin_digest="sha256:other")


@pytest.mark.parametrize(
    "ends", [_end_the_grant, _change_the_role, _revoke, _let_it_idle_out, _suspend, _move_the_version]
)
async def test_the_stream_ends_with_the_grant(
    client: AsyncClient, open_stream: Any, monkeypatch: pytest.MonkeyPatch, ends: Any
) -> None:
    from tranibor_api.services.apps import signals

    assert signals.CHECK_EVERY_S == 60
    monkeypatch.setattr(signals, "CHECK_EVERY_S", 0.1)
    scene = await _scene()
    stream = await open_stream(scene)
    await asyncio.sleep(0.5)
    assert not stream.task.done(), "it goes on while everything holds"
    await ends(scene)
    async with asyncio.timeout(5):
        await asyncio.shield(stream.task)


async def test_the_stream_holds_no_transaction_and_says_it_is_there(
    client: AsyncClient, open_stream: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import signals

    assert signals.PING_EVERY_S == 20
    monkeypatch.setattr(signals, "PING_EVERY_S", 1)
    monkeypatch.setattr(signals, "CHECK_EVERY_S", 0.2)
    scene = await _scene()
    stream = await open_stream(scene)
    assert (await stream.block(wait=3)).startswith(":"), "a comment line keeps a proxy from closing it"
    if get_settings().is_sqlite:
        return
    await asyncio.sleep(0.5)
    async with session_scope(orgs="*") as session:
        held = await session.execute(
            text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND pid <> pg_backend_pid() AND state LIKE 'idle in transaction%'"
            )
        )
        assert held.scalar_one() == 0


async def test_no_stream_without_a_grant(client: AsyncClient) -> None:
    scene = await _scene(document=_manifest())
    await _end_the_grant(scene)
    answer = await client.get(scene.url("/events/stream"), headers=scene.headers)
    assert answer.status_code == 404
