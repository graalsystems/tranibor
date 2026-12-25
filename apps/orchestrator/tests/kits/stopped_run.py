"""A run a person stops, as the API does it: shared by the tests of a run at work and of one that waits."""

from __future__ import annotations

from typing import Any

WHO = "ops@northwind.dev"


async def stop_as_the_api_does(run_id: str, reason: str) -> dict[str, Any]:
    """`POST /runs/{id}/cancel`, as its service plays it: the result written, `run.cancel` audited."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal, Role
    from tranibor_api.services.run_cancel import cancel_run_now

    principal = Principal(user_id="u-ops", email=WHO, org_roles={"northwind": Role.ORG_ADMIN})
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.status in {"queued", "running"}, run and run.status
        stopped = await cancel_run_now(session, principal, run, reason)
        return dict(stopped.result or {})
