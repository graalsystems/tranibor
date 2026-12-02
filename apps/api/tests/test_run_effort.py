"""A run says the effort it was applied with (S91-24, ADR 0255).

The orchestrator writes `runs.effort` from the model resolution (`auto` for a model that cannot reason);
`GET /runs/{id}` returns it as `effort`, and null for a run that began before it was recorded.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from .kits.demo_history import URL, demo_history_opted_in  # noqa: F401 - the fixture `demo`
from .test_demo_history_run_outputs import _runs, _with_outputs

pytestmark = pytest.mark.usefixtures("demo")


async def test_a_run_returns_the_effort_it_was_applied_with(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    assert (await client.post(URL.format(id=project["id"]), json=_with_outputs())).status_code == 200
    runs = await _runs(client, project)
    implement, verify = runs["implement"]["id"], runs["verify"]["id"]

    assert (await client.get(f"/api/v1/runs/{implement}")).json()["effort"] is None
    async with session_scope() as session:
        await session.execute(update(Run).where(Run.id == implement).values(effort="high"))
    assert (await client.get(f"/api/v1/runs/{implement}")).json()["effort"] == "high"
    assert (await client.get(f"/api/v1/runs/{verify}")).json()["effort"] is None
