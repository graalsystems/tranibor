"""A run's failed memory read is recorded for the project's memory health (#3544).

On an operator's production instance every read timed out for a month: each stage went on with an empty
context pack, as designed, and nothing told it from a memory with nothing to recall. Now each stage that
reads keeps how the read went on the project's `memory_ingestions` row.
"""

from __future__ import annotations

from typing import Any

from .conftest import Fixture
from .test_agent_memories_at_run import _agent, _disable_memory, _plan, _seed


async def _row(setup: Fixture) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import MemoryIngestionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (
            await session.execute(
                select(MemoryIngestionRecord).where(MemoryIngestionRecord.project_id == setup.project_id)
            )
        ).scalar_one_or_none()


async def test_a_failed_read_is_recorded_with_why_and_a_read_that_answers_clears_it(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _seed(setup)
    await _agent(setup, None)
    memory = setup.adapters.memory
    original = memory.context_pack

    async def down(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("memory down")

    memory.context_pack = down
    await prepare_stage(_plan(setup))
    row = await _row(setup)
    assert row is not None and row.read_failing
    assert row.read_error == "RuntimeError: memory down"
    assert row.failing is False, "the ingestion loop's own state is untouched"

    memory.context_pack = original
    await prepare_stage(_plan(setup, attempt=2))
    row = await _row(setup)
    assert row.read_failing is False and row.read_success_at > row.read_failure_at


async def test_a_read_that_outlasts_the_stage_s_bound_names_it(setup: Fixture) -> None:
    """The stage's own bound (the policy's `memory.read_timeout_ms` x 10) raises a bare `TimeoutError`, whose
    message is empty: the record says what was waited for."""
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _seed(setup)
    await _agent(setup, None)

    async def stuck(*args: Any, **kwargs: Any) -> Any:
        raise TimeoutError

    setup.adapters.memory.context_pack = stuck
    await prepare_stage(_plan(setup))
    row = await _row(setup)
    assert row is not None and row.read_failing
    assert row.read_error.startswith("no answer within 3 s")


async def test_a_stage_that_reads_no_memory_records_nothing(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _seed(setup)
    await _agent(setup, None)
    await _disable_memory(setup)
    await prepare_stage(_plan(setup))
    assert await _row(setup) is None
