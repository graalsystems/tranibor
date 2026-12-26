# SPDX-License-Identifier: Apache-2.0
"""The owner of an automation sees its runs, and is told when one fails (S102-08, ADR 0334 §9).

Each guard has its test. `GET /artifacts/{id}/runs` lists each run of the recipe (how it started, the revision
it ran, its state, its counts, its batch); `GET /artifacts/{id}/runs/{run_id}` adds its tool calls grouped by
operation and by the identity they went out as, never what they carried, and the last lines a failed script
printed, masked. Nobody but the owner reads them (404). The owner is told in person (ADR 0246) of a run that
failed, of a schedule that stopped, of a batch proposed and of one that expires tomorrow, once each, and a
batch decided since is not told of. The data and the connectors are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from httpx import AsyncClient
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .agent_scopes_kit import add_member, as_user
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _drop_file_grants, _made_once, _next_seven, _pass
from .kits.make_jobs import PAGE, _deliver, _job, _makes, _revisions, checker, store  # noqa: F401
from .kits.recipe_tools import INTERNAL, READ
from .kits.user_exchange import EMAIL, idp, source  # noqa: F401
from .kits.write_batches import (  # noqa: F401
    BATCHES,
    CAROL,
    WRITE,
    _call,
    _ended,
    _run,
    _waiting,
    ready,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

SECRET = "sk-live-0123456789abcdefghij"  # gitleaks:allow - an invented key a script printed


async def _runs(client: AsyncClient, artifact: str) -> list[dict[str, Any]]:
    listed = await client.get(f"{API}/artifacts/{artifact}/runs")
    assert listed.status_code == 200, listed.text
    return list(listed.json()["items"])


async def _notices(kind: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list(
            (await session.execute(select(PersonalNotice).where(PersonalNotice.kind == kind))).scalars()
        )
        for row in rows:
            session.expunge(row)
        return rows


async def _artifact_of(conversation: str) -> str:
    (artifact,) = {str(r.head_id) for r in (await _revisions(conversation)).values()}
    return artifact


async def test_a_run_says_how_it_started_what_it_read_and_proposed_and_as_whom_never_what_it_carried(
    client: AsyncClient, ready: str
) -> None:
    item_id, run_id, auth = await _run(client, ready)
    for order in ("N-7731", "N-7732"):
        read = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": order}, headers=auth)
        assert read.status_code == 200 and read.json()["status_code"] == 200, read.text
    await _call(client, run_id, auth, {"modele": "model-Q9", "key": "A1"})
    await _ended(item_id)
    artifact = await _artifact_of(ready)

    (run,) = await _runs(client, artifact)
    assert run["work_item_id"] == item_id and run["started"] == "discussion" and run["state"] == "succeeded"
    assert (run["version"], run["made_version"]) == (1, 1) and run["script_digest"].startswith("sha256:")
    assert (run["reads"], run["proposed"], run["left_out"]) == (2, 1, 0), run
    assert run["batch_state"] == "waiting" and run["failure"] is None
    assert run["duration_s"] is not None and run["duration_s"] >= 0

    detail = await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")
    assert detail.status_code == 200, detail.text
    calls = {(c["connector"], c["operation"]): c for c in detail.json()["calls"]}
    connector, _, operation = READ.partition("__")
    read_calls = calls[(connector, operation)]
    assert (read_calls["count"], read_calls["succeeded"], read_calls["access"]) == (2, 2, "read")
    assert read_calls["identity"] == "person", "a run its owner started reads as them"
    write = calls[tuple(WRITE.partition("__")[::2])]
    assert write["access"] == "write" and write["identity"] is None, "a proposed write went out as nobody"
    for carried in ("N-7731", "N-7732", "model-Q9"):
        assert carried not in detail.text, f"the page says what a call carried: {carried}"
    assert detail.json()["output"] == []

    # The batch it proposed tells its owner once, by a fixed line and a link: nothing of the batch travels.
    (told,) = await _notices("batch_proposed")
    assert told.reference == run["batch_id"] and told.payload["refs"]["batch_id"] == run["batch_id"]
    assert "model-Q9" not in str(told.payload) and set(told.payload) == {
        "kind",
        "title",
        "line",
        "url",
        "refs",
    }


async def test_another_member_reads_no_run_and_a_work_item_that_is_not_a_run_is_404(
    client: AsyncClient, ready: str
) -> None:
    batch, _ = await _waiting(client, ready, "A1")
    artifact = await _artifact_of(ready)
    (run,) = await _runs(client, artifact)
    assert run["batch_id"] == batch
    assert (await client.get(f"{API}/artifacts/{artifact}/runs/not-a-run")).status_code == 404

    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await client.get(f"{API}/artifacts/{artifact}/runs")).status_code == 404
    assert (await client.get(f"{API}/artifacts/{artifact}/runs/{run['work_item_id']}")).status_code == 404
    await as_user(client, EMAIL)
    assert (await client.get(f"{API}/artifacts/{artifact}/runs")).status_code == 200


async def test_a_failed_run_says_why_shows_its_last_lines_masked_tells_its_owner_and_runs_again_after(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    _, _, artifact = await _made_once(client)
    made = await client.post(f"{API}/artifacts/{artifact}/again")
    assert made.status_code == 201, made.text
    item_id = made.json()["work_item_id"]
    printed = [f"line {n}" for n in range(1, 251)] + [f"API_KEY={SECRET}", "Traceback: the script failed"]
    await _job(item_id, {}, error="\n".join(printed))
    await _deliver()
    await _deliver()

    failed, first = await _runs(client, artifact)
    assert first["started"] == "discussion" and first["state"] == "succeeded"
    assert (
        failed["work_item_id"] == item_id and failed["started"] == "by_hand" and failed["state"] == "failed"
    )
    assert failed["made_version"] is None and "exit code 1" in str(failed["failure"]), failed
    detail = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")).json()
    output = detail["output"]
    assert len(output) == 200 and output[-1] == "Traceback: the script failed" and output[0] == "line 53"
    assert SECRET not in "\n".join(output) and any("REDACTED" in line for line in output)

    (told,) = await _notices("automation_failed")
    assert told.reference == item_id and told.payload["url"].endswith(f"/artifacts/{artifact}/runs/{item_id}")
    assert SECRET not in str(told.payload) and "Traceback" not in str(told.payload)
    await _deliver()
    assert len(await _notices("automation_failed")) == 1, "told once"

    again = await client.post(f"{API}/artifacts/{artifact}/again", json={"after": item_id})
    assert again.status_code == 201, again.text
    newest = (await _runs(client, artifact))[0]
    assert newest["work_item_id"] == again.json()["work_item_id"] and newest["started"] == "again"
    refused = await client.post(f"{API}/artifacts/{artifact}/again", json={"after": "not-a-run"})
    assert refused.status_code == 422 and refused.json()["code"] == "not_a_run", refused.text


async def test_a_run_that_went_well_tells_nobody(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    _, _, artifact = await _made_once(client)
    made = await client.post(f"{API}/artifacts/{artifact}/again")
    await _job(made.json()["work_item_id"], {"totals.html": ("html", PAGE.replace(b"120", b"121"))})
    await _deliver()
    await _deliver()
    assert (await _runs(client, artifact))[0]["state"] == "succeeded"
    assert await _notices("automation_failed") == []


async def test_a_run_abandoned_after_its_job_says_so_and_tells_its_owner(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    _, _, artifact = await _made_once(client)
    made = await client.post(f"{API}/artifacts/{artifact}/again")
    item_id = made.json()["work_item_id"]
    await _job(item_id, {"totals.html": ("html", PAGE.replace(b"120", b"122"))})
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        item.state = "abandoned"  # its workflow's end whose outcome is not a success
    await _deliver()
    await _deliver()
    run = (await _runs(client, artifact))[0]
    assert run["state"] == "failed" and "without finishing (`cancelled`)" in str(run["failure"]), run
    (told,) = await _notices("automation_failed")
    assert told.reference == item_id


async def test_a_run_whose_workflow_died_is_failed_and_one_that_waits_still_runs(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    _, _, artifact = await _made_once(client)
    made = await client.post(f"{API}/artifacts/{artifact}/again")
    item_id = made.json()["work_item_id"]

    async def fails(**record: Any) -> dict[str, Any]:
        async with session_scope(orgs="*") as session:
            item = await session.get(WorkItem, item_id)
            assert item is not None and item.closed_at is None
            item.failure = {"message": "POST /apis/batch/v1/namespaces/inner/jobs: 422", **record}
        return (await _runs(client, artifact))[0]

    waits = await fails(waiting=True)
    assert (waits["state"], waits["failure"]) == ("running", None)
    dead = await fails()
    assert dead["state"] == "failed" and "could not run it to its end" in dead["failure"], dead
    assert "namespaces" not in dead["failure"], "the cluster's own words are not the owner's"


async def test_a_schedule_that_stops_tells_its_owner_once(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    _, _, artifact = await _made_once(client)
    assert (await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})).status_code == 200
    await _drop_file_grants()
    assert await _pass(_next_seven()) == {}
    (told,) = await _notices("automation_stopped")
    assert told.payload["url"].endswith(f"/artifacts/{artifact}")
    assert "Bakery" not in str(told.payload), "why it stopped is said on its page, not on a channel"
    assert await _pass(_next_seven() + timedelta(days=1)) == {}
    assert len(await _notices("automation_stopped")) == 1


async def test_a_batch_about_to_expire_tells_its_owner_once_and_a_decided_one_is_not_told_of(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.db.models import PersonalNotice, User, WriteBatch
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices
    from tranibor_api.services.write_batches import expire_due
    from tranibor_core import utcnow

    batch, _ = await _waiting(client, ready, "A1")
    async with session_scope(orgs="*") as session:
        await expire_due(session)
    assert await _notices("batch_expiring") == [], "six days ahead, nothing yet"
    async with session_scope(orgs="*") as session:
        row = await session.get(WriteBatch, batch)
        assert row is not None
        row.expires_at = utcnow() + timedelta(hours=20)
    for _ in range(2):
        async with session_scope(orgs="*") as session:
            await expire_due(session)
    (told,) = await _notices("batch_expiring")
    assert told.reference == batch

    async def waits() -> bool:
        async with session_scope(orgs="*") as session:
            notice = await session.get(PersonalNotice, told.id)
            user = await session.get(User, told.user_id)
            assert notice is not None and user is not None
            return await personal_notices._still_waits(session, notice, user)

    assert await waits() is True
    assert (await client.post(f"{BATCHES}/{batch}/refuse")).status_code == 200
    assert await waits() is False, "a batch its owner refused is no longer told of"
