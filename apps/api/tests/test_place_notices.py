"""A project's notices go through an outbox (S94-03, ADR 0294 §8): queued beside the act, sent by the loop.

The sender is the suite's recorder; the connector, its configuration and its target are the project's.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_core import Message, utcnow
from tranibor_core.notice_events import DECISION_NEEDED
from tranibor_core.restricted import WITHHELD

pytestmark = pytest.mark.asyncio

TITLE = "Credits are not deducted"


class Recorder:
    """What the tool receives; the first answers may be failures."""

    def __init__(self, *failures: Exception) -> None:
        self.failures = list(failures)
        self.tries = 0
        self.sent: list[tuple[str, Message]] = []

    async def __call__(
        self, kind: str, type_name: str, configuration: dict[str, Any], address: str, message: Message
    ) -> None:
        self.tries += 1
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append((address, message))


@pytest.fixture
def tool() -> Any:
    from tranibor_api.services import place_notices

    recorder = Recorder()
    place_notices.set_sender(recorder)
    yield recorder
    place_notices.set_sender(None)


async def _scene(*, connector: bool = True, notify: dict[str, Any] | None = None) -> tuple[str, str]:
    """A project with a `notify` connector and a work item: their ids."""
    from tranibor_api.db.models import Connector, Organization, Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        project = Project(
            org_id=organisation.id,
            slug="told",
            name="Told",
            config={
                "slug": "told",
                "org": organisation.slug,
                "notify": {"slack_channel": "#told"} if notify is None else notify,
            },
        )
        session.add(project)
        await session.flush()
        if connector:
            session.add(Connector(project_id=project.id, kind="notify", type="fake", config={}))
        item = WorkItem(project_id=project.id, tracker_key="TOLD-1", title=TITLE, state="inbox")
        session.add(item)
        await session.flush()
        return project.id, item.id


async def _tell(project_id: str, item_id: str | None = None, reference: str = "r1", **more: Any) -> bool:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import place_notices

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        return await place_notices.tell_project(
            session,
            project,
            DECISION_NEEDED,
            reference,
            title="Tranibor — approval on TOLD-1",
            line=TITLE,
            url="https://console.example/p/told/items/1",
            severity="warning",
            item=await session.get(WorkItem, item_id) if item_id else None,
            **more,
        )


async def _deliver(**kwargs: Any) -> dict[str, int]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import place_notices

    async with session_scope(orgs="*") as session:
        return await place_notices.deliver_due(session, **kwargs)


async def _rows() -> list[Any]:
    from tranibor_api.db.models import PlaceNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(PlaceNotice).order_by(PlaceNotice.reference))).scalars())


async def test_a_destination_that_fails_twice_is_told_once(app: Any, org: str, tool: Recorder) -> None:
    project_id, item_id = await _scene()
    assert await _tell(project_id, item_id)
    assert tool.tries == 0, "nothing is sent from the act"
    tool.failures = [RuntimeError("down"), RuntimeError("still down")]

    now = utcnow()
    assert (await _deliver(now=now))["waiting"] == 1
    assert (await _deliver(now=now + timedelta(seconds=30)))["sent"] == 0, "not due before its delay"
    assert (await _deliver(now=now + timedelta(seconds=61)))["waiting"] == 1
    assert (await _deliver(now=now + timedelta(seconds=300)))["sent"] == 1
    await _deliver(now=now + timedelta(hours=2))

    ((address, message),) = tool.sent
    assert address == "#told"
    assert (message.body, message.severity, message.actions) == (TITLE, "warning", [])
    (row,) = await _rows()
    assert row.status == "sent" and row.closed_at is not None
    assert [entry["outcome"] for entry in row.outcomes] == ["failed", "failed", "sent"]
    assert row.outcomes[0]["error"] == "RuntimeError", "a class name, never a body"


async def test_a_silent_destination_closes_undelivered(app: Any, org: str, tool: Recorder) -> None:
    project_id, _ = await _scene()
    await _tell(project_id)
    tool.failures = [RuntimeError("down")] * 9
    for day in range(1, 9):
        await _deliver(now=utcnow() + timedelta(days=day))
    (row,) = await _rows()
    assert (row.status, row.attempts, tool.tries) == ("undelivered", 5, 5)


async def test_one_bad_notice_does_not_stop_the_next(app: Any, org: str, tool: Recorder) -> None:
    project_id, _ = await _scene()
    await _tell(project_id, reference="r1")
    await _tell(project_id, reference="r2")
    tool.failures = [RuntimeError("down")]
    counts = await _deliver(now=utcnow() + timedelta(seconds=1))
    assert (counts["waiting"], counts["sent"]) == (1, 1)


async def test_a_replayed_activity_queues_nothing_twice(app: Any, org: str, tool: Recorder) -> None:
    project_id, _ = await _scene()
    assert await _tell(project_id) is True
    assert await _tell(project_id) is True, "the replay has the answer the first one had"
    assert len(await _rows()) == 1


async def test_a_project_without_a_connector_says_nobody_was_told(app: Any, org: str, tool: Recorder) -> None:
    project_id, _ = await _scene(connector=False)
    assert await _tell(project_id) is False
    assert await _tell(project_id) is False
    (row,) = await _rows()
    assert (row.status, row.destination, row.outcomes) == ("unrouted", "", [])


async def test_a_notice_that_cannot_be_queued_fails_nothing(
    app: Any, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import place_notices

    project_id, _ = await _scene()

    async def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("no outbox")

    monkeypatch.setattr(place_notices, "_queue", broken)
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        project.name = "The act"
        assert await place_notices.tell_project(session, project, "finding.recorded", "r", title="t") is False
    async with session_scope(orgs="*") as session:
        kept = await session.get(Project, project_id)
        assert kept is not None and kept.name == "The act", "the act commits"


@pytest.mark.parametrize("when", ["before", "after"])
async def test_a_restricted_item_s_title_is_withheld(app: Any, org: str, tool: Recorder, when: str) -> None:
    """Marked before the notice is queued, or between its queueing and its delivery."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    project_id, item_id = await _scene()

    async def mark() -> None:
        async with session_scope(orgs="*") as session:
            item = await session.get(WorkItem, item_id)
            assert item is not None
            item.restricted_knowledge = ["hr"]

    if when == "before":
        await mark()
    await _tell(project_id, item_id)
    if when == "after":
        await mark()
    await _deliver(now=utcnow() + timedelta(seconds=1))
    ((_, message),) = tool.sent
    assert message.body == WITHHELD and TITLE not in str(message)
    (row,) = await _rows()
    assert TITLE not in str(row.payload)


async def test_a_decision_taken_meanwhile_is_not_announced(app: Any, org: str, tool: Recorder) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    project_id, item_id = await _scene()
    async with session_scope(orgs="*") as session:
        request = HumanRequest(
            project_id=project_id,
            work_item_id=item_id,
            kind="approval",
            payload={},
            requested_at=utcnow(),
            decided_at=utcnow(),
        )
        session.add(request)
        await session.flush()
        request_id = request.id
    await _tell(project_id, item_id, request_id=request_id)
    assert (await _deliver(now=utcnow() + timedelta(seconds=1)))["moot"] == 1
    assert tool.sent == []


async def test_the_target_is_the_project_s_when_it_leaves(app: Any, org: str, tool: Recorder) -> None:
    """An e-mail connector is sent the addresses, and a channel corrected while the notice waits is used."""
    from tranibor_api.db.models import Connector, Project
    from tranibor_api.db.session import session_scope

    project_id, _ = await _scene()
    await _tell(project_id)
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        connector = (
            await session.execute(select(Connector).where(Connector.project_id == project_id))
        ).scalar_one()
        assert project is not None
        connector.type = "email"
        project.config = {**project.config, "notify": {"emails": ["a@x.dev", "b@y.dev"]}}
    await _deliver(now=utcnow() + timedelta(seconds=1))
    assert [address for address, _ in tool.sent] == ["a@x.dev,b@y.dev"]


async def test_a_project_that_names_no_channel_uses_the_connector_s_own(
    app: Any, org: str, tool: Recorder
) -> None:
    project_id, _ = await _scene(notify={})
    await _tell(project_id)
    await _deliver(now=utcnow() + timedelta(seconds=1))
    assert [address for address, _ in tool.sent] == [""], "the adapter falls back on its own target"


async def test_closed_notices_are_forgotten_after_thirty_days(app: Any, org: str, tool: Recorder) -> None:
    from tranibor_api.services import place_notices

    project_id, _ = await _scene()
    await _tell(project_id)
    await place_notices.run_pass(now=utcnow() + timedelta(seconds=1))
    assert [row.status for row in await _rows()] == ["sent"]
    await place_notices.run_pass(now=utcnow() + timedelta(days=31))
    assert await _rows() == []
