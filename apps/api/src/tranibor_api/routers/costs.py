# SPDX-License-Identifier: Apache-2.0
"""Costs: aggregates per day, stage, model, backend, size, CSV export.

The DORA metrics (`getProjectDora`) are the `software-delivery` plugin's since round D of ADR 0181: its
extension serves them (`tranibor_software_delivery.api`)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from sqlalchemy import Date, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.functions import GenericFunction
from tranibor_contracts import StageRole
from tranibor_core import utcnow
from tranibor_core.cross_review import Arm, StageRun, cross_backend_arms, cross_backend_verdict
from tranibor_core.placement import SUBSCRIPTION_KIND
from tranibor_core.tool_ledger import IN_FLIGHT

from ..db.models import (
    AssistantInstallation,
    CodeSession,
    CostLedger,
    Finding,
    Organization,
    PolicyDef,
    Project,
    Run,
    User,
    WorkItem,
)
from ..db.session import in_platform_scope
from ..deps import Db, Me, ProjectCtx
from ..display_currency import DisplayCurrency
from ..display_currency import read as read_display_currency
from ..errors import forbidden, not_found
from ..rbac import Permission
from ..schemas import (
    CostDiscussionsAbout,
    CostFx,
    CostReport,
    CostRow,
    CostTotal,
    CrossBackendArm,
    CrossBackendReport,
    ProjectHealth,
)
from ..schemas.assistant_usage import AssistantUsage, UsageDimension
from ..services import effective_policy, space_automations
from ..services.assistant_usage import assistant_usage
from ..services.definitions import ceiling_of
from ..services.organisations import organisation_by_slug
from ..services.project_health import WEEKS_DEFAULT, WEEKS_MAX, project_health
from ..services.spaces import spaces_only

router = APIRouter(tags=["costs"])

GROUPS: dict[str, Any] = {
    # `kind` separates what a MODEL cost from what a catalogue TOOL cost. Without
    # it, a third-party API bill melted into the cost of the models and was therefore
    # visible nowhere — the one expense of the platform that nobody looked at.
    "kind": CostLedger.kind,
    "stage": CostLedger.stage_role,
    "model": CostLedger.model,
    "backend": CostLedger.backend,
    "size": CostLedger.size,
    "project": CostLedger.project_id,
    # Who spent it (S29-01, S29-02).
    "agent": CostLedger.agent_slug,
    "workflow": CostLedger.workflow_name,
    "work_item": CostLedger.work_item_id,
    # The door a tool call came through (S57-06, ADR 0122 §4): `model`, `script`, `job`. A line that
    # does not say (a model call, a distillation, a tool line booked before S57-06) is `—`.
    "origin": CostLedger.origin,
    # One run (ADR 0141 §1): named by its work item's key and its stage in `_readable_keys`; a line
    # no run spent (a session, a distillation) is `—`.
    "run": CostLedger.run_id,
    # One assistant installation (ADR 0141 §1): its conversations' turns and its tasks, named by the
    # installation's slug in `_readable_keys`; a line no assistant spent is `—`.
    "assistant": CostLedger.installation_id,
    # The person a line belongs to (ADR 0344 §9): a code session's, a conversation turn's. Named by their
    # display name in `_readable_keys`; a line no person spent is `—`.
    "person": CostLedger.user_id,
    # One code session (ADR 0344 §9): named `tool · project · opened_at` in `_readable_keys`.
    "code_session": CostLedger.code_session_id,
}
#: Every grouping, at project and organisation scope alike, and in the CSV.
GROUP_PATTERN = (
    "^(day|stage|model|backend|size|kind|agent|workflow|work_item|project|origin|run|assistant"
    "|person|code_session)$"
)

#: The filters that narrow a report to one agent, one workflow, one work item, one assistant installation
#: (ADR 0141 §1), validated as the contract declares them.
AgentFilter = Annotated[str | None, Query(pattern="^[a-z0-9][a-z0-9-]{0,63}$")]
WorkflowFilter = Annotated[str | None, Query(min_length=1, max_length=64)]
WorkItemFilter = Annotated[str | None, Query(min_length=1, max_length=128)]
AssistantFilter = Annotated[str | None, Query(min_length=1, max_length=64)]
#: Only one kind of line: what models cost, what tools cost (S29-03), what distillations cost (S42-10d), or
#: the lines of runs on a person's own subscription, at 0 and unmeasured (ADR 0264 §7). The contract's enum.
KindFilter = Annotated[str | None, Query(pattern=f"^(model|tool|distill|{SUBSCRIPTION_KIND})$")]


class _utc_day(GenericFunction[date]):  # noqa: N801 - a SQL function, named as `func.date` is
    """The UTC day of a timestamp, whatever zone the database session is in."""

    type = Date()
    inherit_cache = True


@compiles(_utc_day)
def _utc_day_as_stored(element: _utc_day, compiler: SQLCompiler, **kw: Any) -> str:
    """SQLite keeps the UTC wall clock: its `date` is the UTC day."""
    return f"date({compiler.process(element.clauses, **kw)})"


@compiles(_utc_day, "postgresql")
def _utc_day_postgresql(element: _utc_day, compiler: SQLCompiler, **kw: Any) -> str:
    # The zone is written in the statement, not bound: a bound one would make the selected and the grouped
    # expressions two different ones for PostgreSQL.
    return f"date(timezone('UTC', {compiler.process(element.clauses, **kw)}))"


def _default_since() -> datetime:
    return utcnow() - timedelta(days=30)


def _column(group_by: str) -> Any:
    if group_by == "day":
        return _utc_day(CostLedger.ts)
    return GROUPS.get(group_by, CostLedger.project_id)


async def _rows(
    session: Db,
    *,
    where: list[Any],
    column: Any,
    joined: Any = None,
    key: str | None = None,
    subjects: bool = False,
) -> list[CostRow]:
    """The ledger lines of `where`, one row per value of `column` (joined to `joined` when it reads it); with
    `key`, one row of that name for them all (none when there is no line). With `subjects`, a row whose
    discussion lines are all about one project names it (`subject_project`, ADR 0348 §11): for the report of
    a space, read by its owner, never for the organisation's (its administrator reads amounts and counts
    only)."""
    if key is not None:
        column = literal(key)
    query = select(
        column.label("key"),
        func.sum(CostLedger.cost_usd),
        func.sum(CostLedger.cost_eur),
        func.sum(CostLedger.tokens_in),
        func.sum(CostLedger.tokens_out),
        func.sum(CostLedger.tokens_cached),
        func.sum(CostLedger.tokens_cache_write),
        func.sum(CostLedger.tokens_cache_write_1h),
        func.count(CostLedger.id),
        # What an imported demonstration history contributes to the line (ADR 0216): never measured.
        func.sum(case((CostLedger.imported.is_(True), CostLedger.cost_usd), else_=0.0)),
        # The projects the row's discussion lines are about, and its discussion lines about none.
        func.count(func.distinct(CostLedger.subject_project_id)),
        func.min(CostLedger.subject_project_id),
        func.sum(
            case(
                (CostLedger.session_id.is_not(None) & CostLedger.subject_project_id.is_(None), 1),
                else_=0,
            )
        ),
    ).select_from(CostLedger)
    if joined is not None:
        query = query.join(joined, joined.id == CostLedger.project_id)
    query = query.where(*where)
    if key is None:
        query = query.group_by(column).order_by(column)
    rows = [row for row in (await session.execute(query)).all() if row[8]]
    report_rows = [
        CostRow(
            key=str(row[0] if row[0] is not None else "—"),
            cost_usd=round(float(row[1] or 0), 6),
            cost_eur=round(float(row[2] or 0), 6),
            tokens_in=int(row[3] or 0),
            tokens_out=int(row[4] or 0),
            tokens_cached=int(row[5] or 0),
            tokens_cache_write=int(row[6] or 0),
            tokens_cache_write_1h=int(row[7] or 0),
            runs=int(row[8] or 0),
            imported_usd=round(float(row[9] or 0), 6),
            subject_project=str(row[11]) if subjects and row[10] == 1 and not row[12] else None,
        )
        for row in rows
    ]
    if subjects:
        await _subject_slugs(session, report_rows)
    return report_rows


async def _report(
    session: Db,
    *,
    where: list[Any],
    group_by: str,
    budget_usd: float | None = None,
    subjects: bool = False,
) -> CostReport:
    """The lines of `where` summed by `group_by`; `subjects` as `_rows` reads it."""
    rows = await _rows(session, where=where, column=_column(group_by), subjects=subjects)
    return _totalled(group_by, rows, budget_usd)


def _totalled(group_by: str, report_rows: list[CostRow], budget_usd: float | None = None) -> CostReport:
    return CostReport(
        group_by=group_by,
        rows=report_rows,
        total=CostTotal(
            cost_usd=round(sum(r.cost_usd for r in report_rows), 6),
            cost_eur=round(sum(r.cost_eur for r in report_rows), 6),
            budget_usd=budget_usd,
            # The report's tokens, next to its money (ADR 0141 §1): the same rows, summed.
            tokens_in=sum(r.tokens_in for r in report_rows),
            tokens_out=sum(r.tokens_out for r in report_rows),
            tokens_cached=sum(r.tokens_cached for r in report_rows),
            tokens_cache_write=sum(r.tokens_cache_write for r in report_rows),
            tokens_cache_write_1h=sum(r.tokens_cache_write_1h for r in report_rows),
            imported_usd=round(sum(r.imported_usd for r in report_rows), 6),
        ),
    )


async def _subject_slugs(session: Db, rows: list[CostRow]) -> None:
    """A row's subject is named by the project's slug, read in the reader's own scope: a project they can
    no longer read is not named."""
    ids = {row.subject_project for row in rows if row.subject_project}
    if not ids:
        return
    found = (await session.execute(select(Project.id, Project.slug).where(Project.id.in_(ids)))).all()
    slugs = {str(project_id): str(slug) for project_id, slug in found}
    for row in rows:
        if row.subject_project:
            row.subject_project = slugs.get(row.subject_project)


async def _discussions_about(session: Db, project_id: str, where: list[Any]) -> CostDiscussionsAbout:
    """What the discussions about a project cost (ADR 0348 §11): one amount and a count of discussions,
    never a title or a word. Their lines are held in their people's spaces, which the reader of the project
    cannot read: they are summed in the platform scope, and only the sum and the count leave it. A discussion
    is its session, or for a job it started (its Research, ADR 0239) the discussion its task names."""
    discussion = func.coalesce(
        CostLedger.session_id, WorkItem.documents["task"]["conversation_id"].as_string()
    )
    query = (
        select(func.sum(CostLedger.cost_usd), func.count(func.distinct(discussion)))
        .select_from(CostLedger)
        .outerjoin(WorkItem, WorkItem.id == CostLedger.work_item_id)
        .where(CostLedger.subject_project_id == project_id, *where)
    )
    async with in_platform_scope(session):
        spent, count = (await session.execute(query)).one()
    return CostDiscussionsAbout(spent_usd=round(float(spent or 0), 6), count=int(count or 0))


def _period(since: date | None, until: date | None, kind: str | None = None) -> list[Any]:
    """The ledger lines of a period: `since` (default 30 days ago) to `until`, both inclusive UTC days;
    `kind` keeps only what models cost, or only what tools cost (S29-03). A place held under the
    tool-call cap costs nothing and is not a call yet (S57-03): it is left out of the counts."""
    where: list[Any] = [
        # Aware bounds: a naive one is read in the zone of the API's own process.
        CostLedger.ts >= (datetime.combine(since, datetime.min.time(), UTC) if since else _default_since()),
        CostLedger.provider != IN_FLIGHT,
    ]
    if until:
        where.append(CostLedger.ts <= datetime.combine(until, datetime.max.time(), UTC))
    if kind:
        where.append(CostLedger.kind == kind)
    return where


def _narrowed(
    agent: str | None, workflow: str | None, work_item: str | None, assistant: str | None
) -> list[Any]:
    """Only the lines of one agent (its slug), one workflow (its name), one work item (its id), one
    assistant installation (its id), each read from the ledger's own columns (ADR 0141 §1); combined,
    a line must match them all."""
    where: list[Any] = []
    if agent is not None:
        where.append(CostLedger.agent_slug == agent)
    if workflow is not None:
        where.append(CostLedger.workflow_name == workflow)
    if work_item is not None:
        where.append(CostLedger.work_item_id == work_item)
    if assistant is not None:
        where.append(CostLedger.installation_id == assistant)
    return where


async def _readable_keys(session: Db, report: CostReport, org_id: str | None) -> CostReport:
    """A project is named by its slug, a work item by its tracker key, a run by its work item's key and
    its stage (`B-1 · implement`, `B-1 · implement #2` from the second attempt), and an assistant by its
    installation's slug, a person by their display name, a code session by `tool · project · opened_at`, not
    by their identifiers."""
    if report.group_by == "project":
        query = select(Project.id, Project.slug)
        if org_id is not None:
            query = query.where(Project.org_id == org_id)
        names = {str(r[0]): str(r[1]) for r in (await session.execute(query)).all()}
    elif report.group_by == "work_item":
        ids = [r.key for r in report.rows if r.key != "—"]
        rows = (
            await session.execute(select(WorkItem.id, WorkItem.tracker_key).where(WorkItem.id.in_(ids)))
        ).all()
        names = {str(r[0]): str(r[1]) for r in rows}
    elif report.group_by == "run":
        ids = [r.key for r in report.rows if r.key != "—"]
        runs = (
            await session.execute(
                select(Run.id, WorkItem.tracker_key, Run.stage_role, Run.attempt)
                .join(WorkItem, WorkItem.id == Run.work_item_id)
                .where(Run.id.in_(ids))
            )
        ).all()
        names = {
            str(run_id): f"{key} · {stage}" + (f" #{attempt}" if (attempt or 1) > 1 else "")
            for run_id, key, stage, attempt in runs
        }
    elif report.group_by == "assistant":
        ids = [r.key for r in report.rows if r.key != "—"]
        rows = (
            await session.execute(
                select(AssistantInstallation.id, AssistantInstallation.slug).where(
                    AssistantInstallation.id.in_(ids)
                )
            )
        ).all()
        names = {str(r[0]): str(r[1]) for r in rows}
    elif report.group_by == "person":
        ids = [r.key for r in report.rows if r.key != "—"]
        people = (
            await session.execute(select(User.id, User.display_name, User.email).where(User.id.in_(ids)))
        ).all()
        names = {str(i): str(name or email) for i, name, email in people}
    elif report.group_by == "code_session":
        ids = [r.key for r in report.rows if r.key != "—"]
        sessions = (
            await session.execute(
                select(CodeSession.id, CodeSession.tool, Project.slug, CodeSession.opened_at)
                .join(Project, Project.id == CodeSession.project_id)
                .where(CodeSession.id.in_(ids))
            )
        ).all()
        names = {str(i): f"{tool} · {slug} · {opened:%Y-%m-%d %H:%M}" for i, tool, slug, opened in sessions}
    else:
        return report
    for row in report.rows:
        row.key = names.get(row.key, row.key)
    return report


def _show_in(report: CostReport, display: DisplayCurrency) -> None:
    """Say which currency the report is read in and fill `cost_display` (ADR 0214). The USD and EUR
    figures stay as measured; a declared rate only ever produces the extra column, and the report says so."""
    report.currency = display.code
    if display.declared:
        report.fx = CostFx(declared=True, rate=display.rate, set_on=display.set_on)
    lines: list[CostRow | CostTotal] = [*report.rows, report.total]
    for line in lines:
        if display.declared:
            line.cost_display = display.convert(line.cost_usd)
        else:
            line.cost_display = line.cost_usd if display.code == "USD" else line.cost_eur


@router.get("/orgs/{org}/assistant-usage", response_model=AssistantUsage, operation_id="getOrgAssistantUsage")
async def org_assistant_usage(
    org: str,
    session: Db,
    principal: Me,
    by: UsageDimension = "group",
    months: Annotated[int, Query(ge=1, le=12)] = 3,
) -> AssistantUsage:
    """Team totals of the discussions with assistants, per month and per group or project. No person is
    named or ranked, and a figure about fewer than five people is withheld (ADR 0359). `audit:read`."""
    if not principal.can(Permission.AUDIT_READ, org):
        raise forbidden("the usage of the assistants is read by owners and administrators")
    return await assistant_usage(await organisation_by_slug(session, org), by, months)


@router.get("/projects/{id}/costs", response_model=CostReport, operation_id="getProjectCosts")
async def project_costs(  # noqa: PLR0913 - the report's period and filters, as query parameters
    ctx: ProjectCtx,
    session: Db,
    group_by: Annotated[str, Query(pattern=GROUP_PATTERN)] = "day",
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    kind: KindFilter = None,
    agent: AgentFilter = None,
    workflow: WorkflowFilter = None,
    work_item: WorkItemFilter = None,
    assistant: AssistantFilter = None,
) -> CostReport:
    where: list[Any] = [
        CostLedger.project_id == ctx.id,
        *_period(since, until, kind),
        *_narrowed(agent, workflow, work_item, assistant),
    ]
    policy = await effective_policy(session, ctx.id)
    report = await _report(
        session, where=where, group_by=group_by, budget_usd=policy.budgets.daily_project_usd, subjects=True
    )
    report.discussions_about = await _discussions_about(
        session, ctx.id, [*_period(since, until, kind), *_narrowed(agent, workflow, work_item, assistant)]
    )
    organisation = await session.get(Organization, ctx.project.org_id)
    if report.total.budget_usd is not None:
        report.total.budget_set = await _budget_set_by_a_person(session, organisation, [ctx.id])
    _show_in(report, read_display_currency(organisation.settings if organisation is not None else None))
    return await _readable_keys(session, report, None)


@router.get(
    "/orgs/{org}/me/space/costs", response_model=CostReport, operation_id="getMySpaceCosts", tags=["spaces"]
)
async def my_space_costs(
    org: str,
    session: Db,
    principal: Me,
    group_by: Annotated[str, Query(pattern="^(day|automation|assistant)$")] = "day",
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
) -> CostReport:
    """What the caller's own space spent (ADR 0348, S105-07): by day, by row of what runs in their name (its
    `SpaceAutomation.id`; `—` for a line no automation started, a discussion's turn or a launch), or by
    assistant installation (its slug). `total.budget_usd` is the person's monthly cap, null without one."""
    space = await space_automations.space_of(session, principal, org)
    where: list[Any] = [CostLedger.project_id == space.project.id, *_period(since, until)]
    if group_by == "automation":
        report = await _report(session, where=where, group_by="work_item")
        owner = (await space_automations.automations_of(session, space)).runs.owner
        merged: dict[str, CostRow] = {}
        for row in report.rows:
            key = owner.get(row.key, "—")
            into = merged.setdefault(key, CostRow(key=key))
            for name in ("cost_usd", "cost_eur", "imported_usd"):
                setattr(into, name, round(getattr(into, name) + getattr(row, name), 6))
            for name in (
                "tokens_in",
                "tokens_out",
                "tokens_cached",
                "tokens_cache_write",
                "tokens_cache_write_1h",
                "runs",
            ):
                setattr(into, name, getattr(into, name) + getattr(row, name))
        report.group_by = "automation"
        report.rows = [merged[key] for key in sorted(merged)]
    else:
        report = await _report(session, where=where, group_by=group_by, subjects=True)
    report.total.budget_usd = await space_automations.month_cap(session, space)
    _show_in(report, read_display_currency(space.organisation.settings))
    return await _readable_keys(session, report, None)


@router.get("/orgs/{org}/costs", response_model=CostReport, operation_id="getOrgCosts")
async def org_costs(  # noqa: PLR0913 - the report's period and filters, as query parameters
    org: str,
    session: Db,
    principal: Me,
    group_by: Annotated[str, Query(pattern=GROUP_PATTERN)] = "day",
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    kind: KindFilter = None,
    agent: AgentFilter = None,
    workflow: WorkflowFilter = None,
    work_item: WorkItemFilter = None,
    assistant: AssistantFilter = None,
) -> CostReport:
    organization = (
        await session.execute(select(Organization).where(Organization.slug == org))
    ).scalar_one_or_none()
    if organization is None:
        raise not_found("Organisation", org)
    if not principal.can(Permission.PROJECT_READ, org):
        raise forbidden()
    project_ids = (
        (await session.execute(select(Project.id).where(Project.org_id == organization.id))).scalars().all()
    )
    filters = [*_period(since, until, kind), *_narrowed(agent, workflow, work_item, assistant)]
    async with in_platform_scope(session):
        spaces = list(
            (
                await session.execute(
                    select(Project.id).where(Project.org_id == organization.id, spaces_only())
                )
            ).scalars()
        )
    # The organisation's projects' lines, and its own (a distillation of a base with no owning
    # project, ADR 0092): the lines with no project are only ever visible here. A member's space is not one
    # of its projects: its lines come below, as one line.
    teams = [pid for pid in project_ids if pid not in set(spaces)]
    where: list[Any] = [
        or_(CostLedger.project_id.in_(teams or [""]), CostLedger.org_id == organization.id),
        or_(CostLedger.project_id.is_(None), CostLedger.project_id.not_in(spaces or [""])),
        *filters,
    ]
    rows = await _rows(session, where=where, column=_column(group_by))
    if spaces:
        rows = _merged(rows, await _spaces_rows(session, spaces, group_by, filters), by_day=group_by == "day")
    report = _totalled(group_by, rows)
    _show_in(report, read_display_currency(organization.settings))
    # The organisation's daily budget: what its projects may spend a day, summed (S29-03). A space is bounded
    # by its person's monthly cap, not by a daily budget of the organisation's (ADR 0348 §6).
    daily = [(await effective_policy(session, pid)).budgets.daily_project_usd for pid in teams]
    budgets = [b for b in daily if b is not None]
    report.total.budget_usd = round(sum(budgets), 6) if budgets else None
    if budgets:
        report.total.budget_set = await _budget_set_by_a_person(session, organization, teams)
    return await _readable_keys(session, report, organization.id)


#: The groupings that would name what is in a member's space (a work item, a run, a code session) or the space
#: itself, which names its owner: every space's lines are one *Spaces* line there (ADR 0348 §7).
SPACES_AS_ONE = frozenset({"project", "work_item", "run", "code_session"})
#: The key of that line; a project slug is lower case, so it is never a project's name.
SPACES = "Spaces"
TOKEN_COUNTS = ("tokens_in", "tokens_out", "tokens_cached", "tokens_cache_write", "tokens_cache_write_1h")


async def _spaces_rows(session: Db, spaces: list[str], group_by: str, filters: list[Any]) -> list[CostRow]:
    """The organisation's spaces' lines, read in the platform scope (row-level security shows a space to its
    owner only, ADR 0134) and reduced to sums (ADR 0348 §7): one *Spaces* line where the grouping would name
    a space or what is in it, the space's owner per person (an automation's line has no person of its own),
    and the report's own grouping otherwise (a day, a model, an assistant)."""
    where = [CostLedger.project_id.in_(spaces), *filters]
    async with in_platform_scope(session):
        if group_by in SPACES_AS_ONE:
            return await _rows(session, where=where, column=None, key=SPACES)
        if group_by == "person":
            return await _rows(session, where=where, column=Project.owner_user_id, joined=Project)
        return await _rows(session, where=where, column=_column(group_by))


def _merged(rows: list[CostRow], more: list[CostRow], *, by_day: bool) -> list[CostRow]:
    """`more` added to `rows`, line by line where their keys meet (a person who spent in a team project and in
    their space is one line)."""
    lines = {row.key: row for row in rows}
    for row in more:
        line = lines.get(row.key)
        if line is None:
            lines[row.key] = row
            continue
        line.cost_usd = round(line.cost_usd + row.cost_usd, 6)
        line.cost_eur = round(line.cost_eur + row.cost_eur, 6)
        line.imported_usd = round(line.imported_usd + row.imported_usd, 6)
        for count in (
            "tokens_in",
            "tokens_out",
            "tokens_cached",
            "tokens_cache_write",
            "tokens_cache_write_1h",
        ):
            setattr(line, count, getattr(line, count) + getattr(row, count))
        line.runs += row.runs
    merged = list(lines.values())
    return sorted(merged, key=lambda row: row.key) if by_day else merged


async def _budget_set_by_a_person(
    session: AsyncSession, organisation: Organization | None, project_ids: list[str]
) -> bool:
    """Whether a person set the daily budget (#2400): the organisation's ceiling sets a daily cap per
    project, or a project's active policy is a version after the first. `ensure_defaults` writes version 1
    from the template or preset; only `PUT /projects/{id}/policy`, a person's, publishes the next ones."""
    ceiling = ceiling_of(organisation)
    if ceiling is not None and ceiling.budgets.daily_project_usd is not None:
        return True
    if not project_ids:
        return False
    edited = await session.scalar(
        select(func.count())
        .select_from(PolicyDef)
        .where(PolicyDef.project_id.in_(project_ids), PolicyDef.is_active.is_(True), PolicyDef.version > 1)
    )
    return bool(edited)


@router.get(
    "/projects/{id}/costs.csv",
    operation_id="exportProjectCostsCsv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "Cost report as CSV"}},
)
async def project_costs_csv(  # noqa: PLR0913 - the report's period and filters, as query parameters
    ctx: ProjectCtx,
    session: Db,
    group_by: Annotated[str, Query(pattern=GROUP_PATTERN)] = "day",
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    kind: KindFilter = None,
    agent: AgentFilter = None,
    workflow: WorkflowFilter = None,
    work_item: WorkItemFilter = None,
    assistant: AssistantFilter = None,
) -> Response:
    """The same report, as CSV: something to paste into a spreadsheet or an invoice."""
    report = await project_costs(
        ctx,
        session,
        group_by=group_by,
        since=since,
        until=until,
        kind=kind,
        agent=agent,
        workflow=workflow,
        work_item=work_item,
        assistant=assistant,
    )
    return _csv_response(report, f"costs-{ctx.slug}-{group_by}-{utcnow():%Y%m%d}.csv")


@router.get(
    "/orgs/{org}/costs.csv",
    operation_id="exportOrgCostsCsv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "Organisation cost report as CSV"}},
)
async def org_costs_csv(  # noqa: PLR0913 - the report's period and filters, as query parameters
    org: str,
    session: Db,
    principal: Me,
    group_by: Annotated[str, Query(pattern=GROUP_PATTERN)] = "day",
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    kind: KindFilter = None,
    agent: AgentFilter = None,
    workflow: WorkflowFilter = None,
    work_item: WorkItemFilter = None,
    assistant: AssistantFilter = None,
) -> Response:
    """The organisation's report, in the grouping the screen shows."""
    report = await org_costs(
        org,
        session,
        principal,
        group_by=group_by,
        since=since,
        until=until,
        kind=kind,
        agent=agent,
        workflow=workflow,
        work_item=work_item,
        assistant=assistant,
    )
    return _csv_response(report, f"costs-{org}-{group_by}-{utcnow():%Y%m%d}.csv")


def _csv_response(report: CostReport, filename: str) -> Response:
    group_by = report.group_by
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        [
            group_by,
            "cost_usd",
            "cost_eur",
            "tokens_in",
            "tokens_out",
            "tokens_cached",
            "runs",
            "tokens_cache_write",
            # What a demonstration history import put in the line (ADR 0216): in `cost_usd`, never measured.
            # After the columns that were there, before the optional converted one, which stays last.
            "imported_usd",
            *([f"cost_{report.currency.lower()}"] if report.fx.declared else []),
        ]
    )
    for row in report.rows:
        writer.writerow(
            [
                row.key,
                f"{row.cost_usd:.6f}",
                f"{row.cost_eur:.6f}",
                row.tokens_in,
                row.tokens_out,
                row.tokens_cached,
                row.runs,
                row.tokens_cache_write,
                f"{row.imported_usd:.6f}",
                *([f"{row.cost_display:.6f}"] if report.fx.declared else []),
            ]
        )
    writer.writerow([])
    total = report.total
    writer.writerow(
        [
            "total",
            f"{total.cost_usd:.6f}",
            f"{total.cost_eur:.6f}",
            total.tokens_in,
            total.tokens_out,
            total.tokens_cached,
            "",  # a total has no runs cell: the write column keeps its position
            total.tokens_cache_write,
            f"{total.imported_usd:.6f}",
            *([f"{total.cost_display:.6f}"] if report.fx.declared else []),
        ]
    )
    if report.fx.declared:
        # Said in the file itself, so a figure pasted into a spreadsheet keeps its provenance (ADR 0214).
        writer.writerow(["declared_rate", f"1 USD = {report.fx.rate} {report.currency}", report.fx.set_on])
        writer.writerow(
            [
                "note",
                f"cost_{report.currency.lower()} is cost_usd (as measured) converted at the rate the "
                "organisation declared; the USD figures are the ledger's",
            ]
        )
    if total.budget_usd is not None:
        writer.writerow(["daily_budget_usd", f"{total.budget_usd:.2f}"])
    return Response(
        # French-speaking Excel reads the semicolon; the BOM keeps it from breaking the accents.
        content="﻿" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ───────────────────── cross review: does multi-backend pay off? ─────────────────────


@router.get(
    "/projects/{id}/metrics/cross-backend",
    response_model=CrossBackendReport,
    operation_id="getProjectCrossBackend",
)
async def project_cross_backend(
    ctx: ProjectCtx,
    session: Db,
    since: Annotated[date | None, Query()] = None,
) -> CrossBackendReport:
    """Compare the reviews made by another backend with those made by the same one (S13-03).

    "A reviewer that is not the implementer" is a policy; knowing whether it is worth anything takes
    a measure. Per arm, it counts the reviews that found something: a finding filed, or a result
    other than `done`. What counts as a cross review, who the implementer was when the review was
    made and the verdict are defined once in `tranibor_core.cross_review`, the same definitions the
    orchestrator's reviewer swap uses.
    """
    start = datetime.combine(since, datetime.min.time(), tzinfo=UTC) if since else _default_since()
    reviews = (
        (
            await session.execute(
                select(
                    Run.id, Run.work_item_id, Run.stage_role, Run.backend, Run.created_at, Run.result
                ).where(
                    Run.project_id == ctx.id,
                    Run.stage_role == str(StageRole.REVIEW),
                    Run.created_at >= start,
                )
            )
        )
        .tuples()
        .all()
    )
    # Every implement run, not only those since `start`: a review at the start of the window
    # compares with the implementer who came before it.
    implements = (
        (
            await session.execute(
                select(Run.id, Run.work_item_id, Run.stage_role, Run.backend, Run.created_at).where(
                    Run.project_id == ctx.id,
                    Run.stage_role == str(StageRole.IMPLEMENT),
                    Run.backend.is_not(None),
                )
            )
        )
        .tuples()
        .all()
    )
    with_findings = set(
        (
            await session.execute(
                select(Finding.origin_run_id).where(
                    Finding.project_id == ctx.id, Finding.origin_run_id.is_not(None)
                )
            )
        )
        .scalars()
        .all()
    )

    stage_runs = [
        StageRun(
            run_id=run_id,
            work_item_id=str(work_item_id),
            role=role,
            backend=backend,
            created_at=created_at,
            caught=run_id in with_findings or (result or {}).get("status") not in {None, "done"},
        )
        for run_id, work_item_id, role, backend, created_at, result in reviews
    ]
    stage_runs += [
        StageRun(
            run_id=run_id, work_item_id=str(work_item_id), role=role, backend=backend, created_at=created_at
        )
        for run_id, work_item_id, role, backend, created_at in implements
    ]
    same, other = cross_backend_arms(stage_runs)

    def to_arm(arm: Arm) -> CrossBackendArm:
        return CrossBackendArm(
            reviews=arm.reviews,
            caught=arm.caught,
            catch_rate=arm.catch_rate,
            backends=sorted(arm.backends),
        )

    policy = await effective_policy(session, ctx.id)
    verdict, detail = cross_backend_verdict(same, other)
    return CrossBackendReport(
        since=start,
        cross_backend_required=policy.review.cross_backend,
        same_backend=to_arm(same),
        other_backend=to_arm(other),
        verdict=verdict,
        detail=detail,
    )


# ───────────────────── a project's health, week by week (ADR 0347) ─────────────────────


@router.get("/projects/{id}/metrics/health", response_model=ProjectHealth, operation_id="getProjectHealth")
async def get_project_health(
    ctx: ProjectCtx,
    session: Db,
    weeks: Annotated[int, Query(ge=1, le=WEEKS_MAX)] = WEEKS_DEFAULT,
) -> ProjectHealth:
    """Where the project's work comes from, how it ends, what it costs and who carries its decisions, per ISO
    week over the last `weeks` (ADR 0347). Read under the project's read permission; a work item the caller
    may not read (ADR 0114) is counted in nothing, and `withheld` says how many."""
    return await project_health(session, ctx.project, ctx.principal, org_slug=ctx.org_slug, weeks=weeks)
