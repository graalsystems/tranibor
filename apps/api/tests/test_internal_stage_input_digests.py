"""`GET /input` on a run whose stored stage input carries `input_digests` (ADR TRANIBOR-18).

The orchestrator keeps the digests of a step's declared inputs in `Run.stage_input`; that dict is read back
as a `StageInput` (`extra=forbid`), and what the runner receives must not hold them.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .kits.closed_runs import a_run, token_of

RUNS = "/api/v1/internal/runs"


async def test_a_stored_run_with_digests_is_served_without_them(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    run_id = await a_run(project)
    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.stage_input = {**run.stage_input, "input_digests": {"spec_markdown": "0" * 64}}
    fetched = await client.get(f"{RUNS}/{run_id}/input", headers=token_of(run_id))
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["run_id"] == run_id
    assert "input_digests" not in fetched.json()
