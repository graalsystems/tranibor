# SPDX-License-Identifier: Apache-2.0
"""A connector's egress rules open its hosts to the workers too (#2835)

The connector gate (`egress_gate_for_connector`) opened an MCP connector's hosts to the API only, so
the first job step that called one of its tools (`effects._connector_call`, run under the workers'
family) was refused although the rule read `allowed`. The gate now opens them to `api` and `workers`;
this step gives the rules it already wrote the same families: every live rule (`requested` or
`allowed`) whose origin is one the gate writes (`org-connector:<name>`, `mcp-catalogue:<entry>`) and
whose `used_by` lacks `workers` gets it. Hosts, ports, status and every rule of another origin (a
manual rule, an MCP server's probe, the seed) are left as they are. It must not import application
code, which can change later.

The downgrade leaves the rules as they are: which ones this step widened is not recorded, and narrowing
them back would break the job steps again.

Revision ID: 9ee67785d31d
Revises: 2e458ee28b14
Create Date: 2026-12-08 10:00:00+00:00
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "9ee67785d31d"
down_revision: str | None = "2e458ee28b14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The pod families, in the order a rule lists them (`tranibor_core.egress.FAMILIES`).
FAMILIES = ("api", "workers", "runners")
#: The origins the connector gate writes.
CONNECTOR_ORIGINS = ("org-connector:%", "mcp-catalogue:%")


def _families(value: Any) -> list[str]:
    parsed = json.loads(value) if isinstance(value, str) else value
    return [str(f) for f in parsed] if isinstance(parsed, list) else ["api"]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Forced RLS: the application role sees no row without this (S39-27, S40-22e).
        bind.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    table = sa.table("org_egress_rules", sa.column("id"), sa.column("used_by", sa.JSON))
    rows = bind.execute(
        sa.text(
            "SELECT id, used_by FROM org_egress_rules WHERE status IN ('requested', 'allowed') "
            "AND (origin LIKE :connector OR origin LIKE :catalogue)"
        ),
        {"connector": CONNECTOR_ORIGINS[0], "catalogue": CONNECTOR_ORIGINS[1]},
    ).all()
    for row_id, used_by in rows:
        families = set(_families(used_by))
        if "workers" in families:
            continue
        widened = [f for f in FAMILIES if f in families | {"api", "workers"}]
        bind.execute(table.update().where(table.c.id == row_id).values(used_by=widened))


def downgrade() -> None:
    """Nothing to undo: which rules were widened is not recorded, and narrowing them would break the
    job steps that call the connectors again."""
