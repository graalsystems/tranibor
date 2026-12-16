"""A project whose policy has another backend review the code, and who wrote it."""

from __future__ import annotations

from typing import Any

from ..conftest import Fixture


async def set_cross_backend(project_id: str, value: bool) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy, policy_model

    async with session_scope() as session:
        row = await active_policy(session, project_id)
        assert row is not None
        model = policy_model(row)
        model.review.cross_backend = value
        row.json_doc = model.model_dump(mode="json", exclude_none=True)


async def implemented_by(setup: Fixture, backend: str) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(
            Run(
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                attempt=1,
                backend=backend,
                status="succeeded",
            )
        )


def stage_plan(setup: Fixture, role: str, backend: str | None = None) -> dict[str, Any]:
    return {
        "project_id": setup.project_id,
        "work_item_id": setup.work_item_id,
        "transition_id": f"t-{role}",
        "role": role,
        "from_state": "in_progress",
        "to_state": "verifying",
        "actor": "checker",
        "attempt": 1,
        "backend": backend,
        "model_request": "profile:by_size",
    }
