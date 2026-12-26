# SPDX-License-Identifier: Apache-2.0
"""An organisation's administrator lists its members' scheduled automations and suspends or resumes one
(S108-03, ADR 0356 §4).

Each guard has its test: the answer holds state only, never a name, a title, a script, a parameter or a
sentence that may name a file; only an administrator, only their organisation; a suspended schedule starts
nothing and its owner neither sets nor removes it, still runs it by hand, and is told once at each gesture; a
resume catches nothing up. The data is invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
from tranibor_adapters.fakes.render_check import FakeRenderChecker
from tranibor_core import utcnow

from .agent_scopes_kit import as_user
from .kits.ask_sources import SUPPLIER
from .kits.automation_delegations import SCRIPT_A, _agree, _made
from .kits.discussion_offers import ADMIN, MEMBER, plugins  # noqa: F401
from .kits.make_again import API, DAILY, _again, _made_once, _next_seven, _pass, _schedule
from .kits.make_jobs import _makes, checker, store  # noqa: F401
from .kits.user_exchange import idp, source  # noqa: F401
from .kits.write_batches import ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = f"{API}/orgs/northwind/automations"
#: Recognisable strings planted wherever an artifact's content or a sentence about it lives.
PLANTED = (
    "PLANTED-name",
    "PLANTED-title",
    "PLANTED-question",
    "PLANTED-script",
    "PLANTED-param",
    "PLANTED-stopped",
    "PLANTED-refusal",
)


async def _listed(client: AsyncClient, **params: Any) -> dict[str, Any]:
    read = await client.get(ORG, params=params)
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _suspend(client: AsyncClient, artifact: str, reason: str = "It reads too much") -> Any:
    return await client.post(f"{ORG}/{artifact}/suspend", json={"reason": reason})


async def _resume(client: AsyncClient, artifact: str) -> Any:
    return await client.post(f"{ORG}/{artifact}/resume")


async def _set_schedule(client: AsyncClient, artifact: str, **body: Any) -> None:
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, **body})
    assert set_.status_code == 200, set_.text


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = list((await session.execute(select(model).where(*where))).scalars())
        for row in found:
            session.expunge(row)
        return found


async def _change(artifact: str, **values: Any) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import ArtifactSchedule
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactSchedule).where(ArtifactSchedule.artifact_id == artifact).values(**values)
        )


async def _plant(artifact: str) -> None:
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        head = await session.get(ArtifactHead, artifact)
        assert head is not None
        rows = await session.execute(select(ArtifactRecord).where(ArtifactRecord.head_id == artifact))
        for row in rows.scalars():
            if row.recipe:
                digest = row.recipe["script_digest"]
                row.recipe = {**row.recipe, "question": "PLANTED-question", "script": "PLANTED-script"}
                head.recipe_params = {"script_digest": digest, "params": {"who": "PLANTED-param"}}
            row.name, row.title = "PLANTED-name", "PLANTED-title"
        head.name, head.title = "PLANTED-name", "PLANTED-title"
    await _change(artifact, stopped="PLANTED-stopped", last_refusal="PLANTED-refusal")


async def test_it_says_the_state_the_operations_and_the_agreement_and_never_any_content(
    client: AsyncClient, ready: str, idp: FakeIdentityProvider
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    await _set_schedule(client, artifact)
    assert list(await _pass(_next_seven())) == [artifact]
    await _plant(artifact)

    answered = await client.get(ORG)
    assert answered.status_code == 200, answered.text
    (one,) = answered.json()["items"]
    assert one["id"] == artifact and one["owner"]["email"] and one["owner"]["id"]
    assert (one["cron"], one["timezone"], one["state"]) == (DAILY, "UTC", "on"), one
    assert one["reads"] == [
        {
            "connector": SUPPLIER,
            "operations": ["suivi_commande"],
            "identity": "person",
            "mode": "user_exchange",
        }
    ]
    assert one["writes"] == [{"connector": SUPPLIER, "operations": ["commander_poste"]}]
    assert one["refused_reads"] == []
    assert one["agreement"] == "active" and one["agreement_ends_at"] is not None
    assert one["next_run_at"] is not None and one["last_run_at"] is not None
    assert one["last_run_state"] == "running" and one["suspended"] is None

    suspended = await _suspend(client, artifact)
    resumed = await _resume(client, artifact)
    for response in (answered, suspended, resumed):
        assert response.status_code == 200, response.text
        for planted in PLANTED:
            assert planted not in response.text, f"an administrator read {planted}"


async def test_it_names_the_reads_the_schedule_can_no_longer_make(client: AsyncClient, ready: str) -> None:
    """Once the connector is kept off schedules, before any window has met it (S108-02)."""
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    await _set_schedule(client, artifact)
    turned = await client.put(
        f"{API}/orgs/northwind/ask/connectors/{SUPPLIER}/scheduled-reads", json={"allowed": False}
    )
    assert turned.status_code == 200, turned.text

    (one,) = (await _listed(client))["items"]
    assert one["state"] == "on", one
    (refused,) = one["refused_reads"]
    assert (refused["connector"], refused["operation"], refused["code"]) == (
        SUPPLIER,
        "suivi_commande",
        "connector_off_schedule",
    )


async def _clone_head(artifact: str, suffix: str) -> str:
    """Another artifact of the same owner, with no revision: enough to hold a schedule of its own."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        head = await session.get(ArtifactHead, artifact)
        assert head is not None
        values = {c.name: getattr(head, c.name) for c in ArtifactHead.__table__.columns}
        clone = ArtifactHead(**{**values, "id": f"head-{suffix}", "name": f"{suffix}.html"})
        session.add(clone)
    return f"head-{suffix}"


async def _add_schedule(artifact: str, like: Any, **values: Any) -> None:
    from tranibor_api.db.models import ArtifactSchedule
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(
            ArtifactSchedule(
                **{
                    "org_id": like.org_id,
                    "artifact_id": artifact,
                    "owner_user_id": like.owner_user_id,
                    "cron": DAILY,
                    "timezone": "UTC",
                    **values,
                }
            )
        )


def _clock(monkeypatch: pytest.MonkeyPatch, every_read: timedelta) -> None:
    """The listing's clock: ten seconds before a minute ends, far from `DAILY`, then `every_read` later at
    each page read."""
    from tranibor_api.services import org_automations

    at = utcnow().replace(hour=12, minute=30, second=50, microsecond=0) - every_read

    def read() -> datetime:
        nonlocal at
        at += every_read
        return at

    monkeypatch.setattr(org_automations, "utcnow", read)


@pytest.mark.parametrize(
    "between_pages", [timedelta(0), timedelta(seconds=61)], ids=["same minute", "a window passes"]
)
async def test_the_held_ones_come_first_then_the_next_to_run_page_by_page_one_organisation_at_a_time(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    checker: FakeRenderChecker,
    monkeypatch: pytest.MonkeyPatch,
    between_pages: timedelta,
) -> None:
    """The order, and each row once, also when `soon`, which runs every minute, passes a window between two
    pages."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    _clock(monkeypatch, between_pages)
    _, _, artifact = await _made_once(client)
    await _set_schedule(client, artifact)
    first = await _schedule(artifact)
    soon = await _clone_head(artifact, "soon")
    await _add_schedule(soon, first, cron="* * * * *")
    off = await _clone_head(artifact, "off")
    await _add_schedule(off, first, enabled=False)
    stopped = await _clone_head(artifact, "stopped")
    await _add_schedule(stopped, first, enabled=False, stopped="its input is gone")
    elsewhere = await _clone_head(artifact, "elsewhere")
    async with session_scope(orgs="*") as session:
        other = Organization(slug="globex", name="Globex")
        session.add(other)
        await session.flush()
        other_id = other.id
    await _add_schedule(elsewhere, first, org_id=other_id)

    everything = await _listed(client)
    assert [(i["id"], i["state"]) for i in everything["items"]] == [
        (stopped, "stopped"),
        (soon, "on"),
        (artifact, "on"),
        (off, "off"),
    ]
    assert everything["meta"] == {"next_cursor": None, "has_more": False}
    assert everything["items"][0]["next_run_at"] is None

    seen: list[str] = []
    cursor: str | None = None
    for _ in range(4):
        page = await _listed(client, limit=1, **({"cursor": cursor} if cursor else {}))
        seen += [i["id"] for i in page["items"]]
        cursor = page["meta"]["next_cursor"]
    assert seen == [stopped, soon, artifact, off] and cursor is None
    assert (await client.get(ORG, params={"cursor": "nonsense"})).status_code == 422

    assert (await _suspend(client, elsewhere)).status_code == 404, "another organisation's"
    assert (await _resume(client, elsewhere)).status_code == 404
    assert (await _suspend(client, "no-such-artifact")).status_code == 404
    assert (await _suspend(client, off)).json()["state"] == "suspended"
    held = [i["id"] for i in (await _listed(client))["items"]][:2]
    assert sorted(held) == sorted([off, stopped]), "what is suspended is held, above the next to run"


async def test_only_an_administrator_lists_suspends_and_resumes_and_a_reason_is_asked(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import ArtifactSchedule

    _, _, artifact = await _made_once(client)
    await _set_schedule(client, artifact)
    for reason in ("", "   ", "x" * 501):
        assert (await _suspend(client, artifact, reason)).status_code == 422, repr(reason)
    await as_user(client, MEMBER)
    assert (await client.get(ORG)).status_code == 403
    assert (await _suspend(client, artifact)).status_code == 403
    assert (await _resume(client, artifact)).status_code == 403
    (row,) = await _rows(ArtifactSchedule)
    assert row.suspended_at is None


async def test_a_suspended_schedule_starts_nothing_its_owner_cannot_remake_it_and_is_told_once(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import AuditLog, PersonalNotice

    _, _, artifact = await _made_once(client)
    await _set_schedule(client, artifact)

    suspended = await _suspend(client, artifact, "  Costs too much.  ")
    assert suspended.status_code == 200, suspended.text
    said = suspended.json()
    assert said["state"] == "suspended" and said["next_run_at"] is None
    assert said["suspended"]["reason"] == "Costs too much." and said["suspended"]["by"] == ADMIN
    again = await _suspend(client, artifact, "another reason")
    assert again.status_code == 200 and again.json()["suspended"] == said["suspended"], "idempotent"

    assert await _pass(_next_seven()) == {} and len(await _makes()) == 1, "no window starts it"
    for gesture in (
        client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY}),
        client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "enabled": False}),
        client.delete(f"{API}/artifacts/{artifact}/schedule"),
    ):
        refused = await gesture
        assert refused.status_code == 409 and refused.json()["code"] == "automation_suspended", refused.text
        assert "Costs too much. Only an administrator" in refused.json()["detail"]
    owner = (await client.get(f"{API}/artifacts/{artifact}/schedule")).json()
    assert owner["enabled"] is True and owner["next_run_at"] is None
    assert owner["suspended"] == {"at": said["suspended"]["at"], "reason": "Costs too much."}, "not who"
    await _again(client, artifact)  # a run by hand stays the owner's

    (told,) = await _rows(PersonalNotice, PersonalNotice.kind == "automation_suspended")
    assert told.payload["url"].endswith(f"/artifacts/{artifact}")
    assert "Costs" not in str(told.payload)
    (row,) = await _rows(AuditLog, AuditLog.action == "automation.suspended")
    assert row.target_id == artifact and row.payload["reason"] == "Costs too much."

    for _ in range(2):
        lifted = await _resume(client, artifact)
        assert lifted.status_code == 200 and lifted.json()["state"] == "on", lifted.text
        assert lifted.json()["suspended"] is None
    assert len(await _rows(PersonalNotice, PersonalNotice.kind == "automation_resumed")) == 1
    (audited,) = await _rows(AuditLog, AuditLog.action == "automation.resumed")
    assert audited.target_id == artifact
    # Suspended anew, the owner is told anew.
    assert (await _suspend(client, artifact)).status_code == 200
    assert len(await _rows(PersonalNotice, PersonalNotice.kind == "automation_suspended")) == 2


async def test_a_resume_catches_nothing_up_and_runs_from_the_next_window(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    checker: FakeRenderChecker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import org_automations

    _, _, artifact = await _made_once(client)
    await _set_schedule(client, artifact)
    assert (await _suspend(client, artifact)).status_code == 200
    later = _next_seven() + timedelta(days=3)  # windows passed while suspended, the last one a minute ago
    assert await _pass(later) == {}
    monkeypatch.setattr(org_automations, "utcnow", lambda: later)
    assert (await _resume(client, artifact)).status_code == 200
    assert await _pass(later) == {}, "the window that passed while suspended never runs"
    assert list(await _pass(later + timedelta(days=1))) == [artifact]


async def test_a_suspended_one_is_still_stopped_and_an_earlier_pass_starts_nothing(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import make_again

    _, _, artifact = await _made_once(client)
    await _set_schedule(client, artifact)
    async with session_scope(orgs="*") as session:
        read_before = await make_again.schedule_of(session, artifact)
        assert read_before is not None
        session.expunge(read_before)
    assert (await _suspend(client, artifact)).status_code == 200
    async with session_scope(orgs="*") as session:
        # A pass that read the schedule before the suspension committed: its claim is refused.
        held = await session.merge(read_before, load=False)
        assert await make_again._fire(session, held, _next_seven()) is None
    assert len(await _makes()) == 1

    async with session_scope(orgs="*") as session:  # an offer revoked (ADR 0338 §1)
        assert await make_again.stop_schedule(session, artifact, "the approval was revoked") is True
    (one,) = (await _listed(client))["items"]
    assert one["state"] == "suspended"
    assert (await _resume(client, artifact)).json()["state"] == "stopped"
    assert await _pass(_next_seven() + timedelta(days=1)) == {}


async def test_an_owner_who_read_it_before_the_suspension_does_not_delete_it(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    checker: FakeRenderChecker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import make_again

    _, _, artifact = await _made_once(client)
    await _set_schedule(client, artifact)
    asked: list[Any] = []
    judge = make_again.refuse_suspended

    def read_before(found: Any) -> None:
        """The first judgement is of the row as it was before the suspension."""
        asked.append(found)
        if len(asked) > 1:
            judge(found)

    assert (await _suspend(client, artifact)).status_code == 200
    monkeypatch.setattr(make_again, "refuse_suspended", read_before)

    refused = await client.delete(f"{API}/artifacts/{artifact}/schedule")

    assert refused.status_code == 409 and refused.json()["code"] == "automation_suspended", refused.text
    assert (await _schedule(artifact)).suspended_at is not None


async def test_five_automations_of_one_owner_read_what_they_reach_once(
    client: AsyncClient, ready: str
) -> None:
    """What an owner reaches in Ask is the costly part of a row: a page reads it once per owner."""
    from sqlalchemy import event
    from tranibor_api.db.session import get_engine

    from .kits.automation_delegations import (
        _clones,
        _scheduled,
    )

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    assert await _scheduled(client, artifact)
    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    async def read(rows: int) -> tuple[int, int]:
        seen.clear()
        assert len((await _listed(client))["items"]) == rows
        return len(seen), sum("FROM automation_grants" in statement for statement in seen)

    event.listen(get_engine().sync_engine, "before_cursor_execute", count)
    try:
        one, reach = await read(1)
        await _clones(artifact, 4)
        five, reach_of_five = await read(5)
    finally:
        event.remove(get_engine().sync_engine, "before_cursor_execute", count)

    assert reach == reach_of_five == 1, "read once, whatever the number of rows"
    assert (five - one) / 4 <= 30, f"{one} queries for one automation, {five} for five"


async def test_my_space_neither_switches_nor_deletes_a_suspended_one_and_says_who_holds_it(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    """My space is another door to the owner's schedule (ADR 0348 §8): a suspension holds there too."""
    _, _, artifact = await _made_once(client)
    await _set_schedule(client, artifact)
    mine = f"{API}/orgs/northwind/me/space/automations"
    row = f"{mine}/recipe:{artifact}"
    assert (await _suspend(client, artifact, "It reads too much")).status_code == 200

    (shown,) = (await client.get(mine)).json()["items"]
    assert shown["state"] == "stopped" and shown["next_run_at"] is None, shown
    assert shown["state_detail"] == "an administrator suspended it: It reads too much"
    for refused in (
        await client.post(f"{row}/pause"),
        await client.post(f"{row}/resume"),
        await client.delete(row),
    ):
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "automation_suspended", refused.text
    held = await _schedule(artifact)
    assert held.enabled is True and held.suspended_at is not None

    assert (await _resume(client, artifact)).status_code == 200
    (back,) = (await client.get(mine)).json()["items"]
    assert back["state"] == "active" and back["next_run_at"] is not None
    assert (await client.delete(row)).status_code == 204
    assert (await client.get(mine)).json()["items"] == []
