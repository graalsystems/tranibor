# SPDX-License-Identifier: Apache-2.0
"""A governed action waiting for approval, as a row (shared by the tests of what waits for a person)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from tranibor_core import utcnow


async def _action(
    project_id: str,
    title: str,
    *,
    proposed_by: str | None = None,
    group: str | None = None,
    role: str = "project_owner",
    age: timedelta = timedelta(0),
    origin: str = "tool",
    work_item_id: str | None = None,
) -> str:
    """A governed action waiting for approval (the fake of this kind: a row, nothing reaches Temporal)."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        rule: dict[str, Any] = {"role": role, "min": 1}
        if group:
            rule["group"] = group
        row = Action(
            org_id=project.org_id,
            project_id=project_id,
            work_item_id=work_item_id,
            origin=origin,
            kind="net.firewall_rule",
            title=title,
            effects=[],
            proposed_by={"kind": "user", "id": proposed_by or "agent:x"}
            if proposed_by
            else {"kind": "agent", "id": "agent:nobody"},
            approval={"approvers": [rule], "separation_of_duties": True},
            status="pending_approval",
        )
        session.add(row)
        await session.flush()
        row.created_at = utcnow() - age
        return row.id
