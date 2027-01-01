# SPDX-License-Identifier: Apache-2.0
"""Budget thresholds, and the inbox items they raise (S29-04).

`crossed(spent, budget, ratios)` is the one place that says which thresholds a spend has crossed:
S27-09 (alerts at 50/80/100 % to Slack) should call it rather than redo the comparison, so the
inbox and Slack never disagree on what "80 %" means.

`check_after_spend` runs after a cost is written. For the run's project (its daily budget, in the
policy) and the run's agent (its daily budget, in its version), it raises ONE alert per threshold
and day: the unique key `(org, scope, subject, period, day, threshold)` is the idempotence.

An assistant's installation has one cap for the whole organisation's month (`per_installation_month_usd`),
which stops every discussion and scheduled task once spent. It alerts at 50, 80 and 100 % of the cap in
force (manifest and overrides), with the installation's total alone: no person is named nor counted.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from functools import partial
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.policy import Budgets
from tranibor_core import notice_events, utcnow

from ..audit import record
from ..db.models import (
    Agent,
    AgentVersion,
    AssistantInstallation,
    BudgetAlert,
    CostLedger,
    Organization,
    Project,
    Run,
    WorkItem,
)
from ..db.session import after_commit, session_scope
from ..schemas import AgentSpec
from ..tenant_host import org_base_url
from . import place_notices
from .agent_releases import production_spec_of
from .agents import spend_this_month, spend_today
from .assistant_access import caps_of, month_spend
from .budgets import DEFAULT_FLOOR_USD
from .confidential import unfiltered

#: The thresholds, in the order they are crossed: the policy's `alert_at_ratio` (0.8 by default), then
#: the budget itself.
FULL = 1.0
#: An agent's monthly cap alerts at half, at 80 %, and at the cap (S27-09), and so does an assistant's.
MONTH_RATIOS = (0.5, 0.8, FULL)


def thresholds(alert_at_ratio: float | None) -> tuple[float, ...]:
    ratios = {FULL}
    if alert_at_ratio and 0 < alert_at_ratio < FULL:
        ratios.add(alert_at_ratio)
    return tuple(sorted(ratios))


def crossed(spent: float, budget: float | None, ratios: tuple[float, ...]) -> list[int]:
    """The thresholds (in percent) that `spent` has reached on `budget`, lowest first. No budget, or
    a budget of zero, crosses nothing: there is nothing to be at 80 % of."""
    if not budget or budget <= 0:
        return []
    return [round(ratio * 100) for ratio in ratios if spent >= ratio * budget]


async def _raise(  # noqa: PLR0913 - one alert is these nine facts
    session: AsyncSession,
    *,
    org_id: str,
    scope: str,
    subject: str,
    day: str,
    percent: int,
    spent: float,
    budget: float,
    period: str = "day",
) -> BudgetAlert | None:
    """The alert for this threshold and day, once. `None` when it already exists."""
    existing = await session.execute(
        select(BudgetAlert.id).where(
            BudgetAlert.org_id == org_id,
            BudgetAlert.scope == scope,
            BudgetAlert.subject == subject,
            BudgetAlert.period == period,
            BudgetAlert.period_key == day,
            BudgetAlert.threshold == percent,
        )
    )
    if existing.first() is not None:
        return None
    alert = BudgetAlert(
        org_id=org_id,
        scope=scope,
        subject=subject,
        period=period,
        period_key=day,
        threshold=percent,
        spent_usd=round(spent, 6),
        budget_usd=round(budget, 6),
        status="open",
    )
    try:
        async with session.begin_nested():
            session.add(alert)
            await session.flush()
    except IntegrityError:
        return None  # a concurrent writer raised it first
    return alert


async def check_after_spend(session: AsyncSession, run_id: str | None) -> list[BudgetAlert]:
    """Raises the alerts a run's spend has just made due; the new ones are returned. Whoever's request booked
    it, every project counts: an agent's cap is the organisation's."""
    async with unfiltered(session):
        return await _check_after_spend(session, run_id)


async def _check_after_spend(session: AsyncSession, run_id: str | None) -> list[BudgetAlert]:
    from .definitions import active_policy, policy_model

    run = await session.get(Run, run_id) if run_id else None
    project = await session.get(Project, run.project_id) if run else None
    if run is None or project is None:
        return []
    await session.flush()  # the cost just recorded is part of the sum
    # A task's run spends on its assistant's installation too.
    item = await session.get(WorkItem, run.work_item_id) if run.work_item_id else None
    task = (item.documents or {}).get("task") if item is not None else None
    if isinstance(task, dict) and (installation := task.get("installation_id")):
        watch_installation_month(session, str(installation))
    day = utcnow().date().isoformat()
    policy = policy_model(await active_policy(session, project.id)).budgets
    raised = await _check_project_day(session, project, policy)

    if run.agent_slug:
        # The revision the run used — not the latest: once testing and production differ, the latest
        # is the revision nobody may be running (ADR 0071). Production for a run that recorded none.
        spec_row: Any = None
        if run.agent_version is not None:
            spec_row = (
                await session.execute(
                    select(AgentVersion.spec)
                    .join(Agent, Agent.id == AgentVersion.agent_id)
                    .where(
                        Agent.org_id == project.org_id,
                        Agent.slug == run.agent_slug,
                        AgentVersion.version == run.agent_version,
                    )
                )
            ).scalar_one_or_none()
        if spec_row is None:
            spec_row = await production_spec_of(session, project.org_id, run.agent_slug)
        budget = AgentSpec.model_validate(spec_row or {}).budget.daily_usd
        spent_agent = await spend_today(session, project.org_id, run.agent_slug)
        for percent in crossed(spent_agent, budget, thresholds(policy.alert_at_ratio)):
            alert = await _raise(
                session,
                org_id=project.org_id,
                scope="agent",
                subject=run.agent_slug,
                day=day,
                percent=percent,
                spent=spent_agent,
                budget=float(budget or 0),
            )
            if alert is not None:
                raised.append(alert)
        raised += await _check_agent_month(session, project.org_id, run.agent_slug, spec_row)
    return raised


async def _check_project_day(session: AsyncSession, project: Project, policy: Budgets) -> list[BudgetAlert]:
    midnight = datetime.combine(utcnow().date(), time.min, tzinfo=UTC)
    day = utcnow().date().isoformat()
    raised: list[BudgetAlert] = []
    spent_project = float(
        (
            await session.execute(
                select(func.coalesce(func.sum(CostLedger.cost_usd), 0.0)).where(
                    CostLedger.project_id == project.id,
                    CostLedger.ts >= midnight,
                    CostLedger.imported.is_(False),
                )
            )
        ).scalar_one()
    )
    for percent in crossed(spent_project, policy.daily_project_usd, thresholds(policy.alert_at_ratio)):
        alert = await _raise(
            session,
            org_id=project.org_id,
            scope="project",
            subject=project.slug,
            day=day,
            percent=percent,
            spent=spent_project,
            budget=float(policy.daily_project_usd or 0),
        )
        if alert is not None:
            raised.append(alert)
    return raised


async def check_project_day(session: AsyncSession, project: Project) -> list[BudgetAlert]:
    """The alerts of the project's day, for a spend that no run made (a dictated note, S112-33): it reads
    and writes this project's rows only, so it holds in a session limited to the project."""
    from .definitions import active_policy, policy_model

    await session.flush()
    policy = policy_model(await active_policy(session, project.id)).budgets
    return await _check_project_day(session, project, policy)


def watch_installation_month(session: AsyncSession, installation_id: str | None) -> None:
    """Call it where a ledger line that costs something names an installation. The check runs once the line
    is committed, in a session of its own: the month is every person's, whose lines the session of the one
    who spends cannot read, and the line just written is not seen from another before its commit."""
    if installation_id:
        after_commit(session, partial(check_installation_month, installation_id))


async def check_installation_month(installation_id: str) -> list[BudgetAlert]:
    """The installation's monthly cap: an alert at 50, 80 and 100 %, once each per month, in the inbox of
    those who manage the assistant and to the organisation's own destinations. The new ones are returned."""
    from .assistants import manifest

    async with session_scope(orgs="*") as session:
        row = await session.get(AssistantInstallation, installation_id)
        if row is None:
            return []
        cap = caps_of(await manifest(session, row), row).get("per_installation_month_usd")
        if not cap:
            return []
        spent = await month_spend(session, row.id)
        reached = crossed(spent, cap, MONTH_RATIOS)
        # Less than the smallest key left: the next turn is refused, the cap is reached.
        if cap - spent < DEFAULT_FLOOR_USD and round(FULL * 100) not in reached:
            reached.append(round(FULL * 100))
        month = utcnow().strftime("%Y-%m")
        raised: list[BudgetAlert] = []
        for percent in reached:
            alert = await _raise(
                session,
                org_id=row.org_id,
                scope="installation",
                subject=row.slug,
                day=month,
                percent=percent,
                spent=spent,
                budget=cap,
                period="month",
            )
            if alert is not None:
                raised.append(alert)
        if raised:
            await _tell_of_installation(session, row, raised)
        return raised


async def _tell_of_installation(
    session: AsyncSession, row: AssistantInstallation, alerts: list[BudgetAlert]
) -> None:
    organisation = await session.get(Organization, row.org_id)
    if organisation is None:
        return
    url = f"{await org_base_url(organisation.slug)}/assistants/manage/{row.slug}"
    for alert in alerts:
        full = alert.threshold >= 100
        if await place_notices.tell_organisation(
            session,
            organisation,
            notice_events.ASSISTANT_BUDGET,
            alert.id,
            title=(
                f"Assistant {row.slug}: monthly budget {alert.threshold} % "
                f"({alert.spent_usd:.2f} / {alert.budget_usd:.2f} $)"
            ),
            line=(
                "Its discussions and scheduled tasks are refused until next month or a higher cap."
                if full
                else "Nothing is stopped yet. At 100 % its discussions and scheduled tasks stop."
            ),
            url=url,
            severity="error" if full else "warning",
        ):
            alert.notified_at = utcnow()


async def _check_agent_month(
    session: AsyncSession, org_id: str, slug: str, spec_row: Any
) -> list[BudgetAlert]:
    """The agent's monthly cap: an alert at 50, 80 and 100 %, once each per month. At 100 % the
    agent is suspended: its next runs are refused, until a person lifts the suspension (and, for the
    rest of the month, raises the cap)."""
    cap = AgentSpec.model_validate(spec_row or {}).budget.monthly_usd
    if not cap:
        return []
    spent = await spend_this_month(session, org_id, slug)
    month = utcnow().strftime("%Y-%m")
    raised: list[BudgetAlert] = []
    reached = crossed(spent, cap, MONTH_RATIOS)
    for percent in reached:
        alert = await _raise(
            session,
            org_id=org_id,
            scope="agent",
            subject=slug,
            day=month,
            percent=percent,
            spent=spent,
            budget=float(cap),
            period="month",
        )
        if alert is not None:
            raised.append(alert)
    if 100 in reached:
        await suspend_for_budget(session, org_id, slug, spent=spent, cap=float(cap))
    return raised


async def suspend_for_budget(
    session: AsyncSession, org_id: str, slug: str, *, spent: float, cap: float
) -> bool:
    """The hard stop: the agent is `suspended`, and the audit log says why. `False` when it already
    was (or is revoked): nothing to do twice."""
    agent = (
        await session.execute(select(Agent).where(Agent.org_id == org_id, Agent.slug == slug))
    ).scalar_one_or_none()
    if agent is None or agent.status != "active":
        return False
    agent.status = "suspended"
    await record(
        session,
        None,
        "agent.budget_suspend",
        org_id=org_id,
        target_type="agent",
        target_id=agent.id,
        spent_usd=round(spent, 6),
        monthly_usd=cap,
    )
    # Its responsible person learns it (ADR 0252 §1).
    from .agent_social import notify

    await notify(
        session, agent, "suspended", None, reason="budget", spent_usd=round(spent, 6), monthly_usd=cap
    )
    return True


async def unsent_month_alerts(session: AsyncSession, org_id: str) -> list[BudgetAlert]:
    """The monthly agent alerts that have not reached Slack yet, oldest first."""
    rows = await session.execute(
        select(BudgetAlert)
        .where(
            BudgetAlert.org_id == org_id,
            BudgetAlert.scope == "agent",
            BudgetAlert.period == "month",
            BudgetAlert.notified_at.is_(None),
        )
        .order_by(BudgetAlert.threshold)
    )
    return list(rows.scalars())


__all__ = [
    "check_after_spend",
    "check_installation_month",
    "check_project_day",
    "crossed",
    "suspend_for_budget",
    "thresholds",
    "unsent_month_alerts",
    "watch_installation_month",
]
