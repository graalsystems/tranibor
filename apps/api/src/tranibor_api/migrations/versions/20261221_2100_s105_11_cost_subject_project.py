# SPDX-License-Identifier: Apache-2.0
"""The project a discussion's ledger lines are about: `cost_ledger.subject_project_id` (S105-11, ADR 0348 §11)

A discussion stays in its person's space and under their cap; its lines name the project it is about, so that
the project's report counts *Discussions about this project* as one amount and a count. The column is
nullable, a foreign key to `projects` set to NULL when the project is deleted (the line stays in the space),
and indexed for the project's report.

The lines booked before it are filled from their discussion's scope (ADR 0230, `agent_sessions.scope_kind`
and `scope_ref`): the project it is about, or the project of the work item it is about, when that project
still exists and is not the space the line is held in. Only the lines that name a session are read, under the
platform scope (the ledger is under forced RLS). The lines of a job a discussion started (its Research, ADR
0239) name no session: the ones booked before this revision are not filled. The downgrade drops the column.

Revision ID: d25f03454b93
Revises: 7b3e5d1a9c60
Create Date: 2026-12-21 21:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d25f03454b93"
down_revision: str | None = "7b3e5d1a9c60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The lines of a discussion, filled from its scope, per kind: the project itself, or the work item's project.
#: A project or a work item gone since gives nothing.
FILLS = (
    """
    UPDATE cost_ledger SET subject_project_id = (
      SELECT p.id FROM agent_sessions s JOIN projects p ON p.id = s.scope_ref
      WHERE s.id = cost_ledger.session_id AND s.scope_kind = 'project'
    )
    WHERE subject_project_id IS NULL AND session_id IS NOT NULL
    """,
    """
    UPDATE cost_ledger SET subject_project_id = (
      SELECT w.project_id FROM agent_sessions s JOIN work_items w ON w.id = s.scope_ref
      WHERE s.id = cost_ledger.session_id AND s.scope_kind = 'work_item'
    )
    WHERE subject_project_id IS NULL AND session_id IS NOT NULL
    """,
    # A discussion about the space it is held in: its lines are already that project's.
    "UPDATE cost_ledger SET subject_project_id = NULL WHERE subject_project_id = project_id",
)


def upgrade() -> None:
    with op.batch_alter_table("cost_ledger") as batch:
        batch.add_column(sa.Column("subject_project_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            op.f("fk_cost_ledger_subject_project_id_projects"),
            "projects",
            ["subject_project_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(op.f("ix_cost_ledger_subject_project_id"), ["subject_project_id"], unique=False)
    if op.get_bind().dialect.name == "postgresql":  # every organisation's lines, under forced RLS
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    for fill in FILLS:
        op.execute(fill)


def downgrade() -> None:
    with op.batch_alter_table("cost_ledger") as batch:
        batch.drop_index(op.f("ix_cost_ledger_subject_project_id"))
        batch.drop_constraint(op.f("fk_cost_ledger_subject_project_id_projects"), type_="foreignkey")
        batch.drop_column("subject_project_id")
