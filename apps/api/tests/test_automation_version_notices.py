# SPDX-License-Identifier: Apache-2.0
"""The owner of an automation is told when a scheduled run wrote a new version (S108-05, ADR 0356 §6): one
`artifact_version_ready` notice per version, readers or not, once its render check has settled; none for a run
by hand, a replayed delivery, a content that did not change or a run that failed. A newer version closes the
older notice, and a reader sees when the version they read was made. The data is invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.render_check import FakeRenderChecker
from tranibor_contracts import RenderCheck

from .agent_scopes_kit import as_user
from .kits.discussion_offers import ADMIN, MEMBER, plugins  # noqa: F401
from .kits.make_again import API, DAILY, PAGE_2, _again, _made_once, _next_seven, _pass, _schedule
from .kits.make_jobs import _deliver, _job, _makes, _revisions, checker, store  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

PAGE_3 = PAGE_2 + b"<p>Week 3</p>"
PAGE_4 = PAGE_2 + b"<p>Week 4</p>"


class _Channel:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        self.sent.append({"to": who.user.email, **payload})
        return "sent"


async def _notices() -> list[tuple[str, str]]:
    """(reference, status) of every notice of a new version, oldest first."""
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(PersonalNotice)
            .where(PersonalNotice.kind == "artifact_version_ready")
            .order_by(PersonalNotice.created_at)
        )
        return [(n.reference, n.status) for n in rows.scalars()]


async def _send(order: list[str] | None = None) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """One pass of the notices' delivery on a channel that takes all; `order` is each member's own."""
    from tranibor_api.db.models import NoticeChannel, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        for organisation in (await session.execute(select(Organization))).scalars():
            organisation.settings = {**(organisation.settings or {}), personal_notices.SETTING: ["email"]}
            if order is not None:
                owner = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
                session.add(NoticeChannel(org_id=organisation.id, user_id=owner.id, channels=order))
    channel = _Channel()
    personal_notices.set_channels({"email": channel})
    try:
        async with session_scope(orgs="*") as session:
            counts = await personal_notices.deliver_due(session)
    finally:
        personal_notices.set_channels(None)
    return counts, [s for s in channel.sent if s["kind"] == "artifact_version_ready"]


async def _window(artifact: str, windows: int = 0) -> str:
    """The work item the schedule starts at its window `windows` days ahead."""
    assert artifact in await _pass(_next_seven() + timedelta(days=windows))
    return str((await _schedule(artifact)).last_work_item_id)


async def _scheduled(client: AsyncClient, artifact: str, windows: int, page: bytes, **job: Any) -> str:
    """The schedule's run of the window `windows` days ahead, its job done and delivered."""
    item_id = await _window(artifact, windows)
    await _job(item_id, {"totals.html": ("html", page)}, **job)
    await _deliver()
    await _deliver()
    return item_id


async def _automation(client: AsyncClient) -> str:
    _, _, artifact = await _made_once(client)
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert set_.status_code == 200, set_.text
    return artifact


async def _share(client: AsyncClient, artifact: str) -> None:
    shared = await client.post(
        f"{API}/artifacts/{artifact}/grants", json={"subject_type": "user", "subject": MEMBER}
    )
    assert shared.status_code == 201, shared.text


async def _delivered_again(item_id: str) -> None:
    """The delivery's last pass, run once more (ADR 0008)."""
    from tranibor_api.db.models import AssistantInstallation, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import latest
    from tranibor_api.services.make_jobs import deliver

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        made = await latest(session, item_id, "made")
        assert made is not None
        row = (
            await session.execute(
                select(AssistantInstallation).where(
                    AssistantInstallation.id == item.documents["task"]["installation_id"]
                )
            )
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        await deliver(session, row, user, item, made)


async def test_a_scheduled_run_tells_its_owner_once_of_each_new_version_readers_or_not(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    artifact = await _automation(client)
    assert await _notices() == [], "the make the discussion asked for is told there"

    item = await _scheduled(client, artifact, 0, PAGE_2)
    assert await _notices() == [(f"{artifact}@2", "queued")], "nobody reads it, and its owner is told"
    await _delivered_again(item)
    assert await _notices() == [(f"{artifact}@2", "queued")], "a replayed delivery tells nothing twice"
    counts, (sent,) = await _send()
    assert counts["sent"] == 1 and sent["to"] == ADMIN
    assert sent["title"] == "A new version is ready"
    assert sent["line"] == "Version 2 of totals.html is ready."
    assert sent["url"].endswith(f"/artifacts/{artifact}")
    await _delivered_again(item)
    assert await _notices() == [(f"{artifact}@2", "sent")]

    await _scheduled(client, artifact, 1, PAGE_2)
    assert await _notices() == [(f"{artifact}@2", "sent")], "the same content: no version, no notice"


async def test_a_test_of_the_schedule_tells_of_no_version(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    """S102-27: it runs as the schedule does, but its owner has just pressed the button."""
    artifact = await _automation(client)
    started = await client.post(f"{API}/artifacts/{artifact}/schedule/rehearse")
    assert started.status_code == 201, started.text

    await _job(started.json()["work_item_id"], {"totals.html": ("html", PAGE_2)})
    await _deliver()
    await _deliver()

    assert await _revisions_of(artifact) == [1, 2], "it is a real run: it wrote the next version"
    assert await _notices() == []


async def test_a_run_by_hand_or_a_failed_one_tells_of_no_version(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    artifact = await _automation(client)
    by_hand = await _again(client, artifact)
    await _job(by_hand.id, {"totals.html": ("html", PAGE_2)})
    await _deliver()
    await _deliver()
    assert await _notices() == [], "the person was there"

    # The schedule then makes the same content: it wrote no version, so it tells of none.
    await _scheduled(client, artifact, 0, PAGE_2)
    assert await _notices() == []

    # A run that failed and still left a file: the version is written, and the failure alone is told.
    await _scheduled(client, artifact, 1, PAGE_3, error="Traceback: it stopped half way")
    assert await _revisions_of(artifact) == [1, 2, 3]
    assert await _notices() == []
    assert len(await _makes()) == 4


async def _revisions_of(artifact: str) -> list[int]:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(ArtifactRecord.version).where(ArtifactRecord.head_id == artifact))
        return sorted(v for v in rows.scalars() if v is not None)


async def test_no_notice_before_the_version_s_check_has_settled_and_a_failed_check_is_said(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    artifact = await _automation(client)
    checker.queue(None)  # its sandbox has not answered yet
    await _job(await _window(artifact), {"totals.html": ("html", PAGE_2)})
    await _deliver()
    await _deliver()
    assert await _notices() == [], "its check is still running"

    from tranibor_api.db.session import session_scope
    from tranibor_api.services import render_checks

    async with session_scope(orgs="*") as session:
        (conversation,) = {str(i.documents["task"]["conversation_id"]) for i in await _makes()}
        revision = (await _revisions(conversation))["totals.html"]
        assert await render_checks.settle(
            session,
            revision.id,
            RenderCheck.model_validate(
                {"status": "failed", "findings": [{"kind": "script_error", "message": "it threw"}]}
            ),
        )
    await _deliver()
    assert await _notices() == [(f"{artifact}@2", "queued")]
    _, (sent,) = await _send()
    assert sent["line"] == (
        "Version 2 of totals.html is ready. Its check found problems: open it before you use it."
    )


async def test_a_newer_version_closes_the_older_notice_and_the_line_says_the_readers_as_they_are(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    artifact = await _automation(client)
    await _share(client, artifact)
    await _scheduled(client, artifact, 0, PAGE_2)
    await _scheduled(client, artifact, 1, PAGE_3)
    counts, (sent,) = await _send()
    assert counts["moot"] == 1, "version 2 was overtaken"
    assert sent["title"] == "A new version is ready to publish"
    assert sent["line"] == "Version 3 of totals.html is ready; its readers still read version 1."

    # Unshared before the delivery: nobody reads it, and its owner is still told of the version.
    await _scheduled(client, artifact, 2, PAGE_4)
    grants = (await client.get(f"{API}/artifacts/{artifact}/grants")).json()["grants"]
    assert (await client.delete(f"{API}/artifacts/{artifact}/grants/{grants[0]['id']}")).status_code == 204
    _, (sent,) = await _send()
    assert sent["line"] == "Version 4 of totals.html is ready."


async def test_a_version_published_before_the_delivery_is_not_told_of(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    artifact = await _automation(client)
    await _share(client, artifact)
    await _scheduled(client, artifact, 0, PAGE_2)
    published = await client.post(f"{API}/artifacts/{artifact}/publish", json={"version": 2})
    assert published.status_code == 200, published.text
    counts, sent = await _send()
    assert (counts["moot"], sent) == (1, [])


async def test_a_person_who_asked_to_be_told_nowhere_is_sent_nothing(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    artifact = await _automation(client)
    await _scheduled(client, artifact, 0, PAGE_2)
    counts, sent = await _send(order=[])
    assert (counts["sent"], counts["undelivered"], sent) == (0, 1, [])


async def test_a_reader_is_told_when_the_version_they_read_was_made(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    _, _, artifact = await _made_once(client)
    async with session_scope(orgs="*") as session:
        first = (
            await session.execute(select(ArtifactRecord).where(ArtifactRecord.head_id == artifact))
        ).scalar_one()
        first.created_at = first.created_at - timedelta(days=9)
        made = first.created_at
    await _share(client, artifact)
    await as_user(client, MEMBER)
    (listed,) = (await client.get(f"{API}/me/artifacts/shared")).json()["items"]
    detail = (await client.get(f"{API}/artifacts/{artifact}")).json()
    for shown in (listed, detail):
        said = datetime.fromisoformat(shown["made_at"]).replace(tzinfo=None)
        assert said == made.replace(tzinfo=None) and shown["made_at"] < shown["published_at"]
