# SPDX-License-Identifier: Apache-2.0
"""What a person took back of an output of a work item, and through whom a workflow publishes it (S95-12,
ADR 0295 §14): the rows of `output_publications`.

A workflow shares what its author declared; the owner of the copy has the last word. When they stop sharing it
with someone by hand, or erase it, that is remembered here, beside the work item and not on the copy, so that
it holds once the copy is gone; `services.workflow_publications` asks before it shares, and shares nothing the
owner took back. They change their mind by sharing again, which takes the mark off.

Called by the gestures that know whose they are (`artifact_grants.unshare` and `share`,
`person_artifacts.erase_head`), for a person's own gesture only: a group that ends, a membership that ends and
a workflow take nothing back.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Final, Protocol

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import OutputPublication

#: In `withdrawn`: the owner stopped sharing the output altogether.
ALTOGETHER: Final = "*"

Subject = tuple[str, str]


class Copy(Protocol):
    """What is asked of an artifact here: whose it is, and which output it copies."""

    @property
    def org_id(self) -> str: ...
    @property
    def owner_user_id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def source_work_item_id(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class ByWorkflow:
    """A share or a publication no person made: a workflow's step did, for the person who owns the copy. What
    the audit rows say of it. `basis` is why that person: `owner` (it already publishes through them),
    `responsible` or `initiator`."""

    workflow: str
    version: int | None
    transition: str
    basis: str
    run_id: str | None = None

    def said(self, on_behalf_of: str) -> dict[str, Any]:
        return {
            "by": "workflow",
            "workflow": self.workflow,
            "workflow_version": self.version,
            "transition": self.transition,
            "run": self.run_id,
            "on_behalf_of": on_behalf_of,
            "basis": self.basis,
        }


def _said(subject: Subject) -> str:
    return ":".join(subject)


async def record_of(
    session: AsyncSession, work_item_id: str, name: str, owner_user_id: str
) -> OutputPublication | None:
    """The row of one owner's copy of one output, as it is now."""
    return (
        await session.execute(
            select(OutputPublication)
            .where(
                OutputPublication.work_item_id == work_item_id,
                OutputPublication.name == name,
                OutputPublication.owner_user_id == owner_user_id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _made(
    session: AsyncSession, org_id: str, work_item_id: str, name: str, owner_user_id: str
) -> OutputPublication:
    """The same row, created when there is none. Two first writes that race keep one."""
    found = await record_of(session, work_item_id, name, owner_user_id)
    if found is not None:
        return found
    row = OutputPublication(
        org_id=org_id, work_item_id=work_item_id, name=name, owner_user_id=owner_user_id, withdrawn=[]
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raced = await record_of(session, work_item_id, name, owner_user_id)
        if raced is None:
            raise
        return raced
    return row


async def withdrew(
    session: AsyncSession, head: Copy, subjects: Iterable[Subject], *, altogether: bool
) -> None:
    """The owner of the copy `head` stopped sharing it with `subjects`, and with everybody when `altogether`
    (nobody is left, or the copy is erased). Nothing to remember for an artifact that is no copy."""
    if head.source_work_item_id is None:
        return
    row = await _made(session, head.org_id, head.source_work_item_id, head.name, head.owner_user_id)
    taken = {*row.withdrawn, *map(_said, subjects), *([ALTOGETHER] if altogether else [])}
    row.withdrawn = sorted(taken)
    await session.flush()


async def shared_again(session: AsyncSession, head: Copy, subject: Subject) -> None:
    """The owner shares the copy with `subject` by hand: this subject is no longer withdrawn, and neither is
    the whole. The others they took back one by one stay so."""
    if head.source_work_item_id is None:
        return
    row = await record_of(session, head.source_work_item_id, head.name, head.owner_user_id)
    if row is None or not row.withdrawn:
        return
    row.withdrawn = [each for each in row.withdrawn if each not in (ALTOGETHER, _said(subject))]
    await session.flush()


def is_withdrawn(row: OutputPublication | None, subject: Subject) -> bool:
    """Whether the owner took `subject` back, or everybody."""
    return row is not None and (ALTOGETHER in row.withdrawn or _said(subject) in row.withdrawn)


async def published_through(session: AsyncSession, work_item_id: str, name: str) -> OutputPublication | None:
    """The row of the owner a workflow publishes this output through, if one does. At the platform scope:
    the owner is not who asks."""
    return (
        await session.execute(
            select(OutputPublication)
            .where(
                OutputPublication.work_item_id == work_item_id,
                OutputPublication.name == name,
                OutputPublication.workflow.is_not(None),
            )
            .order_by(OutputPublication.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def publishes_through(
    session: AsyncSession,
    *,
    org_id: str,
    work_item_id: str,
    name: str,
    owner_user_id: str,
    workflow: str,
    version: int,
) -> None:
    """`workflow` publishes this output through `owner_user_id` from now on, at `version` of the work item's:
    whoever it published through before is left with the copy they own. At the platform scope."""
    await session.execute(
        update(OutputPublication)
        .where(
            OutputPublication.work_item_id == work_item_id,
            OutputPublication.name == name,
            OutputPublication.owner_user_id != owner_user_id,
        )
        .values(workflow=None)
    )
    row = await _made(session, org_id, work_item_id, name, owner_user_id)
    row.workflow = workflow
    row.version = max(version, row.version or 0)
    await session.flush()
