# SPDX-License-Identifier: Apache-2.0
"""A finding filed from the scene's work item, and the work item it became."""

from __future__ import annotations

from typing import Any

from ..conftest import Fixture


async def file_finding(setup: Fixture, title: str, evidence: str, kind: str = "platform") -> dict[str, Any]:
    """A finding of the scene's work item, triaged as the workflow does: what the triage answers."""
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    async with session_scope() as session:
        row = Finding(
            project_id=setup.project_id,
            origin_work_item_id=setup.work_item_id,
            title=title,
            type=kind,
            severity="high",
            evidence=evidence,
            estimate="S",
            status="pending",
        )
        session.add(row)
        await session.flush()
        finding_id = str(row.id)
    return await findings_activities.triage_finding(
        {"project_slug": setup.project_slug, "finding_id": finding_id}
    )


async def work_item(item_id: str) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(WorkItem, item_id)
