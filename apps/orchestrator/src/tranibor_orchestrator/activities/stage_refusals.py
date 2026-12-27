# SPDX-License-Identifier: Apache-2.0
"""The refusals that stop a stage before it starts: model guard, admission, budgets and caps.

Helpers of `stage`, which re-exports them; none of them is a Temporal activity.
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import select
from tranibor_api.db.models import CostLedger, Event, Organization, Run
from tranibor_api.services import persist_event, space_policy
from tranibor_api.services.agents import spend_this_month, spend_today
from tranibor_contracts import (
    Budget,
    EventType,
    StageResult,
)
from tranibor_contracts.enums import RunCredential
from tranibor_core.effort import BUDGET_FACTORS

from ..config import get_settings
from .plan import StagePlan
from .stage_retry_reserve import RESERVE_REASON, RetryReserve, stopped_with_green_evidence

logger = structlog.get_logger("choregos.stage")


def _require_llm_guard(bundle: Any) -> None:
    """A policy that masks secrets on the LLM path needs a gateway that can (ADR 0084): refused
    before the budget is reserved, and escalated like a model the project cannot use — the
    configuration, not the run, has to change."""
    from temporalio.exceptions import ApplicationError
    from tranibor_adapters.base import llm_guard_plan

    mask, refusal = llm_guard_plan(bundle.policy.sandbox, bundle.adapters.gateway)
    if mask and refusal is not None:
        raise ApplicationError(refusal, type="ModelResolutionError", non_retryable=True)


async def _admettre(
    bundle: Any,
    item: Any,
    run_id: str,
    plan: StagePlan,
    backend: str,
    budget_usd: float,
    *,
    credential: str = RunCredential.GATEWAY.value,
) -> None:
    """The admissions declared by the extensions (`tranibor_core.admission`), before any key. A run on its
    work owner's own subscription is told as such (`credential`), with nothing reserved (ADR 0264 §3).

    A refusal stops the step WITHOUT a retry, like the guard against injection: retrying would
    change nothing as long as the rule holds, and the work item is marked dead with the reason,
    which a human reads.
    """
    from temporalio.exceptions import ApplicationError
    from tranibor_core.admission import AdmissionRefused, RunRequest, check

    admission_request = RunRequest(
        org=bundle.org_slug,
        project=bundle.slug,
        work_item=item.tracker_key,
        run_id=run_id,
        role=plan.role,
        backend=backend,
        budget_usd=budget_usd,
        credential=credential,
    )
    try:
        await check(admission_request)
    except AdmissionRefused as refusal:
        raise ApplicationError(
            f"run refused before it started — {refusal}", type="admission_refused", non_retryable=True
        ) from refusal


def _key_budget(budget: Budget, reserved_usd: float, *, remote: bool) -> Budget:
    """What the reservation row holds: the run's budget, or a remote agent's declared cost."""
    if not remote:
        return budget
    return Budget.model_construct(
        usd=reserved_usd, max_turns=budget.max_turns, max_minutes=budget.max_minutes
    )


async def _reservation(
    session: Any,
    bundle: Any,
    item: Any,
    run_id: str,
    agent: Any,
    stage_usd: float,
    *,
    trial: bool = False,
    owed: RetryReserve | None = None,
) -> Any:
    """What this run may spend (ADR 0047): the smallest of what is left under the stage budget, the
    agent's run, day and month budgets, the ticket budget, the project's day budget and the
    organisation's month budget. What is left under a scope is its cap, minus the ledger, minus the
    keys still open at that scope (S27-11). A trial has no day or month budget: its runs belong to
    no agent, so no spend is counted against one (S32-03).

    Serialized per scope: the scopes this stage reserves from are locked until the transaction ends
    (`lock_budget_scopes`), so a second stage reads the first one's reservation instead of the same
    remainder.

    `owed`: the reserve of a retry after a guard stop on green evidence (ADR 0287). The work item's remainder
    is read, `owed` is told it and what the budget lacks, and the ticket's cap is raised by that, here, so the
    decision is taken on the same figures as the reservation: nothing is written."""
    from tranibor_api.services.budgets import (
        lock_budget_scopes,
        open_reservations,
        org_spent_since,
        project_spent_since,
        reserve,
        start_of_day,
        start_of_month,
        ticket_budget,
        ticket_spent,
    )
    from tranibor_api.services.definitions import ceiling_of

    engine = bundle.engine
    org_id = bundle.project.org_id
    org_cap = None
    if (ceiling := ceiling_of(await session.get(Organization, org_id))) is not None:
        org_cap = ceiling.budgets.monthly_org_usd
    agent_slug = agent.agent.slug if agent is not None and not trial else None
    agent_capped = (
        agent is not None
        and not trial
        and (agent.spec.budget.daily_usd is not None or agent.spec.budget.monthly_usd is not None)
    )
    scopes = [f"ticket:{item.id}"]
    if engine.daily_budget() is not None:
        scopes.append(f"project:{bundle.project.id}")
    if org_cap is not None:
        scopes.append(f"org:{org_id}")
    if agent_capped:
        scopes.append(f"agent:{org_id}:{agent_slug}")
    await lock_budget_scopes(session, scopes)

    left: dict[str, float | None] = {"stage": stage_usd}
    if agent is not None:
        left["agent_run"] = agent.spec.budget.run_usd
        if agent.spec.budget.daily_usd is not None and not trial:
            spent = await spend_today(session, org_id, agent.agent.slug)
            held = await open_reservations(
                session, org_id=org_id, agent_slug=agent.agent.slug, exclude_run=run_id
            )
            left["agent_day"] = agent.spec.budget.daily_usd - spent - held
        if agent.spec.budget.monthly_usd is not None and not trial:
            # The monthly cap is a reservation too (S27-09): a run cannot spend past it, nor can
            # the agent's runs in flight, each of which may still spend its key's cap (S27-11).
            month = await spend_this_month(session, org_id, agent.agent.slug)
            held = await open_reservations(
                session, org_id=org_id, agent_slug=agent.agent.slug, exclude_run=run_id
            )
            left["agent_month"] = agent.spec.budget.monthly_usd - month - held
    ticket_left = (
        ticket_budget(engine, item)
        - await ticket_spent(session, item.id, item.recurred_at)
        - await open_reservations(session, work_item_id=item.id, exclude_run=run_id)
    )
    if owed is not None:
        owed.left_usd = round(ticket_left, 6)
        owed.top_up_usd = round(max(0.0, owed.reserve_usd - max(ticket_left, 0.0)), 6)
        ticket_left += owed.top_up_usd
    left["ticket"] = ticket_left
    if (day := engine.daily_budget()) is not None:
        left["project_day"] = (
            day
            - await project_spent_since(session, bundle.project.id, start_of_day())
            - await open_reservations(session, project_id=bundle.project.id, exclude_run=run_id)
        )
    if org_cap is not None:
        left["org_month"] = (
            org_cap
            - await org_spent_since(session, org_id, start_of_month())
            - await open_reservations(session, org_id=org_id, exclude_run=run_id)
        )
    # A member's space (ADR 0348 §6): the person's month across the space, and the cap of one run. A person
    # outside the organisation's audience reserves nothing, and `_refuse_on_budget` says why.

    rungs, refusal = await space_policy.spend_rungs(
        session, bundle.project, work_item_id=item.id, since=item.recurred_at, exclude_run=run_id, lock=True
    )
    left.update(rungs)
    if refusal is not None:
        left[space_policy.SPACE_AUDIENCE] = 0.0
    return reserve(left)


async def _stage_cap(
    session: Any, bundle: Any, item: Any, run_id: str, plan: StagePlan
) -> dict[str, Any] | None:
    """The work item ran every agent stage the policy allows (`attempts.max_stages_per_ticket`,
    S27-08): no key, no run, a person decides. Counted from the runs table, so a restart, a replay or
    a resume does not reset it."""
    from sqlalchemy import func

    cap = bundle.engine.max_stages_per_ticket()
    ran = (
        await session.execute(
            select(func.count()).select_from(Run).where(Run.work_item_id == item.id, Run.id != run_id)
        )
    ).scalar_one()
    if ran < cap:
        return None
    logger.info("stage refused: stage cap", run_id=run_id, ran=ran, cap=cap)
    detail = (
        f"the stage `{plan.role}` did not start: the work item already ran {ran} agent stages, "
        f"the policy's max_stages_per_ticket is {cap}"
    )
    return {"run_id": run_id, "refused": {"reason": "max_stages", "detail": detail}}


async def _refuse_on_budget(
    session: Any,
    bundle: Any,
    item: Any,
    run_id: str,
    plan: StagePlan,
    reservation: Any,
    *,
    detail: str | None = None,
) -> dict[str, Any]:
    """Not enough left to start: no key, no run. The interpreter sends the ticket to a person."""

    if detail is None and reservation.bound_by == space_policy.SPACE_AUDIENCE:
        detail = (
            f"the stage `{plan.role}` did not start: the organisation's space policy does not let the "
            "space's owner spend in their space (they are outside its audience)"
        )
    detail = detail or f"the stage `{plan.role}` did not start: {reservation.describe()}"
    logger.info("stage refused on budget", run_id=run_id, bound_by=reservation.bound_by)
    await persist_event(
        session,
        EventType.COST_ALERT,
        project_id=bundle.project.id,
        work_item_id=item.id,
        project_slug=bundle.slug,
        subject=item.tracker_key,
        reason="budget",
        stage=plan.role,
        bound_by=reservation.bound_by,
        left=reservation.left,
    )
    return {"run_id": run_id, "refused": {"reason": "budget", "detail": detail}}


async def _daily_budget(session: Any, bundle: Any, agent: Any) -> None:
    """An agent that has spent its daily budget (models and tools) launches no run before
    midnight (UTC). The refusal is not retried: retrying would not give the budget back."""
    from temporalio.exceptions import ApplicationError
    from tranibor_api.services.budget_alerts import suspend_for_budget

    slug = agent.agent.slug
    org_id = bundle.project.org_id
    cap = agent.spec.budget.daily_usd
    if cap is not None:
        spent_today = await spend_today(session, org_id, slug)
        if spent_today >= cap:
            raise ApplicationError(
                f"run refused before it started — the agent `{slug}` spent {spent_today:.2f} $ "
                f"today, for a daily budget of {cap:.2f} $",
                type="admission_refused",
                non_retryable=True,
            )
    monthly = agent.spec.budget.monthly_usd
    if monthly is not None:
        spent = await spend_this_month(session, org_id, slug)
        if spent >= monthly:
            # The hard stop of the monthly cap (S27-09); normally the spend that crossed it has
            # already suspended the agent, this covers a cap set below what was already spent.
            await suspend_for_budget(session, org_id, slug, spent=spent, cap=monthly)
            raise ApplicationError(
                f"run refused before it started — the agent `{slug}` spent {spent:.2f} $ "
                f"this month, for a monthly budget of {monthly:.2f} $",
                type="admission_refused",
                non_retryable=True,
            )


def _reservation_floor(floor_usd: float, resolved: Any) -> float:
    """ADR 0255 §5: a stage asked to think harder needs a larger floor, and is refused before it starts
    rather than run at a lower effort without saying so."""
    return floor_usd * BUDGET_FACTORS.get(resolved.effort.applied, 1.0)


async def _reserved_budget(  # noqa: PLR0913 - one reservation, each argument a fact of the stage
    session: Any,
    bundle: Any,
    item: Any,
    plan: StagePlan,
    agent: Any,
    budget: Budget,
    reserved_usd: float,
    *,
    remote: bool,
    resolved: Any = None,
) -> Budget | dict[str, Any]:
    """The run's budget once its money is reserved under every USD cap (ADR 0047), or the refusal on budget
    `prepare_stage` returns: nothing left to start on. A remote agent's declared cost must fit under every cap
    (a free one always starts); any other run needs the floor, and its budget becomes what is left."""
    run_id = _run_id(plan)
    # A retry of a stage the guard stopped with its checks green is owed a reserve (ADR 0287).
    owed = await _owed_a_reserve(session, item, plan, run_id, reserved_usd)
    reservation = await _reservation(
        session, bundle, item, run_id, agent, reserved_usd, trial=plan.trial_spec is not None, owed=owed
    )
    floor = (
        0.0
        if remote or resolved is None
        else _reservation_floor(get_settings().min_run_reservation_usd, resolved)
    )
    if owed is not None:
        # The reserve in full, or no retry: a cap of the project, organisation or agent is never raised.
        refused = reservation.usd < max(owed.reserve_usd, floor) or reservation.below(floor)
        await _journal_reserve(session, bundle, item, plan, run_id, owed, granted=not refused)
        if refused:
            detail = (
                f"the stage `{plan.role}` did not start: {owed.words()}, but the retry cannot be given it: "
                f"{reservation.describe()}; the work item stops here for a person to decide"
            )
            return await _refuse_on_budget(session, bundle, item, run_id, plan, reservation, detail=detail)
        item.budget_top_up_usd = round(float(item.budget_top_up_usd or 0.0) + owed.top_up_usd, 6)
    elif remote:
        if reservation.usd < reserved_usd:
            return await _refuse_on_budget(session, bundle, item, run_id, plan, reservation)
    elif resolved is not None and reservation.below(floor):
        return await _refuse_on_budget(session, bundle, item, run_id, plan, reservation)
    if remote or resolved is None:
        return budget
    return Budget(usd=reservation.usd, max_turns=budget.max_turns, max_minutes=budget.max_minutes)


async def _owed_a_reserve(
    session: Any, item: Any, plan: StagePlan, run_id: str, stage_usd: float
) -> RetryReserve | None:
    """The reserve this attempt is owed, or `None`: it is no retry of a guard stop on green evidence, or the
    stage was already given one (once per stage and work item: a retry stopped again goes to a person, it
    does not loop on money)."""
    from sqlalchemy import func

    if plan.attempt <= 1 or plan.trial_spec is not None:
        return None
    previous_id = f"{plan.work_item_id}-{plan.transition_id}-{plan.attempt - 1}"
    previous = await session.get(Run, previous_id)
    if previous is None or not previous.result:
        return None
    result = StageResult.model_validate(previous.result)
    if not stopped_with_green_evidence(result):
        return None
    granted = await session.execute(
        select(Event.id).where(
            Event.work_item_id == item.id,
            Event.type == EventType.COST_ALERT.value,
            Event.payload["reason"].as_string() == RESERVE_REASON,
            Event.payload["granted"].as_boolean().is_(True),
            Event.payload["stage"].as_string() == plan.role,
            Event.payload["run_id"].as_string() != run_id,
        )
    )
    if granted.first() is not None:
        return None
    spent = (
        await session.execute(
            select(func.coalesce(func.sum(CostLedger.cost_usd), 0.0)).where(
                CostLedger.run_id == previous_id, CostLedger.imported.is_(False)
            )
        )
    ).scalar_one()
    return RetryReserve(
        reason=str(result.reason),
        previous_run=previous_id,
        spent_usd=round(float(spent), 6),
        reserve_usd=round(min(stage_usd, get_settings().guard_retry_reserve_max_usd), 6),
    )


async def _journal_reserve(
    session: Any, bundle: Any, item: Any, plan: StagePlan, run_id: str, owed: RetryReserve, *, granted: bool
) -> None:
    """The journal event: spent by the stopped attempt, left, reserved, and whether it was granted. A grant is
    also written under the stopped attempt's own summary, where the operator reads why it stopped."""
    previous = await session.get(Run, owed.previous_run)
    if granted and previous is not None and previous.result:
        note = f" [{owed.words()}]"
        summary = str(previous.result.get("summary", ""))
        if note not in summary:
            previous.result = {**previous.result, "summary": summary[: 4000 - len(note)] + note}
    await persist_event(
        session,
        EventType.COST_ALERT,
        project_id=bundle.project.id,
        work_item_id=item.id,
        project_slug=bundle.slug,
        subject=item.tracker_key,
        reason=RESERVE_REASON,
        stage=plan.role,
        run_id=run_id,
        previous_run=owed.previous_run,
        stopped_by=owed.reason,
        granted=granted,
        spent_usd=owed.spent_usd,
        left_usd=owed.left_usd,
        reserved_usd=owed.reserve_usd,
        top_up_usd=owed.top_up_usd if granted else 0.0,
    )


def _run_id(plan: StagePlan) -> str:
    """Deterministic identifier: replaying the activity does not create a second run."""
    return f"{plan.work_item_id}-{plan.transition_id}-{plan.attempt}"


def _stage_budget(engine: Any, plan: StagePlan, item: Any, resolved: Any) -> Budget:
    """The stage's budget: the role's, tightened by what the actor says of turns and minutes."""
    budget: Budget = engine.budget_for(plan.role, item.size, turns_factor=resolved.turns_factor)
    if plan.max_turns:
        budget = Budget(usd=budget.usd, max_turns=plan.max_turns, max_minutes=budget.max_minutes)
    if plan.max_minutes:
        budget = Budget(usd=budget.usd, max_turns=budget.max_turns, max_minutes=plan.max_minutes)
    return budget
