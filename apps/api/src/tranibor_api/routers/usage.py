# SPDX-License-Identifier: Apache-2.0
"""How much an organisation uses the platform, month by month (ADR 0383): people active, agents at the same
instant, their hours, the work that ended and the model spend. For its administrators; the platform's
administrator reads every organisation. Counts only: no answer here names a person."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response
from tranibor_contracts import Role
from tranibor_core import utcnow

from ..db.session import in_platform_scope
from ..deps import Db, Me, require_platform_admin
from ..errors import forbidden
from ..schemas.usage import PlatformUsage, UsageMonth, UsageReport
from ..services.confidential import unfiltered
from ..services.organisations import organisation_by_slug
from ..services.project_health import CANCELLED, DECLINED, DELIVERED, ORIGINS
from ..services.usage_activity import DOORS
from ..services.usage_months import MONTHS_DEFAULT, MONTHS_MAX, organisation_usage, platform_usage

router = APIRouter()

Months = Annotated[int, Query(ge=1, le=MONTHS_MAX)]
ENDINGS = (DELIVERED, DECLINED, CANCELLED)


@router.get("/orgs/{org}/usage", tags=["costs"], response_model=UsageReport, operation_id="getOrgUsage")
async def get_org_usage(org: str, session: Db, principal: Me, months: Months = MONTHS_DEFAULT) -> UsageReport:
    if principal.org_roles.get(org) != Role.ORG_ADMIN:
        raise forbidden(f"reading the usage of {org} takes being its org_admin")
    organisation = await organisation_by_slug(session, org)
    # The platform's scope: what happens in the members' personal spaces is counted, which no organisation's
    # reader sees (ADR 0348 §4). Only counts leave it.
    # Unfiltered: a confidential project is counted here as it is when the month is closed (ADR 0372 §3).
    async with in_platform_scope(session), unfiltered(session):
        return await organisation_usage(session, organisation, months)


@router.get("/orgs/{org}/usage.csv", tags=["costs"], operation_id="exportOrgUsageCsv")
async def export_org_usage(org: str, session: Db, principal: Me, months: Months = MONTHS_DEFAULT) -> Response:
    report = await get_org_usage(org, session, principal, months)
    return _csv_response([report], f"usage-{report.org}-{utcnow():%Y%m%d}.csv", with_organisation=False)


@router.get("/platform/usage", tags=["admin"], response_model=PlatformUsage, operation_id="getPlatformUsage")
async def get_platform_usage(session: Db, principal: Me, months: Months = MONTHS_DEFAULT) -> PlatformUsage:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session), unfiltered(session):
        return await platform_usage(session, months)


@router.get("/platform/usage.csv", tags=["admin"], operation_id="exportPlatformUsageCsv")
async def export_platform_usage(session: Db, principal: Me, months: Months = MONTHS_DEFAULT) -> Response:
    report = await get_platform_usage(session, principal, months)
    return _csv_response(
        report.organisations, f"usage-platform-{utcnow():%Y%m%d}.csv", with_organisation=True
    )


def _instant(moment: datetime | None) -> str:
    return moment.isoformat() if moment is not None else ""


def _cells(month: UsageMonth) -> list[object]:
    """One month's cells, in the header's order; a month without figures has empty ones, never 0."""
    head: list[object] = [month.month, month.state, str(month.people_partial).lower()]
    figures = month.figures
    if figures is None:
        return [*head, *[""] * (6 + len(DOORS) + len(ENDINGS) * len(ORIGINS))]
    return [
        *head,
        figures.active_people,
        *(getattr(figures.active_by_door, door) for door in DOORS),
        figures.peak_agents,
        _instant(figures.peak_agents_at),
        f"{figures.agent_hours:.2f}",
        figures.resumed_runs,
        *(getattr(getattr(figures.work, ending), origin) for ending in ENDINGS for origin in ORIGINS),
        f"{figures.spend_usd:.4f}",
    ]


def _csv_response(reports: Iterable[UsageReport], filename: str, *, with_organisation: bool) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        [
            *(["organisation"] if with_organisation else []),
            "month",
            "state",
            "people_partial",
            "active_people",
            *(f"active_{door}" for door in DOORS),
            "peak_agents",
            "peak_agents_at",
            "agent_hours",
            "resumed_runs",
            *(f"{ending}_{origin}" for ending in ENDINGS for origin in ORIGINS),
            "spend_usd",
        ]
    )
    for report in reports:
        for month in report.months:
            writer.writerow([*([report.org] if with_organisation else []), *_cells(month)])
    # The BOM, as every CSV of the platform: Excel opens UTF-8 as such with it, and as Latin-1 without.
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
