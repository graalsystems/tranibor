# SPDX-License-Identifier: Apache-2.0
"""An owner finds their automations (S108-04, ADR 0356 §5): each artifact of `GET /me/artifacts` carries its
schedule and the first thing it asks of its owner, and `scheduled` keeps those with one or without.

Each state, each `attention` and their order, the filter, another member's artifacts, and a number of queries
that does not grow with the rows. The connector and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import event, update
from tranibor_core import utcnow

from .egress_support import as_person
from .kits.automation_delegations import (
    SCRIPT_A,
    _agree,
    _clones,
    _made,
    _scheduled,
    _scheduled_item,
)
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _made_once
from .kits.make_jobs import _deliver, _job, checker, store  # noqa: F401
from .kits.recipe_tools import READ
from .kits.user_exchange import idp, source  # noqa: F401
from .kits.write_batches import ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

PAGE = b"<!doctype html><h1>Totals</h1>"


async def _listed(client: AsyncClient, **params: Any) -> list[dict[str, Any]]:
    read = await client.get(f"{API}/me/artifacts", params=params)
    assert read.status_code == 200, read.text
    return list(read.json()["items"])


async def _head(client: AsyncClient, artifact: str) -> dict[str, Any]:
    (found,) = [a for a in await _listed(client) if a["id"] == artifact]
    return found


async def _asks(client: AsyncClient, artifact: str) -> str | None:
    return (await _head(client, artifact))["schedule"]["attention"]


async def _set(model: Any, where: Any, **values: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(model).where(where).values(**values))


async def _set_schedule(artifact: str, **values: Any) -> None:
    from tranibor_api.db.models import ArtifactSchedule

    await _set(ArtifactSchedule, ArtifactSchedule.artifact_id == artifact, **values)


async def _delegation_ends(artifact: str, days: float) -> None:
    from tranibor_api.db.models import Delegation

    await _set(Delegation, Delegation.artifact_id == artifact, expires_at=utcnow() + timedelta(days=days))


async def test_the_list_says_each_schedule_and_keeps_those_with_one_or_without_on_demand(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any
) -> None:
    _, _, artifact = await _made_once(client)
    others = {a["id"] for a in await _listed(client)} - {artifact}
    assert others, "the make's other file has no schedule"
    assert [a["schedule"] for a in await _listed(client)] == [None] * (len(others) + 1)
    from tranibor_api.db.models import ArtifactHead

    assert (await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})).status_code == 200
    head = await _head(client, artifact)
    shown = head["schedule"]
    assert shown["cron"] == DAILY and shown["timezone"] == "UTC" and shown["state"] == "on", shown
    assert shown["next_run_at"] is not None and shown["last_run_state"] is None
    assert shown["attention"] is None and shown["agreement_ends_at"] is None

    assert [a["id"] for a in await _listed(client, scheduled="true")] == [artifact]
    assert {a["id"] for a in await _listed(client, scheduled="false")} == others
    assert {a["id"] for a in await _listed(client)} == others | {artifact}
    # Listed whether or not it is kept (a make's artifact is).
    assert [a["id"] for a in await _listed(client, scheduled="true", kept="true")] == [artifact]
    await _set(ArtifactHead, ArtifactHead.id == artifact, kept_at=None)
    assert [a["id"] for a in await _listed(client, scheduled="true", kept="false")] == [artifact]
    assert [a["id"] for a in await _listed(client, scheduled="true")] == [artifact]
    detail = (await client.get(f"{API}/artifacts/{artifact}")).json()
    assert detail["schedule"] == shown, "the head says the same when read alone"

    # Another member holds none of them, scheduled or not.
    async with as_person(client, "other@northwind.dev", "org_admin") as other:
        assert await _listed(other, scheduled="true") == []
        assert await _listed(other) == []

    # `off` by its owner, `stopped` by itself, `suspended` by an administrator: all three still listed.
    off = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "enabled": False})
    assert off.status_code == 200
    shown = (await _head(client, artifact))["schedule"]
    assert shown["state"] == "off" and shown["next_run_at"] is None and shown["attention"] is None

    await _set_schedule(artifact, stopped="its input is gone")
    shown = (await _head(client, artifact))["schedule"]
    assert (shown["state"], shown["attention"], shown["next_run_at"]) == ("stopped", "stopped", None)

    await _set_schedule(artifact, suspended_at=utcnow(), suspended_reason="too often", enabled=True)
    shown = (await _head(client, artifact))["schedule"]
    assert (shown["state"], shown["attention"], shown["next_run_at"]) == ("suspended", "suspended", None)
    assert [a["id"] for a in await _listed(client, scheduled="true")] == [artifact]


async def test_the_last_run_is_the_schedule_s_own_and_says_how_it_ended(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    assert list(await _scheduled(client, artifact)) == [artifact]
    item = await _scheduled_item(artifact)

    shown = (await _head(client, artifact))["schedule"]
    assert shown["last_run_state"] == "running" and shown["last_run_at"] is not None
    from tranibor_api.db.models import WorkItem

    await _set(WorkItem, WorkItem.id == item.id, failure={"message": "the start was refused"})
    assert (await _head(client, artifact))["schedule"]["last_run_state"] == "failed", "nothing moves it"
    await _set(WorkItem, WorkItem.id == item.id, failure=None)
    await _job(item.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    assert (await _head(client, artifact))["schedule"]["last_run_state"] == "succeeded"

    from tranibor_api.db.models import ArtifactRecord

    made = (ArtifactRecord.work_item_id == item.id) & (ArtifactRecord.name == "made")
    await _set(ArtifactRecord, made, content={"status": "failed", "error": "boom", "exit_code": 1})
    shown = (await _head(client, artifact))["schedule"]
    assert shown["last_run_state"] == "failed" and shown["attention"] == "last_run_failed"


async def test_what_it_asks_of_its_owner_is_the_first_that_holds(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert set_.status_code == 200, set_.text

    # It reads in its owner's name and nothing was agreed to.
    shown = (await _head(client, artifact))["schedule"]
    assert shown["attention"] == "agreement_required" and shown["agreement_ends_at"] is None, shown

    agreed = await _agree(client, artifact, [READ])
    assert agreed.status_code == 201, agreed.text
    shown = (await _head(client, artifact))["schedule"]
    assert shown["attention"] is None and shown["agreement_ends_at"] is not None, shown

    # Within the reminder's delay (seven days), not before it.
    await _delegation_ends(artifact, 8)
    assert await _asks(client, artifact) is None
    await _delegation_ends(artifact, 6)
    assert await _asks(client, artifact) == "agreement_ends"

    # Shared, and the newest version is not the published one: after the agreement's end.
    shared = await client.post(f"{API}/artifacts/{artifact}/grants", json={"subject_type": "org"})
    assert shared.status_code in (200, 201), shared.text
    assert (await client.post(f"{API}/artifacts/{artifact}/again")).status_code == 201
    from .kits.make_jobs import _makes

    newest = max(await _makes(), key=lambda i: i.created_at)
    await _job(newest.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    assert (await _head(client, artifact))["version"] == 2
    assert await _asks(client, artifact) == "agreement_ends"
    await _delegation_ends(artifact, 30)
    assert await _asks(client, artifact) == "to_publish"

    # A failed last run comes before the end and the publication.
    await _set_schedule(artifact, last_work_item_id=newest.id)
    from tranibor_api.db.models import ArtifactRecord

    made = (ArtifactRecord.work_item_id == newest.id) & (ArtifactRecord.name == "made")
    await _set(ArtifactRecord, made, content={"status": "failed", "error": "boom", "exit_code": 1})
    await _delegation_ends(artifact, 6)
    assert await _asks(client, artifact) == "last_run_failed"

    # No agreement that holds comes before it, whether it expired or a judgement suspended it.
    await _delegation_ends(artifact, -1)
    assert await _asks(client, artifact) == "agreement_required"
    await _delegation_ends(artifact, 30)
    from tranibor_api.db.models import ArtifactHead, Delegation

    await _set(Delegation, Delegation.artifact_id == artifact, status="suspended")
    assert await _asks(client, artifact) == "agreement_required"

    # Turned off by its owner, it asks nothing of what running it needs: no agreement, no failed run, no
    # agreement's end. Only what is left to publish.
    await _set_schedule(artifact, enabled=False)
    assert await _asks(client, artifact) == "to_publish"  # lacking an agreement, its last run failed
    await _set(Delegation, Delegation.artifact_id == artifact, status="active")
    await _delegation_ends(artifact, 6)
    assert await _asks(client, artifact) == "to_publish"
    await _set(ArtifactHead, ArtifactHead.id == artifact, published_version=2)
    assert await _asks(client, artifact) is None

    # A stop comes before it, and a suspension before everything.
    await _set_schedule(artifact, stopped="its input is gone", enabled=False)
    assert await _asks(client, artifact) == "stopped"
    await _set_schedule(artifact, suspended_at=utcnow())
    assert await _asks(client, artifact) == "suspended"


async def test_a_page_of_five_automations_costs_the_queries_of_one(
    client: AsyncClient, ready: str, source: Any
) -> None:
    from tranibor_api.db.session import get_engine

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    assert list(await _scheduled(client, artifact)) == [artifact]
    item = await _scheduled_item(artifact)
    await _job(item.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()

    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    async def read() -> tuple[int, list[dict[str, Any]]]:
        seen.clear()
        event.listen(get_engine().sync_engine, "before_cursor_execute", count)
        try:
            found = await _listed(client, scheduled="true")
        finally:
            event.remove(get_engine().sync_engine, "before_cursor_execute", count)
        return len(seen), found

    one, (first,) = await read()
    assert first["schedule"]["last_run_state"] == "succeeded", first
    await _clones(artifact, 4)
    five, found = await read()
    assert len(found) == 5
    assert {a["schedule"]["last_run_state"] for a in found} == {"succeeded"}
    assert all(a["schedule"]["agreement_ends_at"] for a in found), found
    assert five == one, f"{one} queries for one automation, {five} for five: {seen}"
