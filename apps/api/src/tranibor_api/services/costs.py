# SPDX-License-Identifier: Apache-2.0
"""Cost: the estimate of a work item from its peers, and one line of the ledger."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ChoregosEvent, EventType
from tranibor_core import (
    utcnow,
)
from tranibor_core.placement import SUBSCRIPTION_KIND

from ..db.models import (
    AgentSessionRecord,
    CostLedger,
    Project,
    WorkItem,
)
from ..events import broadcast
from ..schemas import (
    CostEstimate,
)


async def estimate_cost(session: AsyncSession, project_id: str, item: WorkItem) -> CostEstimate | None:
    """Median and p80 of the comparable work items over 90 days (S4-04)."""
    return (await estimate_costs(session, project_id, [item]))[item.id]


async def estimate_costs(
    session: AsyncSession, project_id: str, items: Sequence[WorkItem]
) -> dict[str, CostEstimate | None]:
    """`estimate_cost` of each work item, by id: one query for a whole page, whatever its sizes (#2285)."""
    sizes = sorted({item.size for item in items if item.size})
    peers: dict[str, list[float]] = {size: [] for size in sizes}
    if sizes:
        since = datetime.now(UTC) - timedelta(days=90)
        rows = await session.execute(
            select(WorkItem.size, WorkItem.totals).where(
                WorkItem.project_id == project_id,
                WorkItem.size.in_(sizes),
                WorkItem.closed_at.is_not(None),
                WorkItem.closed_at >= since,
            )
        )
        for size, totals in rows:
            if totals and size is not None:
                peers[size].append(float(totals.get("cost_usd", 0.0)))
    return {item.id: _estimate(item, peers.get(item.size or "", [])) for item in items}


def _estimate(item: WorkItem, peers: list[float]) -> CostEstimate | None:
    if not item.size:
        return None
    costs = sorted(c for c in peers if c > 0)
    if not costs:
        return None
    median = costs[len(costs) // 2]
    p80 = costs[min(len(costs) - 1, int(len(costs) * 0.8))]
    spent = float((item.totals or {}).get("cost_usd", 0.0))
    return CostEstimate(median_usd=median, p80_usd=p80, sample_size=len(costs), over_p80=spent > p80)


async def dimensions_of(session: AsyncSession, run_id: str | None) -> dict[str, Any]:
    """The agent and workflow a run belongs to, for a ledger line (S29-01). Empty without a run."""
    from ..db.models import Run, WorkflowDef, WorkItem

    run = await session.get(Run, run_id) if run_id else None
    if run is None:
        return {}
    dims: dict[str, Any] = {"agent_slug": run.agent_slug, "agent_version": run.agent_version}
    item = await session.get(WorkItem, run.work_item_id) if run.work_item_id else None
    definition = (
        await session.get(WorkflowDef, item.workflow_def_id) if item and item.workflow_def_id else None
    )
    if definition is not None:
        dims |= {"workflow_name": definition.name, "workflow_version": definition.version}
    dims |= await task_attribution(session, item)
    return dims


async def task_attribution(session: AsyncSession, item: WorkItem | None) -> dict[str, Any]:
    """The assistant installation and the person a task run's spend belongs to (S63-13): the work item of a
    task names its installation, and its personal space its subscriber, so that the month caps
    (`assistant_access.month_spend`) read the run's lines as they read a conversation's. A task a discussion
    started (its Research job, ADR 0239) also names the project the discussion is about (ADR 0348 §11). Empty
    for any other work item."""
    task = (item.documents or {}).get("task") if item is not None else None
    if item is None or not isinstance(task, dict):
        return {}
    found: dict[str, Any] = {}
    if installation := task.get("installation_id"):
        project = await session.get(Project, item.project_id)
        found |= {
            "installation_id": str(installation),
            "user_id": project.owner_user_id if project is not None else None,
        }
    if conversation := task.get("conversation_id"):
        discussion = await session.get(AgentSessionRecord, str(conversation))
        if (subject := await subject_project_of(session, discussion)) is not None:
            found["subject_project_id"] = subject
    return found


async def subject_project_of(session: AsyncSession, discussion: AgentSessionRecord | None) -> str | None:
    """The project a discussion's ledger lines are about (ADR 0348 §11), from its scope (ADR 0230): the
    project it is about, or the project of the work item it is about. None for a discussion about the
    organisation, about the space it is held in (its lines are already that project's), about a project or a
    work item gone since or that this session cannot read, and for anything that is not a discussion."""
    if discussion is None or not discussion.scope_ref:
        return None
    if discussion.scope_kind == "project":
        project = await session.get(Project, discussion.scope_ref)
        subject = project.id if project is not None else None
    elif discussion.scope_kind == "work_item":
        item = await session.get(WorkItem, discussion.scope_ref)
        subject = item.project_id if item is not None else None
    else:
        return None
    return subject if subject != discussion.project_id else None


async def record_cost(  # noqa: PLR0913 — one ledger line, field by field, as keywords
    session: AsyncSession,
    *,
    project_id: str | None,
    work_item_id: str | None,
    run_id: str | None,
    provider: str,
    model: str,
    backend: str | None,
    stage_role: str | None,
    size: str | None,
    tokens_in: int,
    tokens_out: int,
    tokens_cached: int,
    cost_usd: float,
    fx_rate: float,
    kind: str = "model",
    org_id: str | None = None,
    tokens_cache_write: int = 0,
    tokens_cache_write_1h: int = 0,
) -> CostLedger:
    if project_id is None and org_id is None:
        raise ValueError("a cost line belongs to a project or, failing one, to an organisation")
    entry = CostLedger(
        kind=kind,
        **await dimensions_of(session, run_id),
        project_id=project_id,
        org_id=None if project_id else org_id,  # a line has a project or, failing one, an organisation
        work_item_id=work_item_id,
        run_id=run_id,
        provider=provider,
        model=model,
        backend=backend,
        stage_role=stage_role,
        size=size,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        tokens_cached=tokens_cached,
        tokens_cache_write=tokens_cache_write,
        tokens_cache_write_1h=tokens_cache_write_1h,
        cost_usd=cost_usd,
        cost_eur=round(cost_usd * fx_rate, 6),
        fx_rate=fx_rate,
        ts=utcnow(),
    )
    session.add(entry)
    await broadcast(
        session,
        ChoregosEvent.emit(
            EventType.COST_RECORDED,
            source="/tranibor/api",
            subject=run_id,
            cost_usd=cost_usd,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        ),
    )
    # A budget this spend has just crossed becomes an inbox item (S29-04). A run on its work owner's own
    # subscription spent nothing of the organisation's: its line crosses no threshold and suspends no agent,
    # however far past its monthly cap the agent's gateway runs left it (ADR 0264 §7). Its run's tool calls
    # are lines of kind `tool`, booked by the tool route, which runs these checks for the priced ones only
    # (`internal._spends_the_organisation_s_money`).
    if kind == SUBSCRIPTION_KIND:
        return entry
    from .budget_alerts import check_after_spend

    await check_after_spend(session, run_id)
    return entry
