# SPDX-License-Identifier: Apache-2.0
"""`change_requests` follows its project's visibility, and its state is checked (S58-19, ADR 0275 §5)

The row-level security of S58-12 read the organisation of `org_id` (`choregos_org_slug`), which skips the
owner-only restriction of a personal space (ADR 0134): another member of the organisation, who sees none
of that space's work items, read its pull requests' URLs and branches. It now reads the project's
organisation through `choregos_project_org(project_id)`, as `work_items`, `runs` and
`work_item_responsibility` do. The member's `state` is one of `open`, `merged`, `closed`: one stray value
would fail every page that reads the change set.

Revision ID: 7a41c9e2d5b8
Revises: 5a7c9e1b3d24
Create Date: 2026-12-09 18:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "7a41c9e2d5b8"
down_revision: str | None = "5a7c9e1b3d24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "change_requests"
CHECK = "state IN ('open', 'merged', 'closed')"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _policy(condition: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.execute(
        f"""
        CREATE POLICY {TABLE}_org_isolation ON {TABLE}
        USING ('*' = ANY(choregos_current_orgs()) OR {condition} = ANY(choregos_current_orgs()))
        """
    )


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.create_check_constraint(op.f(f"ck_{TABLE}_state"), CHECK)
    if _postgres():
        _policy("choregos_project_org(project_id)")


def downgrade() -> None:
    if _postgres():
        _policy("choregos_org_slug(org_id)")
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(op.f(f"ck_{TABLE}_state"), type_="check")
