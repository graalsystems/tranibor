"""S101-01 (ADR 0326): a run's instants and the durations between them, on the run, its list and its timeline.

The API writes one instant, `ready_at`, at the runner's first call (its egress token, or its input), once. It
serves `queued_at` (the row's `started_at`), `admitted_at`, `ready_at`, `ended_at`, `settled_at`, and the four
phases between them: a run that waited 12 minutes for a slot no longer reads as 12 minutes of work.
"""

from __future__ import annotations

import json
import pathlib
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient

EXAMPLE = (
    pathlib.Path(__file__).resolve().parents[3]
    / "packages"
    / "contracts"
    / "schemas"
    / "examples"
    / "stage-input.example.json"
)
T0 = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


async def _item(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Release notes", "start": False}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _run(item: dict[str, Any], project: dict[str, Any], run_id: str, **instants: Any) -> dict[str, str]:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    async with session_scope() as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=item["id"],
                project_id=project["id"],
                stage_role="release-notes",
                status="running",
                stage_input={**json.loads(EXAMPLE.read_text("utf-8")), "run_id": run_id},
                **instants,
            )
        )
    token = mint_run_token(
        run_id, project_slug=project["slug"], work_item_key=item["tracker_key"], ttl_minutes=5
    )
    return {"Authorization": f"Bearer {token}"}


async def _ready_at(run_id: str) -> datetime | None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run.ready_at


async def _update(run_id: str, **fields: Any) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        for name, value in fields.items():
            setattr(run, name, value)


async def test_the_runner_s_first_call_makes_the_run_ready_once(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project)
    headers = await _run(item, project, "RN-1-t-notes-1", started_at=T0, admitted_at=T0)
    assert await _ready_at("RN-1-t-notes-1") is None

    egress = await client.post("/api/v1/internal/runs/RN-1-t-notes-1/egress-token", headers=headers)
    assert egress.status_code == 200, egress.text
    ready = await _ready_at("RN-1-t-notes-1")
    assert ready is not None

    fetched = await client.get("/api/v1/internal/runs/RN-1-t-notes-1/input", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert await _ready_at("RN-1-t-notes-1") == ready, "the first call, not the last"


async def test_a_runner_that_asks_no_egress_token_is_ready_at_its_input(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project)
    headers = await _run(item, project, "RN-2-t-notes-1", started_at=T0)
    fetched = await client.get("/api/v1/internal/runs/RN-2-t-notes-1/input", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert await _ready_at("RN-2-t-notes-1") is not None


async def test_a_run_serves_its_instants_and_its_phases(client: AsyncClient, project: dict[str, Any]) -> None:
    """The release-notes step of 2026-12-17: 12 min waiting for one of three slots, then its own work."""
    item = await _item(client, project)
    instants = {
        "started_at": T0,
        "admitted_at": T0 + timedelta(minutes=12),
        "ready_at": T0 + timedelta(minutes=12, seconds=20),
        "ended_at": T0 + timedelta(minutes=15, seconds=36),
        "settled_at": T0 + timedelta(minutes=16, seconds=21),
    }
    await _run(item, project, "RN-3-t-notes-1", **instants)
    phases = {"waited_s": 720.0, "start_s": 20.0, "work_s": 196.0, "settle_s": 45.0}

    run = (await client.get("/api/v1/runs/RN-3-t-notes-1")).json()
    assert run["phases"] == phases
    assert run["queued_at"] == run["started_at"]
    for name in ("admitted_at", "ready_at", "ended_at", "settled_at"):
        assert datetime.fromisoformat(run[name]).replace(tzinfo=UTC) == instants[name], name

    [listed] = (await client.get(f"/api/v1/work-items/{item['id']}/runs")).json()["items"]
    assert listed["phases"] == phases, "a list of runs says them too"
    project_runs = (await client.get(f"/api/v1/projects/{project['id']}/runs")).json()["items"]
    assert [r["phases"] for r in project_runs if r["id"] == "RN-3-t-notes-1"] == [phases]

    timeline = (await client.get(f"/api/v1/work-items/{item['id']}/timeline")).json()["items"]
    [entry] = [e for e in timeline if e["kind"] == "run"]
    assert entry["phases"] == phases, "the timeline tells the wait from the work"
    assert all(e["phases"] is None for e in timeline if e["kind"] != "run")


async def test_a_run_measured_before_its_phases_were_says_they_are_unknown(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project)
    await _run(item, project, "RN-4-t-notes-1", started_at=T0)
    await _update("RN-4-t-notes-1", ended_at=T0 + timedelta(minutes=15), status="succeeded")
    run = (await client.get("/api/v1/runs/RN-4-t-notes-1")).json()
    assert run["phases"] == {"waited_s": None, "start_s": None, "work_s": None, "settle_s": None}
    assert run["admitted_at"] is None and run["settled_at"] is None


async def test_a_queued_run_serves_why_it_waits_and_a_started_one_serves_none(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """Finding #3299: the orchestrator keeps the executor's waiting message on the row; the run, its work
    item's runs and the project's runs all serve it while the run is queued, and not after."""
    why = "waiting for a slot (3 of 3 runner slots taken in the namespace; 2 queued before it)"
    item = await _item(client, project)
    await _run(item, project, "RN-5-t-notes-1", started_at=T0)
    await _update("RN-5-t-notes-1", status="queued", queued_reason=why)

    assert (await client.get("/api/v1/runs/RN-5-t-notes-1")).json()["queued_reason"] == why
    [listed] = (await client.get(f"/api/v1/work-items/{item['id']}/runs")).json()["items"]
    assert listed["queued_reason"] == why
    [row] = (await client.get(f"/api/v1/projects/{project['id']}/runs")).json()["items"]
    assert row["queued_reason"] == why

    await _update("RN-5-t-notes-1", status="running")
    assert (await client.get("/api/v1/runs/RN-5-t-notes-1")).json()["queued_reason"] is None
