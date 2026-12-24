# SPDX-License-Identifier: Apache-2.0
"""Reads that leave a trace (ADR 0357): taking a work item's output away as a file, and an administrator
reading the journal of somebody else's run."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core import utcnow

from ..audit import record
from ..db.models import ArtifactRecord, AuditLog, Project, Run
from ..rbac import Principal

#: One entry per person and run in this time, however often the console polls or a page is reloaded.
RUN_READ_ONCE_PER = timedelta(hours=1)
#: The initiators whose subject is the e-mail of the person who started the work (`services/initiator.py`).
_PEOPLE = frozenset({"person", "mcp", "subscriber", "trial"})


def _started_by(run: Run, principal: Principal) -> bool:
    kind, _, subject = (run.initiated_by or "").partition(":")
    return kind in _PEOPLE and subject.lower() == principal.email.lower()


async def run_journal_read(session: AsyncSession, principal: Principal, run: Run, project: Project) -> None:
    """Records `run.transcript.read` when what lets the reader in is their being an administrator of the
    organisation: not the person who started the work, and holding no role of their own on the project.
    The caller has already decided that they may read."""
    from ..deps import resolve_project  # `deps` imports the services

    _, org_slug = await resolve_project(session, project.id)
    if (
        principal.org_roles.get(org_slug) != Role.ORG_ADMIN
        or f"{org_slug}/{project.slug}" in principal.project_roles
        or _started_by(run, principal)
    ):
        return
    # `target_id` holds 64 characters and a run's id may be longer: the payload names it whole.
    target = run.id[:64]
    already = (
        await session.execute(
            select(AuditLog.id)
            .where(
                AuditLog.actor_id == principal.user_id,
                AuditLog.action == "run.transcript.read",
                AuditLog.target_id == target,
                AuditLog.payload["run_id"].as_string() == run.id,
                AuditLog.ts >= utcnow() - RUN_READ_ONCE_PER,
            )
            .limit(1)
        )
    ).first()
    if already is None:
        await record(
            session,
            principal,
            "run.transcript.read",
            org_id=project.org_id,
            target_type="run",
            target_id=target,
            run_id=run.id,
            project=project.slug,
        )


async def output_exported(
    session: AsyncSession, principal: Principal, row: ArtifactRecord, *, format_: str
) -> None:
    """Records `workitem.output.export`: whoever takes an output away as a file, whatever their role."""
    await record(
        session,
        principal,
        "workitem.output.export",
        org_id=row.org_id,
        target_type="work_item",
        target_id=row.work_item_id,
        name=row.name,
        version=row.version,
        format=format_,
    )
