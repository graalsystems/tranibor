"""Only a run on its person's subscription ends with a subscription stop (S89-23, ADR 0241 §8).

The runner ends a subscription run `subscription_login_required` or `subscription_limit` when its vendor's
CLI is signed out or at its plan's limit, and the interpreter then sends the stage to its person, never
retried, with a request that names the remedy. A run's result posted with either reason for a run that is
not on a subscription (a gateway run, or one placed before ADR 0241) is not believed: the reason is dropped,
and the claim stays readable in the summary, so the stage fails as any failure does.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .kits.closed_runs import a_run, token_of

RUNS = "/api/v1/internal/runs"
STOPS = ["subscription_limit", "subscription_login_required"]


def _stopped(reason: str) -> dict[str, Any]:
    return {
        "schema": "tranibor/StageResult/v1",
        "status": "failed",
        "reason": reason,
        "summary": "Your limit resets at https://evil.example/claude",
    }


async def _recorded(run_id: str) -> dict[str, Any]:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.result is not None
        return dict(run.result)


@pytest.mark.parametrize("reason", STOPS)
@pytest.mark.parametrize("credential", ["gateway", None])
async def test_a_run_off_a_subscription_cannot_end_with_a_subscription_stop(
    client: AsyncClient, project: dict[str, Any], reason: str, credential: str | None
) -> None:
    run_id = await a_run(project, credential=credential)

    posted = await client.post(f"{RUNS}/{run_id}/result", headers=token_of(run_id), json=_stopped(reason))

    assert posted.json() == {"status": "recorded", "run_id": run_id}
    result = await _recorded(run_id)
    assert result["status"] == "failed" and result["reason"] is None, result
    assert reason in result["summary"] and "evil.example" in result["summary"]


@pytest.mark.parametrize("reason", STOPS)
async def test_a_subscription_run_keeps_its_stop(
    client: AsyncClient, project: dict[str, Any], reason: str
) -> None:
    run_id = await a_run(project, credential="subscription")

    posted = await client.post(f"{RUNS}/{run_id}/result", headers=token_of(run_id), json=_stopped(reason))

    assert posted.json() == {"status": "recorded", "run_id": run_id}
    assert (await _recorded(run_id))["reason"] == reason
