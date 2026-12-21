# SPDX-License-Identifier: Apache-2.0
"""What the tests of a replay share (ADR 0341 §3, S102-18): a revised script, the replay's start and its run's
token as the orchestrator would start it, and the trace a replay writes back."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .make_jobs import MAKE_REF

API = "/api/v1"
REVISED = "import json\nprint('revised')\n"


async def _replay_run(item_id: str) -> tuple[str, dict[str, str]]:
    """The replay's job step in the `make` image, and its run's token, as the orchestrator would start it."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    run_id = f"run-replay-{item_id[-12:]}"
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        session.add(
            Run(
                id=run_id,
                work_item_id=row.id,
                project_id=row.project_id,
                stage_role="make",
                status="running",
                backend="job",
                stage_input={"job": {"command": ["tranibor-make"], "image": MAKE_REF}},
            )
        )
        project = await session.get(Project, row.project_id)
        assert project is not None
        slug, key = project.slug, row.tracker_key
    token = mint_run_token(run_id, project_slug=slug, work_item_key=key, ttl_minutes=30)
    return run_id, {"Authorization": f"Bearer {token}"}


async def _replay(client: AsyncClient, artifact: str, **body: Any) -> tuple[str, str, dict[str, str]]:
    started = await client.post(f"{API}/artifacts/{artifact}/replay", json=body or None)
    assert started.status_code == 201, started.text
    item_id = str(started.json()["work_item_id"])
    run_id, auth = await _replay_run(item_id)
    return item_id, run_id, auth


AFTER = {
    "printed": "read 2 orders\ntotal 1200",
    "figures": {
        "total": {"value": 1200, "unit": "EUR", "from": [1, 2]},
        "orders": {"value": 2, "from": [1, 2]},
        "late": {"value": 1},
    },
    "figures_refused": None,
}
