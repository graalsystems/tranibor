# SPDX-License-Identifier: Apache-2.0
"""What each customer used: `downloadAppUsage`, a month as CSV (S112-47, `services/apps/usage.py`), and the
shape of those figures in the answers of an installation."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel
from tranibor_core import utcnow

from ...deps import Db, Me
from ...errors import forbidden, unprocessable
from ...rbac import Permission
from ...services.apps import usage
from ...services.artifact_record_exports import FORMULA_STARTS
from ...services.organisations import organisation_by_slug
from ...services.usage_activity import month_of

router = APIRouter(tags=["apps"])

COLUMNS = (
    "month",
    "customer",
    "reference",
    "app",
    "people",
    "decisions",
    "work_items",
    "work_items_person",
    "work_items_phone",
    "work_items_mail",
    "work_items_schedule",
    "work_items_other",
    "model_cost",
    "currency",
    "run_minutes",
    "phone_messages",
    "as_of",
)


class AppOpeners(BaseModel):
    person: int
    phone: int
    mail: int
    schedule: int
    other: int


class AppUsageDto(BaseModel):
    """`AppUsage`: one UTC month of one customer; the current one, so far."""

    month: str
    people: int
    decisions: int
    work_items: int
    work_items_by: AppOpeners
    cost: str
    currency: str
    run_minutes: int
    phone_messages: int
    as_of: datetime


def answered(found: usage.CustomerUsage) -> AppUsageDto | None:
    """None for a month whose people are not known any more: the contract has no unknown, and zero is none."""
    if found.people is None:
        return None
    by = found.opened_by
    return AppUsageDto(
        month=found.month,
        people=found.people,
        decisions=found.decisions,
        work_items=found.work_items,
        work_items_by=AppOpeners(
            person=by.person, phone=by.phone, mail=by.mail, schedule=by.schedule, other=by.other
        ),
        cost=str(found.cost),
        currency=found.currency,
        run_minutes=found.run_minutes,
        phone_messages=found.phone_messages,
        as_of=found.as_of,
    )


def _text(value: str | None) -> str:
    """A cell a person typed, which a spreadsheet must not read as a formula."""
    text = value or ""
    return f"'{text}" if text.startswith(FORMULA_STARTS) else text


def _line(found: usage.CustomerUsage) -> list[object]:
    by = found.opened_by
    return [
        found.month,
        _text(found.customer),
        _text(found.reference),
        found.slug,
        "" if found.people is None else found.people,
        found.decisions,
        found.work_items,
        by.person,
        by.phone,
        by.mail,
        by.schedule,
        by.other,
        found.cost,
        found.currency,
        found.run_minutes,
        found.phone_messages,
        found.as_of.isoformat(),
    ]


@router.get("/orgs/{org}/app-usage", operation_id="downloadAppUsage")
async def download_app_usage(
    org: str,
    session: Db,
    principal: Me,
    month: Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
) -> Response:
    if not principal.can(Permission.APP_MANAGE, org):
        raise forbidden(f"reading what the apps of {org[:64]} used takes being its org_admin")
    organisation = await organisation_by_slug(session, org)
    year, number = month.split("-")
    if year == "0000" or (first := date(int(year), int(number), 1)) > month_of(utcnow()):
        raise unprocessable(f"the month {month} has not begun")
    found = await usage.statement(session, organisation, first)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(COLUMNS)
    writer.writerows(_line(customer) for customer in found.customers)
    # The BOM, as every CSV of the platform: Excel opens UTF-8 as such with it, and as Latin-1 without.
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="apps-{organisation.slug}-{month}.csv"'},
    )
