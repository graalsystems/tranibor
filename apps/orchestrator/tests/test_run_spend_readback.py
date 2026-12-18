"""A run's spend is read back once the gateway has written it (#3069, ADR 0289 applied to runs).

LiteLLM writes its spend logs in batches, a little after the calls: `collect_spend` read the run key's spend
once, right after the pod ended, and booked 0 tokens for about a third of the runs in production from late
November 2026. When the runner counted the run's tokens (`model.usage`, one line per turn of the agent), the
spend is now read again until the gateway shows the run's calls, or the deadline passes; then the runner's own
count is booked, marked `estimated`. The fake gateway delays a key's spend with `spend_delay_reads`.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture

#: What the runner counted for one turn of the agent (`tranibor_core.subscription_usage`).
TURN = {"models": {"platform/standard": {"tokens_in": 1_000, "tokens_out": 100}}}


@pytest.fixture(autouse=True)
def _short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_orchestrator.config import get_settings

    monkeypatch.setattr(get_settings(), "run_spend_readback_step_s", 0.01)
    monkeypatch.setattr(get_settings(), "run_spend_readback_timeout_s", 2.0)


async def _book(
    setup: Fixture, run_id: str, *, calls: int, counted_turns: int, late_reads: int
) -> dict[str, Any]:
    """A run whose key made `calls` model calls the gateway shows only after `late_reads` reads, whose runner
    journaled `counted_turns` turns; then `collect_spend`."""
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities.outcome import collect_spend

    gateway = setup.adapters.gateway
    gateway.spend_delay_reads = late_reads
    key = await gateway.mint_key({}, 5.0, 600, ["platform/standard"])
    for _ in range(calls):
        gateway.record_usage(key.key_id, tokens_in=1_000, tokens_out=100, model="platform/standard")
    async with session_scope() as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                model="platform/standard",
                status="running",
                gateway_key_id=key.key_id,
                started_at=utcnow(),
                tokens={},
            )
        )
        await session.flush()
        for seq in range(counted_turns):
            session.add(RunEvent(run_id=run_id, seq=900 + seq, type="model.usage", payload=TURN, ts=utcnow()))
    booked = await collect_spend({"project_id": setup.project_id, "run_id": run_id})
    booked["reads"] = gateway.spend_reads[key.key_id]
    booked["revoked"] = key.key_id in gateway.revoked
    return booked


async def _ledger(run_id: str) -> list[tuple[int, int]]:
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(CostLedger).where(CostLedger.run_id == run_id))).scalars()
        return [(row.tokens_in, row.tokens_out) for row in rows]


async def test_a_spend_the_gateway_writes_late_is_waited_for_and_booked(setup: Fixture) -> None:
    booked = await _book(setup, "run-late", calls=3, counted_turns=2, late_reads=3)
    assert booked["reads"] == 4, "read again until the gateway showed the run's calls"
    assert (booked["tokens_in"], booked["tokens_out"], booked["requests"]) == (3_000, 300, 3)
    assert "estimated" not in booked, "the gateway's own figure"
    assert await _ledger("run-late") == [(3_000, 300)], "one line, not one at zero"
    assert booked["revoked"], "the key is revoked after the readback"


async def test_past_the_deadline_the_runner_s_count_is_booked_as_an_estimate(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.config import get_settings

    monkeypatch.setattr(get_settings(), "run_spend_readback_timeout_s", 0.05)
    booked = await _book(setup, "run-never", calls=3, counted_turns=2, late_reads=10_000)
    assert (booked["tokens_in"], booked["tokens_out"]) == (2_000, 200), "the runner's two turns"
    assert booked["estimated"] is True
    assert "requests" not in booked, "the model calls are unknown, not zero"
    assert await _ledger("run-never") == [(2_000, 200)]
    assert booked["revoked"]


async def test_a_run_its_runner_counted_nothing_for_is_read_once(setup: Fixture) -> None:
    """Nothing says such a run made a call: it is not held back, and is booked as the gateway answers."""
    booked = await _book(setup, "run-silent", calls=0, counted_turns=0, late_reads=0)
    assert booked["reads"] == 1 and booked["tokens_in"] == 0 and "estimated" not in booked


async def test_a_run_booked_once_is_not_read_again(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.outcome import collect_spend

    await _book(setup, "run-once", calls=1, counted_turns=1, late_reads=2)
    again = await collect_spend({"project_id": setup.project_id, "run_id": "run-once"})
    assert again["tokens_in"] == 1_000
    assert await _ledger("run-once") == [(1_000, 100)], "one booking per run"
