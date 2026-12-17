# SPDX-License-Identifier: Apache-2.0
"""An artifact a make wrote is made again from its recipe, by its owner's hand or on a schedule (S97-11, ADR
0309 §5): the next version, checked as any other.

Each guard has its test. The owner's gesture runs the same script on the discussion's files as they are now,
under the task's cost cap, and its delivery writes the next version of THAT artifact alone, render-checked,
with a recipe of its own; a file gone or no longer readable refuses it with a sentence, never runs it on fewer
files; nobody but the owner, and no API token, runs or schedules it; a schedule runs each window once,
whatever the passes, and stops, saying why, once its owner lost a right; a version made again is its owner's
alone until they publish it (ADR 0295 §9). The data is invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from httpx import ASGITransport, AsyncClient
from openpyxl import Workbook
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .agent_scopes_kit import as_user
from .kits.conversations import ME
from .kits.discussion_offers import ADMIN, MEMBER, _house, plugins  # noqa: F401
from .kits.make_jobs import (
    PAGE,
    SCRIPT,
    _conversation,
    _deliver,
    _handed,
    _job,
    _makes,
    _messages,
    _revisions,
    _started,
    _with_a_file,
    checker,  # noqa: F401
    store,  # noqa: F401
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

API = "/api/v1"
DAILY = "0 7 * * *"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _next_workbook() -> bytes:
    """The same invented bakery, a month later: one more region."""
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    for row in (("region", "product", "amount"), ("North", "Bread", 140), ("East", "Bread", 30)):
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


NEXT_WORKBOOK = _next_workbook()
PAGE_2 = PAGE.replace(b"120", b"140")


async def _made_once(client: AsyncClient) -> tuple[str, str, str]:
    """A make of the discussion's workbook, delivered and checked: (discussion, file, the artifact's id)."""
    await _house(client)
    conversation = await _conversation(client)
    file_id = await _with_a_file(client, conversation)
    item = await _started(client, conversation)
    await _job(item.id, {"totals.html": ("html", PAGE), "totals.csv": ("csv", b"region,amount\nNorth,120\n")})
    await _deliver()
    await _deliver()
    page = (await _revisions(conversation))["totals.html"]
    assert page.version == 1 and page.recipe is not None
    return conversation, file_id, str(page.head_id)


async def _again(client: AsyncClient, artifact: str) -> Any:
    made = await client.post(f"{API}/artifacts/{artifact}/again")
    assert made.status_code == 201, made.text
    (item,) = [i for i in await _makes() if i.id == made.json()["work_item_id"]]
    return item


async def _schedule(artifact: str) -> Any:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_again import schedule_of

    async with session_scope(orgs="*") as session:
        found = await schedule_of(session, artifact)
        assert found is not None
        session.expunge(found)
        return found


async def _pass(now: datetime) -> dict[str, str]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_again import run_due

    async with session_scope(orgs="*") as session:
        return await run_due(session, now)


async def _drop_file_grants() -> list[dict[str, Any]]:
    """The person no longer reads their base of discussion files: its grants go, kept to be given back."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeGrant
    from tranibor_api.db.session import session_scope

    columns = ("org_id", "knowledge_base_id", "subject_type", "subject", "role", "created_by")
    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(KnowledgeGrant))).scalars())
        kept = [{c: getattr(row, c) for c in columns} for row in rows]
        for row in rows:
            await session.delete(row)
        return kept


async def _give_back(grants: list[dict[str, Any]]) -> None:
    from tranibor_api.db.models import KnowledgeGrant
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add_all(KnowledgeGrant(**grant) for grant in grants)


def _next_seven() -> datetime:
    """A minute after the next 07:00 UTC: the window a daily schedule set now runs first."""
    from tranibor_core.cron import next_fire

    return next_fire(DAILY, datetime.now(UTC), "UTC") + timedelta(minutes=1)


# ───────────────────────── by the owner's hand ─────────────────────────


async def test_the_owner_makes_it_again_as_its_next_version_checked_from_the_files_as_they_are_now(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.services.make_jobs import recipe_of

    conversation, first_file, artifact = await _made_once(client)
    sent = await client.post(
        f"{ME}/{conversation}/files", files={"file": ("Bakery sales.xlsx", NEXT_WORKBOOK, XLSX)}
    )
    assert sent.status_code == 201, sent.text
    newest = next(
        f["id"]
        for f in sent.json()["items"]
        if f["filename"] == "Bakery sales.xlsx" and f["id"] != first_file
    )

    item = await _again(client, artifact)
    assert item.fields["script"] == SCRIPT, "the same script, byte for byte"
    assert item.fields["files"] == [newest], "the file given again under its name is its next version"
    assert await _handed(item.id) == {"Bakery-sales.xlsx": NEXT_WORKBOOK}, "read as it is now"
    assert item.budget_usd == 1, "the task's cost cap is this run's budget"
    assert item.documents["make"]["again"]["output"] == "totals.html"
    assert item.documents["task"]["conversation_id"] == conversation

    run_id = await _job(item.id, {"totals.html": ("html", PAGE_2), "totals.csv": ("csv", b"region\nEast\n")})
    assert await _deliver() == 0, "written and committed first"
    assert await _deliver() == 1
    written = await _revisions(conversation)
    page = written["totals.html"]
    assert page.version == 2 and str(page.head_id) == artifact, "the next version, on the same artifact"
    assert page.checks["status"] == "passed" and page.checks["attempt"] == 0, "render-checked, a request anew"
    assert page.id in {job.check_id for job in checker.asked}
    assert page.provenance["tainted"] is True, "made from a person's file: a page of it never runs"
    assert written["totals.csv"].version == 1, "another output of the same script is not made again with it"
    recipe = recipe_of(page)
    assert recipe is not None and (recipe.work_item_id, recipe.run_id) == (item.id, run_id)
    (told,) = [
        m for m in await _messages(conversation) if m["role"] == "assistant" and "made again" in m["content"]
    ]
    assert told["role"] == "assistant" and "version 2" in told["content"]
    frame = [
        m for m in await _messages(conversation) if "ran again the recipe of `totals.html`" in m["content"]
    ]
    assert frame and "by its owner's hand" in frame[0]["content"]
    assert "totals.csv: made too" in frame[0]["content"]


async def test_the_same_content_made_again_makes_no_new_version_and_says_so(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    conversation, _, artifact = await _made_once(client)
    item = await _again(client, artifact)
    await _job(item.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    assert (await _revisions(conversation))["totals.html"].version == 1
    (told,) = [
        m for m in await _messages(conversation) if m["role"] == "assistant" and "made again" in m["content"]
    ]
    assert "did not change (version 1)" in told["content"]


async def test_it_is_refused_with_a_sentence_when_an_input_is_gone_or_unreadable_never_run_on_fewer(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    conversation, file_id, artifact = await _made_once(client)
    grants = await _drop_file_grants()
    unreadable = await client.post(f"{API}/artifacts/{artifact}/again")
    assert unreadable.status_code == 403, unreadable.text
    assert unreadable.json()["code"] == "input_unreadable"
    assert "you no longer read the file `Bakery sales.xlsx`" in unreadable.json()["detail"]
    await _give_back(grants)

    erased = await client.delete(f"{ME}/{conversation}/files/{file_id}")
    assert erased.status_code == 204, erased.text
    gone = await client.post(f"{API}/artifacts/{artifact}/again")
    assert gone.status_code == 409 and gone.json()["code"] == "input_gone", gone.text
    assert "`Bakery sales.xlsx`" in gone.json()["detail"] and "fewer files" in gone.json()["detail"]
    scheduled = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert scheduled.status_code == 409 and scheduled.json()["code"] == "input_gone"

    kept = await client.put(f"{API}/artifacts/{artifact}/keep")
    assert kept.status_code == 200, kept.text
    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204
    erased_discussion = await client.post(f"{API}/artifacts/{artifact}/again")
    assert erased_discussion.status_code == 409 and erased_discussion.json()["code"] == "discussion_gone"
    assert len(await _makes()) == 1, "nothing was started"


async def test_only_its_owner_in_a_session_makes_it_again_or_schedules_it(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from .kits.person_artifacts import _write

    _, _, artifact = await _made_once(client)
    token = (await client.post(f"{API}/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    ) as bearer:
        for refused in (
            await bearer.post(f"{API}/artifacts/{artifact}/again"),
            await bearer.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY}),
        ):
            assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"

    await as_user(client, MEMBER)
    for refused in (
        await client.post(f"{API}/artifacts/{artifact}/again"),
        await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY}),
        await client.get(f"{API}/artifacts/{artifact}/schedule"),
        await client.delete(f"{API}/artifacts/{artifact}/schedule"),
    ):
        assert refused.status_code == 404, refused.text
    await as_user(client, ADMIN)
    assert len(await _makes()) == 1, "nothing was started"

    written, _ = await _write(None, ADMIN, "a-discussion", content="# A note written by hand")
    no_recipe = await client.post(f"{API}/artifacts/{written}/again")
    assert no_recipe.status_code == 409 and no_recipe.json()["code"] == "no_recipe", no_recipe.text


# ───────────────────────── on a schedule ─────────────────────────


async def test_a_schedule_makes_it_again_once_per_window_whatever_the_passes(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import ArtifactSchedule
    from tranibor_api.db.session import session_scope

    conversation, _, artifact = await _made_once(client)
    too_often = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": "*/10 * * * *"})
    assert too_often.status_code == 422 and "once an hour" in too_often.text
    assert (
        await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": "nope"})
    ).status_code == 422
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "timezone": "UTC"})
    assert set_.status_code == 200, set_.text
    assert set_.json()["enabled"] is True and set_.json()["next_run_at"] is not None
    assert await _pass(datetime.now(UTC)) == {}, "a window that passed before the gesture never runs"

    seven = _next_seven()
    started = await _pass(seven)
    assert list(started) == [artifact]
    assert await _pass(seven) == {}, "the window is taken"
    async with session_scope(orgs="*") as session:  # a replica that missed the claim: the key still holds
        found = await session.get(ArtifactSchedule, (await _schedule(artifact)).id)
        assert found is not None
        found.last_window = None
    assert await _pass(seven) == {}
    (item,) = [i for i in await _makes() if (i.documents["make"].get("again") or {}).get("window")]
    assert len(await _makes()) == 2, "one make for one window"
    assert item.documents["task"]["trigger"] == "schedule" and item.initiated_by.startswith("subscriber:")
    assert item.budget_usd == 1, "the cost cap is set on each run"
    assert (await _schedule(artifact)).last_work_item_id == item.id

    await _job(item.id, {"totals.html": ("html", PAGE_2)})
    await _deliver()
    await _deliver()
    assert (await _revisions(conversation))["totals.html"].version == 2
    frame = [m for m in await _messages(conversation) if "on its owner's schedule" in str(m["content"])]
    assert len(frame) == 1, "one version, told once"
    shown = await client.get(f"{API}/artifacts/{artifact}/schedule")
    assert shown.status_code == 200 and shown.json()["last_work_item_id"] == item.id
    assert (await client.delete(f"{API}/artifacts/{artifact}/schedule")).status_code == 204
    assert (await client.get(f"{API}/artifacts/{artifact}/schedule")).status_code == 404


async def test_a_schedule_stops_and_says_why_once_its_owner_lost_a_right(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from sqlalchemy import delete, select
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    conversation, _, artifact = await _made_once(client)
    assert (await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})).status_code == 200
    grants = await _drop_file_grants()
    assert await _pass(_next_seven()) == {}
    stopped = await _schedule(artifact)
    assert stopped.enabled is False and "no longer read the file `Bakery sales.xlsx`" in str(stopped.stopped)
    told = [m for m in await _messages(conversation) if "The schedule that made" in str(m["content"])]
    assert len(told) == 1 and told[0]["role"] == "assistant" and "totals.html" in told[0]["content"]
    assert len(await _makes()) == 1, "nothing was started"
    assert await _pass(_next_seven() + timedelta(days=1)) == {}, "a stopped schedule fires no more"

    # Set again by its owner, it goes on; then the owner leaves the organisation.
    await _give_back(grants)
    again = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert again.status_code == 200 and again.json()["stopped"] is None, again.text
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        await session.execute(delete(Membership).where(Membership.user_id == user.id))
    assert await _pass(_next_seven() + timedelta(days=2)) == {}, "the next window, as the owner now is"
    left = await _schedule(artifact)
    assert left.enabled is False and "no longer holds this artifact" in str(left.stopped)
    assert len(await _makes()) == 1


# ───────────────────────── its readers (ADR 0295 §9) ─────────────────────────


async def test_a_version_made_again_is_its_owners_alone_until_they_publish_it(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from .kits.person_artifacts import _ids

    conversation, _, artifact = await _made_once(client)
    _, reader = await _ids(MEMBER)
    shared = await client.post(
        f"{API}/artifacts/{artifact}/grants", json={"subject_type": "user", "subject": reader}
    )
    assert shared.status_code == 201 and shared.json()["published_version"] == 1, shared.text

    item = await _again(client, artifact)
    await _job(item.id, {"totals.html": ("html", PAGE_2)})
    await _deliver()
    await _deliver()
    (told,) = [
        m for m in await _messages(conversation) if m["role"] == "assistant" and "made again" in m["content"]
    ]
    assert "Its readers still read version 1 until you publish this one." in told["content"]

    await as_user(client, MEMBER)
    read = await client.get(f"{API}/artifacts/{artifact}")
    assert read.status_code == 200 and read.json()["published_version"] == 1, read.text
    assert (await client.get(f"{API}/artifacts/{artifact}/versions/2")).status_code == 404
    await as_user(client, ADMIN)
    owner = await client.get(f"{API}/artifacts/{artifact}")
    assert owner.json()["version"] == 2

    published = await client.post(f"{API}/artifacts/{artifact}/publish", json={"version": 2})
    assert published.status_code == 200, published.text
    await as_user(client, MEMBER)
    assert (await client.get(f"{API}/artifacts/{artifact}")).json()["published_version"] == 2
    await as_user(client, ADMIN)
