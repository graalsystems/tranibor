"""The helpers that put a person in a group and let them answer a human step, shared by the group tests."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import ASGITransport, AsyncClient

from ..conftest import login


async def _member(client: AsyncClient, email: str, role: str, groups: list[str]) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    added = await client.post("/api/v1/orgs/northwind/members", json={"email": email, "role": role})
    assert added.status_code in {200, 201}, added.text
    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        user.groups = groups


async def _session(app: Any, email: str) -> AsyncClient:
    other = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await login(other, email)
    return other


async def _decide(app: Any, email: str, item_id: str) -> Any:
    session = await _session(app, email)
    try:
        return await session.post(f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve"})
    finally:
        await session.aclose()


GROUP = "release-captains"


def _workflow(actor: str) -> str:
    return f"""
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: release
  version: 1
initial: waiting
actors:
  captain: {actor}
states:
  waiting: {{display: Waiting for the captain, kind: wait}}
  done: {{display: Done, terminal: true}}
transitions:
  - id: t-ship
    from: waiting
    to: done
    by: captain
"""


async def _waiting_ticket(
    client: AsyncClient, pid: str, yaml: str, *, overdue: bool = False
) -> tuple[str, str]:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    assert (
        await client.put(f"/api/v1/projects/{pid}/workflows/release", json={"yaml": yaml})
    ).status_code == 200
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items", json={"title": "Ship 1.2", "workflow": "release"}
    )
    assert created.status_code == 201, created.text
    item_id = str(created.json()["id"])
    asked = utcnow() - timedelta(hours=5 if overdue else 0)
    async with session_scope() as session:
        row = HumanRequest(
            work_item_id=item_id,
            project_id=pid,
            transition_id="t-ship",
            kind="approval",
            payload={"summary": "Ship?"},
            requested_at=asked,
            due_at=asked + timedelta(hours=4),
        )
        session.add(row)
        await session.flush()
        request_id = row.id
    return item_id, request_id


async def _audit(action: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())
