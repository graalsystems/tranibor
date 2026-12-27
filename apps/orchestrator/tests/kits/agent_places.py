# SPDX-License-Identifier: Apache-2.0
"""Organisations with a limit of agents at work, and the runs that take or wait for a place (ADR 0379).

Shared by the tests of the activities and those of the workflows that wait (S110-10).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import func, select
from tranibor_core import utcnow

from ..conftest import Fixture


class Organisations:
    """What an extension holds of each organisation: its limit, and whether it is suspended."""

    def __init__(self) -> None:
        self.limits: dict[str, int | None] = {}
        self.suspended: set[str] = set()


def limited_organisations() -> Iterator[Organisations]:
    """The body of the `organisations` fixture: an extension's admission and limits, taken back at the end."""
    from tranibor_core.admission import (
        AdmissionRefused,
        declare_admission,
        declare_concurrency_limit,
        reset,
    )

    held = Organisations()

    async def active(request: Any) -> None:
        if request.org in held.suspended:
            raise AdmissionRefused(f"organisation {request.org} is suspended")

    declare_admission("suspension", active)
    declare_concurrency_limit("caps", held.limits.get)
    yield held
    reset()


def _plan(setup: Fixture, item: str, attempt: int = 1) -> dict[str, Any]:
    return {
        "project_id": setup.project_id,
        "work_item_id": item,
        "transition_id": "t-implement",
        "role": "implement",
        "actor": "dev",
        "from_state": "ready",
        "to_state": "in_progress",
        "attempt": attempt,
    }


async def _prepare(setup: Fixture, item: str | None = None, attempt: int = 1) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage

    return await stage.prepare_stage(_plan(setup, item or setup.work_item_id, attempt))


async def _item(setup: Fixture, number: int, **values: Any) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(
            project_id=setup.project_id,
            tracker_key=f"northwind/billing-api#{number}",
            title=f"Work item {number}",
            state="ready",
            size="M",
            risk="low",
            **values,
        )
        session.add(item)
        await session.flush()
        return str(item.id)


async def _run(run_id: str) -> Any:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return await session.get(Run, run_id)


async def _set_run(run_id: str, **values: Any) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        for name, value in values.items():
            setattr(run, name, value)


async def _ends(run_id: str) -> None:
    await _set_run(run_id, status="succeeded", ended_at=utcnow())


async def _count(model: Any) -> int:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())
