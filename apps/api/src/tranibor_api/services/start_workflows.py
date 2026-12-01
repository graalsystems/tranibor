# SPDX-License-Identifier: Apache-2.0
"""What an organisation allows a discussion to start (S63-60, ADR 0158 amended).

The pure reading of the switch is `tranibor_core.start_workflows`; this is its read for a caller that holds
an organisation id (the discussion's tools, S63-61). Both a workflow's `metadata.requestable` and this
switch must allow a generic proposal: `can_propose_generic` is the one place that says so.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import WorkflowMetadata
from tranibor_core.start_workflows import StartWorkflows, start_workflows_of

from ..db.models import Organization


async def start_workflows_of_org(session: AsyncSession, org_id: str) -> StartWorkflows:
    """The organisation's switch; `person` for an organisation that made no choice (or is not visible)."""
    settings = (
        await session.execute(select(Organization.settings).where(Organization.id == org_id))
    ).scalar_one_or_none()
    return start_workflows_of(settings)


def can_propose_generic(switch: StartWorkflows, metadata: WorkflowMetadata) -> bool:
    """Whether a discussion may propose this workflow without a bound need: the switch is `person` and
    the workflow has not hidden itself. The person's `item:control` and the confirmation are checked
    elsewhere."""
    return switch == "person" and metadata.is_requestable
