"""A code session's spend reaches the ledger, a silent session expires, both are seen in Activity and Costs
(ADR 0344 points 6 and 9, S104-06).

The gateway is the `FakeGateway`: its `record_usage` is what a coding CLI spends under the session's key. It
does not prove LiteLLM's real batching delay: the fake's `spend_delay_reads` only imitates it."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeGateway

from .agent_scopes_kit import ADMIN, as_user
from .kits.code_sessions import (
    ME,
    item_of,
    open_session,
    row_of,
    served,
    turn_on,
)

__all__ = ["served"]

ORG_ACTIVITY = "/api/v1/orgs/northwind/activity"
CLOSE = {"revisions": 1, "files_changed": 1, "pushed": False}


async def ledger_of(session_id: str | None = None) -> list[Any]:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        query = select(CostLedger).where(CostLedger.code_session_id.is_not(None))
        if session_id is not None:
            query = query.where(CostLedger.code_session_id == session_id)
        return list((await session.execute(query)).scalars())


async def notices(kind: str) -> list[Any]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        return list(
            (await session.execute(select(PersonalNotice).where(PersonalNotice.kind == kind))).scalars()
        )


async def age(session_id: str, **fields: Any) -> None:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs=ALL_ORGS) as session:
        row = await session.get(CodeSession, session_id)
        assert row is not None
        for name, delta in fields.items():
            setattr(row, name, utcnow() - delta)


async def sweep() -> int:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.code_sessions import expire_due

    async with session_scope(orgs=ALL_ORGS) as session:
        return await expire_due(session)


def spend_some(gateway: FakeGateway, model: str, tokens_in: int = 10_000, tokens_out: int = 2_000) -> None:
    (key_id,) = gateway.keys
    gateway.record_usage(key_id, tokens_in, tokens_out, model=model)


async def test_the_spend_is_booked_once_though_the_hook_is_called_twice(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.code_sessions import book_code_session_spend

    await turn_on(client)
    item = await item_of(client, project)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    spend_some(served, shown["model"])
    closed = await client.post(f"{ME}/{shown['id']}/close", json={**CLOSE, "then": "keep"})
    assert closed.status_code == 200, closed.text
    async with session_scope(orgs=ALL_ORGS) as session:
        from tranibor_api.db.models import CodeSession

        row = await session.get(CodeSession, shown["id"])
        assert row is not None
        await book_code_session_spend(session, row)  # a second call books nothing
    (line,) = await ledger_of(shown["id"])
    assert line.kind == "model" and line.backend == "claude-code" and line.model == shown["model"]
    assert line.work_item_id == item["id"] and line.project_id == project["id"] and line.user_id
    assert (line.tokens_in, line.tokens_out) == (10_000, 2_000) and line.cost_usd > 0
    row = await row_of(shown["id"])
    assert row.spend_collected is True and row.spent_usd == pytest.approx(line.cost_usd)
    assert row.tokens == {"input": 10_000, "output": 2_000, "cache_read": 0, "cache_write": 0}
    assert served.revoked == ["key-1"], "booked first, then revoked"


async def test_a_key_that_spent_is_read_again_until_the_gateway_has_written_it(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import code_sessions

    monkeypatch.setattr(code_sessions, "READBACK_STEP_S", 0.01)
    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    spend_some(served, shown["model"])
    assert (await client.post(f"{ME}/{shown['id']}/heartbeat")).json()["spent_usd"] > 0
    served.spend_delay_reads = 3  # the next reads answer nothing, as LiteLLM's batch does
    served.spend_reads.clear()
    assert (await client.post(f"{ME}/{shown['id']}/close", json=CLOSE)).status_code == 200
    (line,) = await ledger_of(shown["id"])
    assert line.tokens_in == 10_000, "the spend the gateway wrote late is the one booked"


async def test_a_revoked_and_an_expired_session_are_booked_by_the_sweep_and_the_owner_is_told(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    silent = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    spend_some(served, silent["model"])
    revoked = (await open_session(client, project)).json()["session"]
    (revoked_key,) = [k for k in served.keys if k != "key-1"]
    served.record_usage(revoked_key, 5_000, 1_000, model=revoked["model"])
    await as_user(client, ADMIN)
    done = await client.post(
        f"/api/v1/orgs/northwind/code-sessions/{revoked['id']}/revoke", json={"reason": "stray"}
    )
    assert done.status_code == 200, done.text
    assert len(await ledger_of(revoked["id"])) == 1, "a revoked session is booked"
    await age(silent["id"], last_seen_at=timedelta(minutes=21))
    assert await sweep() == 1 and await sweep() == 0
    (line,) = await ledger_of(silent["id"])
    assert line.tokens_in == 10_000
    row = await row_of(silent["id"])
    assert (row.status, row.reason, row.spend_collected) == ("expired", "no_heartbeat", True)
    assert [n.user_id for n in await notices("code_session_expired")] == [row.user_id]
    (told,) = await notices("code_session_expired")
    assert told.payload["title"] == "Your code session ended" and "prompt" not in str(told.payload)
    assert all(k.revoked for k in await _keys()), "both keys are revoked"


async def _keys() -> list[Any]:
    from tranibor_api.db.models import GatewayKeyRow
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        return list((await session.execute(select(GatewayKeyRow))).scalars())


async def test_a_session_that_beats_is_not_expired_by_the_sweep(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    await age(shown["id"], last_seen_at=timedelta(minutes=15))
    assert (await client.post(f"{ME}/{shown['id']}/heartbeat")).json()["status"] == "open"
    assert await sweep() == 0
    assert (await row_of(shown["id"])).status == "open" and await ledger_of() == []
    await age(shown["id"], last_seen_at=timedelta(minutes=21))
    assert await sweep() == 1


async def test_the_beat_reads_the_spend_live_and_a_reached_cap_closes_the_session(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    first = (await client.post(f"{ME}/{shown['id']}/heartbeat")).json()
    assert first["status"] == "open" and first["spent_usd"] is None, "nothing spent is unknown, not zero"
    spend_some(served, shown["model"])
    cached = (await client.post(f"{ME}/{shown['id']}/heartbeat")).json()
    assert cached["spent_usd"] is None, "the reading is cached for a minute"
    from tranibor_api.services import code_sessions

    code_sessions._LIVE.clear()
    live = (await client.post(f"{ME}/{shown['id']}/heartbeat")).json()
    assert live["status"] == "open" and live["spent_usd"] == pytest.approx(0.06)
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:  # the session's cap is what the key spent
        row = await session.get(CodeSession, shown["id"])
        assert row is not None
        row.budget_usd = live["spent_usd"]
    code_sessions._LIVE.clear()
    over = (await client.post(f"{ME}/{shown['id']}/heartbeat")).json()
    assert over["status"] == "closed" and over["reason"] == "budget_exceeded"
    assert len(await ledger_of(shown["id"])) == 1 and not served.keys
    from tranibor_api.db.models import WorkItem

    async with session_scope(orgs=ALL_ORGS) as session:
        held = await session.get(WorkItem, item["id"])
        assert held is not None and held.paused is True, "released, paused"


async def test_a_session_on_a_lent_account_books_nothing_and_its_spend_stays_unknown(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.code_sessions import book_code_session_spend

    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    async with session_scope(orgs=ALL_ORGS) as session:
        from tranibor_api.db.models import CodeSession

        row = await session.get(CodeSession, shown["id"])
        assert row is not None
        row.gateway_key_id, row.credential = None, "subscription"
        await book_code_session_spend(session, row)
        assert row.spend_collected is True and row.spent_usd is None
    assert await ledger_of() == []


async def test_a_closed_session_that_spent_and_made_no_revision_is_marked_no_change(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    idle = (await open_session(client, project)).json()["session"]
    spend_some(served, idle["model"])
    closed = await client.post(
        f"{ME}/{idle['id']}/close", json={"revisions": 0, "files_changed": 0, "pushed": False}
    )
    assert closed.json()["session"]["spent_usd"] > 0 and closed.json()["session"]["no_change"] is True
    worked = (await open_session(client, project)).json()["session"]
    (key_id,) = list(served.keys)
    served.record_usage(key_id, 1_000, 100, model=worked["model"])
    done = await client.post(f"{ME}/{worked['id']}/close", json=CLOSE)
    assert done.json()["session"]["no_change"] is False


async def test_the_activity_lists_an_open_session_then_the_closed_one_and_not_another_organisations(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.models import CodeSession, Organization, Project, User
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_core import utcnow

    await turn_on(client)
    item = await item_of(client, project)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    spend_some(served, shown["model"])
    async with session_scope(orgs=ALL_ORGS) as session:
        other = Organization(slug="other", name="Other")
        session.add(other)
        await session.flush()
        theirs = Project(org_id=other.id, slug="secret", name="Secret", config={})
        session.add(theirs)
        who = (await session.execute(select(User))).scalars().first()
        assert who is not None
        await session.flush()
        now = utcnow()
        session.add(
            CodeSession(
                org_id=other.id, project_id=theirs.id, user_id=who.id, tool="opencode", credential="gateway",
                opened_at=now, expires_at=now + timedelta(hours=1), last_seen_at=now,
            )
        )  # fmt: skip
    await client.post(f"{ME}/{shown['id']}/heartbeat")
    listed = (await client.get(ORG_ACTIVITY, params={"kind": "code_session"})).json()
    (entry,) = listed["in_flight"]
    assert entry["kind"] == "code_session" and entry["id"] == shown["id"] and listed["finished"] == []
    assert entry["tool"] == "claude-code" and entry["credential"] == "gateway" and entry["person"]
    assert entry["project_slug"] == "billing-api" and entry["work_item_key"] == item["tracker_key"]
    assert entry["spend"]["cost_usd"] == pytest.approx(0.06) and entry["can_stop"] is True
    assert (await client.get(ORG_ACTIVITY, params={"kind": "run"})).json()["in_flight"] == []
    await client.post(f"{ME}/{shown['id']}/close", json={**CLOSE, "then": "keep"})
    after = (await client.get(ORG_ACTIVITY)).json()
    assert after["in_flight"] == []
    (ended,) = [e for e in after["finished"] if e["kind"] == "code_session"]
    assert ended["status"] == "closed" and ended["spend"]["booked"] is True and ended["can_stop"] is False


async def test_the_activity_of_a_session_without_a_key_says_no_spend(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    (entry,) = (await client.get(ORG_ACTIVITY, params={"kind": "code_session"})).json()["in_flight"]
    assert entry["id"] == shown["id"] and entry["spend"] is None, "unknown, never zero"


async def test_the_cost_report_groups_by_person_and_by_session(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    spend_some(served, shown["model"])
    await client.post(f"{ME}/{shown['id']}/close", json=CLOSE)
    opened = (await row_of(shown["id"])).opened_at
    by_person = (await client.get("/api/v1/orgs/northwind/costs", params={"group_by": "person"})).json()
    rows = {r["key"]: r["cost_usd"] for r in by_person["rows"]}
    me = (await client.get("/api/v1/me")).json()
    assert rows.get(me.get("display_name") or me["email"]) == pytest.approx(0.06), rows
    by_session = (
        await client.get("/api/v1/orgs/northwind/costs", params={"group_by": "code_session"})
    ).json()
    assert {r["key"]: r["cost_usd"] for r in by_session["rows"]} == {
        f"claude-code · billing-api · {opened:%Y-%m-%d %H:%M}": pytest.approx(0.06)
    }
    at_project = await client.get(
        f"/api/v1/projects/{project['id']}/costs", params={"group_by": "code_session"}
    )
    assert at_project.status_code == 200 and len(at_project.json()["rows"]) == 1


async def test_the_stream_follows_a_code_session_with_or_without_a_work_item(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.activity import ActivityFilters, ActivityReader, entry_of_event
    from tranibor_contracts import TraniborEvent

    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    async with session_scope(orgs=ALL_ORGS) as session:
        from tranibor_api.db.models import CodeSession, Organization

        row = await session.get(CodeSession, shown["id"])
        organisation = await session.get(Organization, row.org_id) if row else None
        assert row is not None and organisation is not None
        principal = Principal(
            user_id=row.user_id, email=ADMIN, display_name="Admin", kind="user",
            org_roles={"northwind": "org_admin"}, project_roles={},
        )  # fmt: skip
        reader = ActivityReader(principal, organisation.id, "northwind", ActivityFilters(kind="code_session"))
        event = TraniborEvent.emit(
            "tranibor.workitem.code_session", source="/t", subject=row.id, code_session_id=row.id
        )
        found = await entry_of_event(session, reader, event)
        assert found is not None and found[0] == "activity.upsert" and found[1].id == shown["id"]
        other = ActivityReader(principal, organisation.id, "northwind", ActivityFilters(kind="run"))
        assert await entry_of_event(session, other, event) is None


async def test_a_session_shorter_than_a_beat_waits_for_the_spend_the_gateway_writes_late(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 2026-12-22: 14 s of opencode, no beat, LiteLLM wrote its 0.12 USD after the close read: nothing booked.
    from tranibor_api.services import code_sessions

    monkeypatch.setattr(code_sessions, "READBACK_STEP_S", 0.01)
    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    await age(shown["id"], opened_at=timedelta(seconds=30))
    spend_some(served, shown["model"])
    served.spend_delay_reads = 3  # no beat read it, and the first reads at the end answer nothing
    served.spend_reads.clear()
    assert (await client.post(f"{ME}/{shown['id']}/close", json=CLOSE)).status_code == 200
    (line,) = await ledger_of(shown["id"])
    assert line.tokens_in == 10_000, "the spend of a short session is waited for, not booked as nothing"


async def test_a_session_closed_at_once_is_read_once_without_waiting(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import code_sessions

    monkeypatch.setattr(code_sessions, "READBACK_TIMEOUT_S", 30.0)
    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    served.spend_reads.clear()
    assert (await client.post(f"{ME}/{shown['id']}/close", json=CLOSE)).status_code == 200
    assert len(served.spend_reads) == 1, "a session that never ran its tool does not hold its close"
