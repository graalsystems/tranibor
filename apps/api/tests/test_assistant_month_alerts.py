# SPDX-License-Identifier: Apache-2.0
"""An assistant's month, spent, stops every discussion and scheduled task of it for the whole organisation:
those who manage it are warned at 50, 80 and 100 % of `per_installation_month_usd`, once each per month.

Each writer of a ledger line that names an installation has its test (a turn, a tool call of a turn, a write
the person confirmed, a task's run); then who reads the alert, what it says, and two checks at once on
PostgreSQL."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits.assistant_install import ORG, offline  # noqa: F401
from .kits.assistant_rights import AUDIENCE, OWNERS, _as, _budget, _member, _open, _ready, _turn
from .kits.assistant_tasks import TASKS, _installation_id, _subscriber, as_admin, markets  # noqa: F401
from .kits.assistant_tasks import _ready as _ready_with_tasks
from .kits.assistant_tasks import offline as tasks_offline  # noqa: F401
from .kits.on_postgres import on_postgres  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

SLUG = "investment-assistant"
ALERTS = f"{ORG}/budget-alerts"


async def _alerts() -> list[Any]:
    from tranibor_api.db.models import BudgetAlert
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(BudgetAlert).where(BudgetAlert.scope == "installation").order_by(BudgetAlert.threshold)
        )
        return list(rows.scalars())


async def _notices() -> list[Any]:
    from tranibor_api.db.models import PlaceNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(PlaceNotice).where(PlaceNotice.event == "assistant.budget"))
        return list(rows.scalars())


async def _thresholds() -> list[int]:
    return [alert.threshold for alert in await _alerts()]


async def _spend(installation: str, usd: float) -> None:
    """A ledger line of the installation, written directly: it wakes no check."""
    from tranibor_api.db.models import AssistantInstallation, CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(AssistantInstallation, installation)
        assert row is not None
        session.add(
            CostLedger(org_id=row.org_id, kind="model", cost_usd=usd, ts=utcnow(), installation_id=row.id)
        )


async def _check(installation: str) -> list[Any]:
    from tranibor_api.services.budget_alerts import check_installation_month

    return await check_installation_month(installation)


async def _month(installation: str) -> float:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_access import month_spend

    async with session_scope(orgs="*") as session:
        return await month_spend(session, installation)


async def test_turns_warn_once_per_threshold_on_the_cap_in_force(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
) -> None:
    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    installation = await _installation_id()
    reader = await _as(app, "reader@northwind.dev")
    conversation = await _open(reader)
    upstream.tokens_in = 50_000
    upstream.model.say("One.").say("Two.").say("Three.")
    assert (await _turn(reader, conversation)).status_code == 200
    one = await _month(installation)
    assert one > 0.02
    assert await _thresholds() == [], "far below half of the manifest's 500 $"

    await as_admin(client)
    await _budget(client, per_installation_month_usd=2 * one / 0.9)
    assert (await _turn(reader, conversation)).status_code == 200
    assert await _thresholds() == [50, 80]
    first = await _alerts()

    await _budget(client, per_installation_month_usd=3 * one)
    assert (await _turn(reader, conversation)).status_code == 200
    third = await _alerts()
    assert [a.threshold for a in third] == [50, 80, 100]
    assert [a.id for a in third[:2]] == [a.id for a in first], "a threshold is warned once a month"
    assert {a.period for a in third} == {"month"} and {a.period_key for a in third} == {
        utcnow().strftime("%Y-%m")
    }
    assert {a.subject for a in third} == {SLUG}

    notices = await _notices()
    assert sorted(n.reference for n in notices) == sorted(a.id for a in third), "one notice an alert"
    # A total of the installation: neither the alert nor its notice names who spent.
    said = str([n.payload for n in notices])
    assert "reader" not in said and "@" not in said


async def test_the_manifests_cap_counts_when_nobody_overrode_it(
    client: AsyncClient, org: str, offline: Path
) -> None:
    await _ready(client)
    installation = await _installation_id()
    await _spend(installation, 251.0)  # the manifest caps the month at 500 $
    await _check(installation)
    assert await _thresholds() == [50]


async def test_a_cap_with_less_than_the_smallest_key_left_is_reached(
    client: AsyncClient, org: str, offline: Path
) -> None:
    await _ready(client)
    installation = await _installation_id()
    await _budget(client, per_installation_month_usd=10)
    await _spend(installation, 9.995)  # the next turn is refused: under 0.01 $ is left
    await _check(installation)
    assert await _thresholds() == [50, 80, 100]


@pytest.mark.parametrize("writer", ["a tool call of a turn", "a write the person confirmed"])
async def test_a_priced_call_of_a_discussion_is_counted(
    client: AsyncClient, org: str, app: Any, offline: Path, writer: str
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_actions import book
    from tranibor_api.services.conversation_booking import book_call
    from tranibor_api.services.identity_exchange import SERVICE, Acting

    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    await _budget(client, per_installation_month_usd=10)
    conversation = await _open(await _as(app, "reader@northwind.dev"))
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        project = await session.get(Project, record.project_id)
        assert project is not None
        if writer == "a tool call of a turn":
            await book_call(
                session, record, tool="search", provider="p", need="web", status=200, text="found",
                price_usd=6.0, project=project, mode="ignore",
            )  # fmt: skip
        else:
            tool: Any = SimpleNamespace(
                name="markets__order",
                connector=SimpleNamespace(name="markets"),
                operation=SimpleNamespace(price_usd=6.0),
            )
            acting = Acting(SERVICE, record.user_id or "", "reader", record.org_id, "assistant:x")
            await book(session, record, project, tool, 200, {}, acting)
        assert await _thresholds() == [], "not before the line is committed"
    assert await _thresholds() == [50]


async def test_a_tasks_run_is_counted(
    client: AsyncClient,
    org: str,
    app: Any,
    tasks_offline: Path,
    markets: Any,
) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.costs import record_cost

    await _ready_with_tasks(client)
    mine = await _subscriber(client, app, "mine@northwind.dev")
    await as_admin(client)
    await _budget(client, per_installation_month_usd=10)
    run = (await mine.post(f"{TASKS}/morning_brief/run")).json()
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, run["work_item_id"])
        assert item is not None
        session.add(
            Run(id="run-alert-1", work_item_id=item.id, project_id=item.project_id, stage_role="brief",
                status="succeeded")
        )  # fmt: skip
        await session.flush()
        await record_cost(
            session, project_id=item.project_id, work_item_id=item.id, run_id="run-alert-1", provider="p",
            model="m", backend=None, stage_role="brief", size=None, tokens_in=1, tokens_out=1,
            tokens_cached=0, cost_usd=8.5, fx_rate=1.0,
        )  # fmt: skip
    assert await _thresholds() == [50, 80]


async def test_the_administrator_and_the_owners_read_it_and_nobody_else(
    client: AsyncClient, org: str, app: Any, offline: Path
) -> None:
    await _member(client, "owner@northwind.dev", [OWNERS])
    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    installation = await _installation_id()
    await _budget(client, per_installation_month_usd=10)
    await _spend(installation, 6.0)
    await _check(installation)

    seen = (await client.get(ALERTS)).json()["items"]
    assert [(a["scope"], a["subject"], a["threshold"], a["can_acknowledge"]) for a in seen] == [
        ("installation", SLUG, 50, True)
    ]
    # A role on the organisation reads the agents' alerts, not an assistant's it does not manage.
    reader = await _as(app, "reader@northwind.dev")
    assert (await reader.get(ALERTS)).json()["items"] == []
    acknowledge = f"{ALERTS}/{seen[0]['id']}/acknowledge"
    assert (await reader.post(acknowledge)).status_code == 403
    owner = await _as(app, "owner@northwind.dev")
    assert [a["id"] for a in (await owner.get(ALERTS)).json()["items"]] == [seen[0]["id"]]
    assert (await owner.post(acknowledge)).status_code == 200


async def test_uninstalling_takes_its_alerts_away(client: AsyncClient, org: str, offline: Path) -> None:
    await _ready(client)
    installation = await _installation_id()
    await _budget(client, per_installation_month_usd=10)
    await _spend(installation, 6.0)
    await _check(installation)
    assert await _thresholds() == [50]
    assert (await client.delete(f"{ORG}/assistants/{SLUG}")).status_code == 204
    assert await _thresholds() == []


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_checks_at_once_on_postgresql_warn_once(
    client: AsyncClient, org: str, offline: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import budget_alerts

    await _ready(client)
    installation = await _installation_id()
    await _budget(client, per_installation_month_usd=10)
    await _spend(installation, 12.0)

    both, arrived = 4, asyncio.Event()
    waiting: list[int] = []
    read = budget_alerts.month_spend

    async def together(*args: Any, **kwargs: Any) -> float:
        spent = await read(*args, **kwargs)
        waiting.append(1)
        if len(waiting) == both:
            arrived.set()
        await arrived.wait()  # every check has read the month before any of them writes
        return spent

    monkeypatch.setattr(budget_alerts, "month_spend", together)
    raised = await asyncio.wait_for(asyncio.gather(*(_check(installation) for _ in range(both))), 60)
    assert sorted(a.threshold for found in raised for a in found) == [50, 80, 100]
    assert await _thresholds() == [50, 80, 100]
    assert len(await _notices()) == 3
