"""`stop` closes an open work item whose interpreter already ended, instead of a 409 (LEARNING-82..98).

Fifteen findings of an old workflow version waited for a person after their interpreter had ended; `stop`
answered `interpreter_not_running`, and the only way out was to start them again, agents and all.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select


async def _orphan(client: AsyncClient, project: dict[str, Any]) -> str:
    """An open work item, started once, whose interpreter Temporal no longer knows, with an open request."""
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import FakeTemporal, get_temporal, interpreter_id
    from tranibor_core import utcnow

    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Fix the login"}
    )
    assert created.status_code == 201, created.text
    item = created.json()
    workflow_id = interpreter_id("northwind", project["slug"], item["tracker_key"])
    async with session_scope() as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.temporal_wf_id = workflow_id
        session.add(
            HumanRequest(
                work_item_id=row.id,
                project_id=row.project_id,
                transition_id="t-approve-spec",
                kind="approval",
                payload={"summary": "x"},
                requested_at=utcnow(),
            )
        )
    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    fake.gone.add(workflow_id)
    return str(item["id"])


async def test_stopping_a_work_item_whose_interpreter_ended_closes_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope

    item_id = await _orphan(client, project)

    stopped = await client.post(
        f"/api/v1/work-items/{item_id}/actions", json={"action": "stop", "reason": "a platform defect"}
    )

    assert stopped.status_code == 202, stopped.text
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        assert row.closed_at is not None, "nothing will ever close it otherwise"
        requests = (
            await session.execute(select(HumanRequest).where(HumanRequest.work_item_id == item_id))
        ).scalars()
        assert all(r.decided_at is not None for r in requests), "nobody will act on its open requests"
    timeline = (await client.get(f"/api/v1/work-items/{item_id}/timeline")).text
    assert "its interpreter had already ended" in timeline

    again = await client.post(f"/api/v1/work-items/{item_id}/actions", json={"action": "stop"})
    assert again.status_code == 409, "an ended work item has nothing left to stop"


async def test_pausing_it_is_still_a_409(client: AsyncClient, project: dict[str, Any]) -> None:
    item_id = await _orphan(client, project)

    refused = await client.post(f"/api/v1/work-items/{item_id}/actions", json={"action": "pause"})

    assert refused.status_code == 409, refused.text
    assert refused.json()["errors"][0]["code"] == "interpreter_not_running"


async def test_a_control_on_an_ended_work_item_says_it_has_ended(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """Not « send mark_agent_ready, then stop again »: on an ended work item that starts a new pass, agents
    and all (learning, 2026-12-22: twenty findings stopped on 17/12 answered so)."""
    item_id = await _orphan(client, project)
    stopped = await client.post(
        f"/api/v1/work-items/{item_id}/actions", json={"action": "stop", "reason": "first"}
    )
    assert stopped.status_code == 202, stopped.text

    for action in ("stop", "pause", "resume"):
        again = await client.post(
            f"/api/v1/work-items/{item_id}/actions", json={"action": action, "reason": "x"}
        )
        assert again.status_code == 409, again.text
        assert "has ended" in again.text, again.text
        assert "mark_agent_ready" not in again.text, again.text
