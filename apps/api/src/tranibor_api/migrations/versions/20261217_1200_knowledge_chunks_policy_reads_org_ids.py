# SPDX-License-Identifier: Apache-2.0
"""The organisation policy of `knowledge_chunks` compares `org_id` with the ids the session may read (#3083)

`knowledge_chunks_org_isolation` was `'*' = ANY(choregos_current_orgs()) OR choregos_org_slug(org_id) =
ANY(choregos_current_orgs())`. `choregos_org_slug` is a SQL function with a `FROM` (PostgreSQL does not
inline it), so it ran once per chunk the scan read: a sub-select of `organizations`, under that table's own
policy, for every row of the bases a search asks. The policy now reads the ids of the organisations the
session's scope names once, in an InitPlan, and compares `org_id` with them:
`'*' = ANY(choregos_current_orgs()) OR org_id = ANY(ARRAY(SELECT o.id FROM organizations o WHERE o.slug =
ANY(choregos_current_orgs())))`. The same rows are visible: the sub-select reads `organizations` under its
own policy, as the function did, and keeps the organisations whose current slug the scope names; `*` still
lets everything through; a scope that is empty or absent still reads nothing (ADR 0323).

The downgrade puts the per-row function back.

Revision ID: f73e5c0d252f
Revises: 7b4d2e9a1c63
Create Date: 2026-12-17 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "f73e5c0d252f"
down_revision: str | None = "7b4d2e9a1c63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "knowledge_chunks"
POLICY = f"{TABLE}_org_isolation"

#: The organisations the session's scope names, read once per statement (an InitPlan), not once per row.
ORG_IDS = "ARRAY(SELECT o.id FROM organizations o WHERE o.slug = ANY(choregos_current_orgs()))"
PER_ID = f"'*' = ANY(choregos_current_orgs()) OR org_id = ANY({ORG_IDS})"
PER_ROW = "'*' = ANY(choregos_current_orgs()) OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _policy(using: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY} ON {TABLE}")
    op.execute(f"CREATE POLICY {POLICY} ON {TABLE} USING ({using})")


def upgrade() -> None:
    if _postgres():
        _policy(PER_ID)


def downgrade() -> None:
    if _postgres():
        _policy(PER_ROW)
