"""What the usage tests share (ADR 0383): the activity recorded, runs, people and months to compute from."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select


async def activity() -> dict[tuple[str, str], int]:
    """`(e-mail, door) -> actions`, of the whole instance, every month."""
    from tranibor_api.db.models import User
    from tranibor_api.db.models.usage import UsageActivity
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(User.email, UsageActivity.door, UsageActivity.actions).join(
                User, User.id == UsageActivity.user_id
            )
        )
        return {(email, door): actions for email, door, actions in rows.tuples()}


@asynccontextmanager
async def surface(app: Any, browser: AsyncClient, kind: str) -> AsyncIterator[AsyncClient]:
    """A developer surface (`cli`, `editor`) the person signed in to `browser` approved."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        codes = (await client.post("/api/v1/auth/device", json={"client_kind": kind})).json()
        approved = await browser.post(
            f"/api/v1/auth/device/requests/{codes['user_code']}/decision", json={"decision": "approve"}
        )
        assert approved.status_code == 204, approved.text
        grant = "urn:ietf:params:oauth:grant-type:device_code"
        done = await client.post(
            "/api/v1/auth/device/token", json={"grant_type": grant, "device_code": codes["device_code"]}
        )
        assert done.status_code == 200, done.text
        client.headers["Authorization"] = f"Bearer {done.json()['access_token']}"
        yield client


async def org_id_of(slug: str = "northwind") -> str:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str(
            (await session.execute(select(Organization.id).where(Organization.slug == slug))).scalar_one()
        )


async def born(slug: str, at: datetime) -> None:
    """The organisation existed since `at`."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
        row.created_at = at


async def were_active(
    org_id: str, month: date, people: Sequence[tuple[str, str, str | None]], *, service: bool = False
) -> dict[str, str]:
    """`(e-mail, door, department)` active in `month`; the ids of the people, by e-mail."""
    from tranibor_api.db.models import User
    from tranibor_api.db.models.usage import UsageActivity
    from tranibor_api.db.session import session_scope

    ids: dict[str, str] = {}
    async with session_scope(orgs="*") as session:
        for email, door, department in people:
            user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None:
                user = User(email=email, display_name=email, department=department, is_service=service)
                session.add(user)
                await session.flush()
            ids[email] = user.id
            at = datetime(month.year, month.month, 2, 9, tzinfo=UTC)
            session.add(
                UsageActivity(
                    org_id=org_id, month=month, user_id=user.id, door=door, first_at=at, last_at=at, actions=1
                )
            )
    return ids


async def runs(project_id: str, *specs: dict[str, Any]) -> str:
    """Runs on one work item of `project_id`, each `{admitted_at, ended_at, status, backend, ...}`; its id."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        count = len((await session.execute(select(WorkItem.id))).all())
        item = WorkItem(project_id=project_id, tracker_key=f"USE-{count}", title="T", state="ready")
        session.add(item)
        await session.flush()
        for index, spec in enumerate(specs):
            row = {"status": "succeeded", "backend": "claude-code", "started_at": spec["admitted_at"], **spec}
            session.add(
                Run(
                    id=f"{item.id}-{index}",
                    work_item_id=item.id,
                    project_id=project_id,
                    stage_role="implement",
                    **row,
                )
            )
        return str(item.id)
