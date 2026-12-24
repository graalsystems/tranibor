"""Live evaluations of an agent revision, their trial runs written by the test (ADR 0071)."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from tranibor_core import utcnow

from ..agent_scopes_kit import ORG


def live(name: str, contains: list[str], *, cost: float | None = None, **extra: Any) -> dict[str, Any]:
    case: dict[str, Any] = {
        "name": name,
        "live": True,
        "input": {"title": name, "body": "please"},
        "must_contain": contains,
        **extra,
    }
    if cost is not None:
        case["max_cost_usd"] = cost
    return case


async def evaluate(client: AsyncClient, project: str, version: int = 1) -> Any:
    return await client.post(
        f"{ORG}/agents/reviewer/versions/{version}/evaluations", json={"project": project}
    )


async def write_runs(
    work_items: list[str], outcomes: list[tuple[str, str, str]], *, collected: bool = True
) -> None:
    """The trial runs: `(run status, result status, summary)` for each trial work item, in order.
    `collected` is whether `collect_spend` has booked the run's cost (it runs after the result is posted)."""
    from sqlalchemy import select
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        for item_id, (status, result_status, summary) in zip(work_items, outcomes, strict=True):
            item = (await session.execute(select(WorkItem).where(WorkItem.id == item_id))).scalar_one()
            session.add(
                Run(
                    id=f"{item_id}-trial-1",
                    work_item_id=item.id,
                    project_id=item.project_id,
                    stage_role="implement",
                    status=status,
                    cost_usd=0.1 if collected else 0.0,
                    spend_collected=collected,
                    ended_at=utcnow(),
                    result={"status": result_status, "summary": summary},
                )
            )


def items_of(evaluation: dict[str, Any]) -> list[str]:
    return [case["run_id"].removesuffix("-trial-1") for case in evaluation["cases"]]
