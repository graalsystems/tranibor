# SPDX-License-Identifier: Apache-2.0
"""The admission class of a work item's next run (ADR 0332), read for one work item or for many at once.

Two queues order by it: the executor's, which reads the class a run was given at its start, and the
organisation's (ADR 0379), which ranks the runs waiting for a place among themselves.
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.enums import HumanRequestKind, RunStatus
from tranibor_core.admission_order import AdmissionClass, admission_class

from ..db.models import Finding, HumanRequest, Run, WorkItem

#: The requests whose approval moves a work item further along (ADR 0332): a person approved what an agent
#: made, or did and attested a task. A question answered or a capability granted does not.
_PERSON_APPROVES = (HumanRequestKind.APPROVAL.value, HumanRequestKind.TASK.value)


async def admission_classes(
    session: AsyncSession, work_items: Collection[str], *, but: str | None = None
) -> dict[str, AdmissionClass]:
    """Each work item's class, from its CURRENT pass (`recurred_at`): whether a person approved something of
    it, whether a run of it already succeeded (`but` leaves one run out), whether an agent opened it as a
    finding. Four reads, however many work items."""
    ids = sorted(set(work_items))
    if not ids:
        return {}
    initiators = {
        str(item): str(by or "")
        for item, by in (
            await session.execute(select(WorkItem.id, WorkItem.initiated_by).where(WorkItem.id.in_(ids)))
        ).all()
    }
    decisions = (
        await session.execute(
            select(HumanRequest.work_item_id, HumanRequest.decision)
            .join(WorkItem, WorkItem.id == HumanRequest.work_item_id)
            .where(
                HumanRequest.work_item_id.in_(ids),
                HumanRequest.kind.in_(_PERSON_APPROVES),
                HumanRequest.decided_at.is_not(None),
                or_(WorkItem.recurred_at.is_(None), HumanRequest.requested_at >= WorkItem.recurred_at),
            )
        )
    ).all()
    approved = {str(item) for item, d in decisions if isinstance(d, dict) and d.get("approved") is True}
    succeeded = (
        select(Run.work_item_id)
        .join(WorkItem, WorkItem.id == Run.work_item_id)
        .where(
            Run.work_item_id.in_(ids),
            Run.status == RunStatus.SUCCEEDED.value,
            or_(WorkItem.recurred_at.is_(None), Run.created_at >= WorkItem.recurred_at),
        )
        .distinct()
    )
    if but is not None:
        succeeded = succeeded.where(Run.id != but)
    past_a_step = {str(item) for item in (await session.execute(succeeded)).scalars()}
    created = select(Finding.created_work_item_id).where(Finding.created_work_item_id.in_(ids)).distinct()
    findings = {str(item) for item in (await session.execute(created)).scalars()}
    return {
        item: admission_class(
            approved_by_a_person=item in approved,
            past_a_step=item in past_a_step,
            opened_as_finding=by.partition(":")[0] == "finding" or item in findings,
        )
        for item, by in initiators.items()
    }


__all__ = ["admission_classes"]
