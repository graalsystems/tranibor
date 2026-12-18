# SPDX-License-Identifier: Apache-2.0
"""Workflow definitions, an interpreter and its status, for the migration tests (ADR 0031, ADR 0308)."""

from __future__ import annotations

import asyncio
import pathlib
from typing import Any

from ..conftest import Fixture

#: Where a recorded history is archived for `tests/replay`.
HISTORIES = pathlib.Path(__file__).resolve().parents[4] / "tests" / "replay" / "histories"


async def define(setup: Fixture, document: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """A definition in the database, and what the API would send of it in the signal."""
    from tranibor_api.db.models import WorkflowDef
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import Workflow

    model = Workflow.model_validate(document)
    signal = model.model_dump(mode="json", by_alias=True, exclude_none=True)
    async with session_scope() as session:
        row = WorkflowDef(
            project_id=setup.project_id,
            name=model.metadata.name,
            version=model.metadata.version,
            source="platform",
            yaml="",
            json_doc=signal,
            checksum=f"sha256:{model.metadata.name}",
            is_active=True,
        )
        session.add(row)
        await session.flush()
        return row.id, signal


async def start(env: Any, setup: Fixture) -> Any:
    return await env.client.start_workflow(
        "WorkflowInterpreter",
        {
            "project_id": setup.project_id,
            "project_slug": setup.project_slug,
            "work_item_id": setup.work_item_id,
            "tracker_key": setup.tracker_key,
        },
        id=f"wi-{setup.project_slug}-migration",
        task_queue="test",
    )


async def wait_for(handle: Any, predicate: Any, what: str) -> dict[str, Any]:
    for _ in range(600):
        status = await handle.query("status")
        if predicate(status):
            return dict(status)
        await asyncio.sleep(0.1)
    raise AssertionError(f"{what}: never true (status: {await handle.query('status')})")
