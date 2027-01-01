# SPDX-License-Identifier: Apache-2.0
"""What each customer uses and costs (S112-47): counted per installation and month from what is recorded, for
an administrator who may hold no role on the customer, and given as the CSV an invoice is written from."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import event, select, update
from tranibor_api.app_sessions import AppCtx
from tranibor_core import utcnow

from .agent_scopes_kit import add_member, as_user
from .kits.app_people import a_customer, a_person, a_session

pytestmark = pytest.mark.usefixtures("admin")

#: The first instant of the current month, and an instant of the month before it.
THIS = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
LAST = (THIS - timedelta(days=1)).replace(day=10, hour=12)
CSV = "/api/v1/orgs/northwind/app-usage"
SECRET = "Invoice of Mrs Baker"


async def _add(*rows: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for row in rows:
            session.add(row)
            await session.flush()


async def _made_at(customer: Any, at: datetime) -> None:
    """The installation and its grants as of `at`."""
    from tranibor_api.db.models import AppGrant, AppInstallation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for model, column in ((AppInstallation, AppInstallation.id), (AppGrant, AppGrant.installation_id)):
            await session.execute(
                update(model).where(column == customer.installation_id).values(created_at=at)
            )


def _cost(customer: Any | None, usd: float, at: datetime, **more: Any) -> Any:
    from tranibor_api.db.models import CostLedger

    values: dict[str, Any] = {
        "project_id": customer.project_id if customer else None,
        "provider": "p",
        "model": "m",
        "cost_usd": usd,
        "cost_eur": usd / 2,
        "fx_rate": 0.5,
        "ts": at,
        "kind": "model",
    }
    return CostLedger(**{**values, **more})


def _item(customer: Any, key: str, initiated_by: str | None, at: datetime, **more: Any) -> Any:
    from tranibor_api.db.models import WorkItem

    return WorkItem(
        project_id=customer.project_id,
        tracker_key=key,
        title=SECRET,
        state="ready",
        initiated_by=initiated_by,
        created_at=at,
        **more,
    )


async def _first_item(customer: Any) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(WorkItem.id).where(WorkItem.project_id == customer.project_id))
        return str(rows.scalars().first())


def _run(customer: Any, item: str, number: int, began: datetime, ended: datetime, **more: Any) -> Any:
    from tranibor_api.db.models import Run

    return Run(
        id=f"run-{customer.app}-{number}",
        work_item_id=item,
        project_id=customer.project_id,
        stage_role="writer",
        status="succeeded",
        admitted_at=began,
        ended_at=ended,
        **more,
    )


async def _statement(month: datetime) -> Any:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import usage

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        return await usage.statement(session, organisation, month.date().replace(day=1))


async def _organisation_figures(client: AsyncClient) -> dict[str, Any]:
    report = await client.get("/api/v1/orgs/northwind/usage", params={"months": 1})
    assert report.status_code == 200, report.text
    figures: dict[str, Any] = report.json()["months"][0]["figures"]
    return figures


async def _csv(client: AsyncClient, month: datetime) -> tuple[Response, list[dict[str, str]]]:
    answer = await client.get(CSV, params={"month": f"{month:%Y-%m}"})
    assert answer.status_code == 200, answer.text
    return answer, list(csv.DictReader(io.StringIO(answer.text.lstrip("\ufeff")), delimiter=";"))


async def _opens(client: AsyncClient, customer: Any, person: str) -> None:
    _, value = await a_session(person, customer)
    answer = await client.get(
        f"/api/v1/me/apps/northwind/{customer.app}/account-probe",
        headers={"Authorization": f"Bearer cha_{value}"},
    )
    assert answer.status_code == 200, answer.text


@pytest.fixture
def probe(app: Any) -> None:
    """A route of an app that only reads: what a person does who opens their app and does nothing."""

    async def looked(ctx: AppCtx) -> dict[str, str]:
        return {"app": ctx.app}

    app.add_api_route("/api/v1/me/apps/{org}/{app}/account-probe", looked, operation_id="readAppScreen")


async def test_app_people_do_not_change_the_organisation_s_count(
    client: AsyncClient, admin: str, probe: None
) -> None:
    mine, yours = await a_customer("mine"), await a_customer("yours")
    before = await _organisation_figures(client)
    ann = await a_person("ann@client.test", mine)
    bob = await a_person("bob@client.test", yours)
    for _ in range(2):  # twice the same month: one person
        await _opens(client, mine, ann)
    await _opens(client, yours, bob)

    figures = await _organisation_figures(client)
    assert figures["app_people"] == 2
    assert figures["active_people"] == before["active_people"]
    assert figures["departments"] == before["departments"]
    _, lines = await _csv(client, THIS)
    assert {line["app"]: line["people"] for line in lines} == {"mine": "1", "yours": "1"}


async def test_a_person_of_two_customers_is_counted_where_their_session_lived(
    client: AsyncClient, probe: None
) -> None:
    mine, yours = await a_customer("mine"), await a_customer("yours")
    ann = await a_person("ann@client.test", mine, yours)
    await _opens(client, mine, ann)
    _, lines = await _csv(client, THIS)
    assert {line["app"]: line["people"] for line in lines} == {"mine": "1", "yours": "0"}
    assert (await _organisation_figures(client))["app_people"] == 1


async def test_each_figure_is_counted_for_its_customer_and_its_month(client: AsyncClient) -> None:
    from tranibor_api.db.models import (
        Action,
        AppPhoneMessage,
        HumanRequest,
        MailCursor,
        OrgConnector,
    )

    mine, other = await a_customer("mine"), await a_customer("other")
    for customer in (mine, other):
        await _made_at(customer, LAST - timedelta(days=60))
    connector = OrgConnector(org_id=mine.org_id, name="mailbox", kind="mcp", type="mcp")
    await _add(connector)
    await _add(
        MailCursor(org_id=mine.org_id, project_id=mine.project_id, trigger="inbox", connector_id=connector.id)
    )
    opened = [
        "person:ann@client.test",
        "mcp:ann@client.test",
        "trigger:phone",
        "trigger:phone",
        "trigger:inbox",
        "trigger:shop",  # an HTTP trigger is neither
        "schedule:daily",
        "finding:1",
        None,
    ]
    await _add(*[_item(mine, f"w-{n}", by, LAST) for n, by in enumerate(opened)])
    await _add(_item(mine, "w-old", "person:x", LAST - timedelta(days=40)))
    await _add(_item(mine, "w-imported", "person:x", LAST, imported=True))
    item = await _first_item(mine)

    def decided(by: str | None, at: datetime | None) -> Any:
        return HumanRequest(
            work_item_id=item,
            project_id=mine.project_id,
            kind="approval",
            requested_at=LAST,
            decided_by=by,
            decided_at=at,
        )

    await _add(
        decided("ann@client.test", LAST),
        decided("admin@example.org", LAST),
        decided("the platform", LAST),
        decided("ann@client.test", THIS),
        decided(None, None),
    )
    hour = timedelta(hours=1)
    await _add(
        _run(mine, item, 1, LAST, LAST + hour),
        _run(mine, item, 2, LAST, LAST + hour / 2),
        _run(mine, item, 3, THIS - hour, THIS + 5 * hour),  # one hour of it is last month's
        _run(mine, item, 4, LAST, LAST + hour, backend="job"),
        _run(mine, item, 5, LAST, LAST + hour, imported=True),
    )
    await _add(
        _cost(mine, 1.25, LAST),
        _cost(mine, 0.75, LAST),
        _cost(mine, 9.0, LAST, kind="tool"),
        _cost(mine, 9.0, LAST, imported=True),
        _cost(mine, 9.0, THIS),
    )
    action = Action(
        org_id=mine.org_id,
        project_id=mine.project_id,
        work_item_id=item,
        origin="workflow",
        kind="phone.send",
        title="Send",
    )
    await _add(action)

    def message(number: int, status: str, at: datetime | None) -> Any:
        return AppPhoneMessage(
            org_id=mine.org_id,
            project_id=mine.project_id,
            installation_id=mine.installation_id,
            action_id=action.id,
            position=number,
            effect_key=f"e-{number}",
            to="+33100000000",
            text=SECRET,
            status=status,
            expires_at=LAST,
            reported_at=at,
        )

    await _add(
        message(1, "sent", LAST),
        message(2, "sent", LAST),
        message(3, "failed", LAST),
        message(4, "in_doubt", LAST),
        message(5, "queued", None),
        message(6, "sent", THIS),
    )

    _, lines = await _csv(client, LAST)
    by_app = {line["app"]: line for line in lines}
    assert by_app["mine"] | {"as_of": ""} == {
        "month": f"{LAST:%Y-%m}",
        "customer": "Mine",
        "reference": "",
        "app": "mine",
        "people": "0",
        "decisions": "2",
        "work_items": "9",
        "work_items_person": "2",
        "work_items_phone": "2",
        "work_items_mail": "1",
        "work_items_schedule": "1",
        "work_items_other": "3",
        "model_cost": "1.0000",  # EUR, the organisation's display currency when it declares none
        "currency": "EUR",
        "run_minutes": "150",
        "phone_messages": "2",
        "as_of": "",
    }
    assert datetime.fromisoformat(by_app["mine"]["as_of"]).tzinfo is not None
    nothing = by_app["other"]
    assert (nothing["work_items"], nothing["model_cost"], nothing["run_minutes"]) == ("0", "0.0000", "0")


async def test_the_sum_of_customers_is_the_organisation_s_cost(client: AsyncClient) -> None:
    """But for what belongs to no project, and to the projects that are no customer's: both are named."""
    from tranibor_api.db.models import Project

    mine, other = await a_customer("mine"), await a_customer("other")
    own = Project(org_id=mine.org_id, slug="own", name="Own", status="active", config={})
    await _add(own)
    now = utcnow()
    await _add(
        _cost(mine, 2.0, now),
        _cost(other, 3.0, now),
        _cost(None, 5.0, now, project_id=own.id),
        _cost(None, 7.0, now, org_id=mine.org_id),
    )
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Organization).where(Organization.id == mine.org_id).values(settings={"currency": "USD"})
        )
    found = await _statement(now)
    spend = (await _organisation_figures(client))["spend_usd"]
    customers = sum(one.cost for one in found.customers)
    assert (customers, found.cost_of_other_projects, found.cost_without_project) == (5, 5, 7)
    assert float(customers + found.cost_of_other_projects + found.cost_without_project) == spend
    assert found.currency == "USD"


async def test_the_csv_of_a_month_invoices_twenty_customers(client: AsyncClient) -> None:
    customers = [await a_customer(f"c{n:02d}") for n in range(20)]
    for n, customer in enumerate(customers):
        await _made_at(customer, LAST - timedelta(days=1))
        await _add(_cost(customer, 2.0 * (n + 1), LAST))
    late = await a_customer("late")  # made this month: nothing to invoice for the last one
    answer, lines = await _csv(client, LAST)
    assert answer.headers["content-type"].startswith("text/csv")
    assert f"apps-northwind-{LAST:%Y-%m}.csv" in answer.headers["content-disposition"]
    assert answer.text.startswith("\ufeff")
    assert [line["app"] for line in lines] == [c.app for c in customers]
    assert [line["model_cost"] for line in lines] == [f"{n + 1}.0000" for n in range(20)]
    _, current = await _csv(client, THIS)
    assert late.app in [line["app"] for line in current]


async def test_a_name_is_never_a_formula(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope

    mine = await a_customer("mine")
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(AppInstallation)
            .where(AppInstallation.id == mine.installation_id)
            .values(customer='=HYPERLINK("x")', reference="+33;1")
        )
    _, (line,) = await _csv(client, THIS)
    assert (line["customer"], line["reference"]) == ('\'=HYPERLINK("x")', "'+33;1")


async def test_the_figures_of_a_customer_nobody_gave_a_role_on_hold_no_text_of_theirs(
    client: AsyncClient,
) -> None:
    mine = await a_customer("mine")  # confidential, and the administrator has no role on it
    await _add(_item(mine, "w-1", "person:ann@client.test", utcnow()), _cost(mine, 4.0, utcnow()))
    answer, (line,) = await _csv(client, THIS)
    assert (line["work_items"], line["model_cost"]) == ("2", "2.0000")
    assert SECRET not in answer.text and "ann@client.test" not in answer.text
    await add_member(client, "someone@northwind.dev", "viewer")
    await as_user(client, "someone@northwind.dev")
    refused = await client.get(CSV, params={"month": f"{THIS:%Y-%m}"})
    assert refused.status_code == 403, refused.text


async def test_a_month_that_has_not_begun_or_is_not_a_month_is_refused(client: AsyncClient) -> None:
    await a_customer("mine")
    after = THIS + timedelta(days=40)
    for month in (f"{after:%Y-%m}", "2026-13", "0000-01", "2026-1"):
        answer = await client.get(CSV, params={"month": month})
        assert answer.status_code == 422, (month, answer.text)


async def test_people_no_longer_known_are_left_empty_not_zero(client: AsyncClient) -> None:
    mine = await a_customer("mine")
    long_ago = datetime(2020, 1, 15, tzinfo=UTC)
    await _made_at(mine, long_ago)
    _, (line,) = await _csv(client, long_ago)
    assert (line["people"], line["work_items"]) == ("", "0")


async def test_an_installation_answers_its_month_and_its_history(client: AsyncClient) -> None:
    mine = await a_customer("mine")
    await _made_at(mine, LAST - timedelta(days=1))
    await _add(_cost(mine, 2.0, LAST), _cost(mine, 6.0, utcnow()))
    listed = (await client.get("/api/v1/orgs/northwind/apps")).json()["items"][0]
    assert (listed["usage"]["month"], listed["usage"]["cost"]) == (f"{THIS:%Y-%m}", "3.0000")
    assert "usage_history" not in listed
    one = await client.get("/api/v1/orgs/northwind/apps/mine")
    assert one.status_code == 200, one.text
    assert [(m["month"], m["cost"]) for m in one.json()["usage_history"]] == [(f"{LAST:%Y-%m}", "1.0000")]


async def test_the_number_of_statements_does_not_grow_with_the_customers(client: AsyncClient) -> None:
    from tranibor_api.db.session import get_engine

    seen: list[str] = []

    def note(*args: Any) -> None:
        seen.append(str(args[2]))

    async def counted() -> int:
        seen.clear()
        _, lines = await _csv(client, THIS)
        assert lines
        return len(seen)

    engine = get_engine().sync_engine
    await a_customer("c0")
    await _add(_cost(await a_customer("c1"), 1.0, utcnow()))
    await counted()  # what the first request alone does (a session's last use)
    event.listen(engine, "before_cursor_execute", note)
    try:
        two = await counted()
        for n in range(2, 14):
            customer = await a_customer(f"c{n}")
            await _add(_cost(customer, 1.0, utcnow()), _item(customer, "w", "trigger:phone", utcnow()))
            await a_person(f"p{n}@client.test", customer)
        assert await counted() == two, seen
    finally:
        event.remove(engine, "before_cursor_execute", note)


def test_the_first_day_of_a_month_is_the_statement_s_month() -> None:
    from tranibor_api.services.apps import usage

    now = datetime(2027, 1, 3, tzinfo=UTC)
    assert usage.history_months(now)[-1] == date(2026, 12, 1)
    assert len(usage.history_months(now)) == usage.HISTORY_MONTHS
