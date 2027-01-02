"""A run's failed memory read is recorded for the project's memory health (#3544).

On an operator's production instance every read timed out for a month: each stage went on with an empty
context pack, as designed, and nothing told it from a memory with nothing to recall. Now each stage that
reads keeps how the read went on the project's `memory_ingestions` row.
"""

from __future__ import annotations

from typing import Any

import pytest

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


@pytest.fixture(autouse=True)
def _no_pause_before_the_second_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_orchestrator.activities import stage_context

    monkeypatch.setattr(stage_context, "STAGE_READ_RETRY_PAUSE_S", 0.0, raising=False)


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
    """The stage's own bound (the policy's `memory.read_timeout_ms` x 10, at least 10 s) raises a bare
    `TimeoutError`, whose message is empty: the record says what was waited for."""
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _seed(setup)
    await _agent(setup, None)

    async def stuck(*args: Any, **kwargs: Any) -> Any:
        raise TimeoutError

    setup.adapters.memory.context_pack = stuck
    await prepare_stage(_plan(setup))
    row = await _row(setup)
    assert row is not None and row.read_failing
    assert row.read_error.startswith("no answer within 10 s"), row.read_error


async def test_a_read_that_answers_on_its_second_attempt_feeds_the_stage_and_is_not_a_failure(
    setup: Fixture,
) -> None:
    """On 2027-01-02 stages of several projects of one deployment started without memory on "no answer
    within 3 s" while the same memories answered minutes later: runs that start together read together, and
    Ecphoria answers them one after another. A stage asks again once before it goes on without what its
    project learnt."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_core.domain import Fact
    from tranibor_orchestrator.activities.stage import prepare_stage

    from .test_agent_memories_at_run import SHARED

    await _seed(setup)
    memory = setup.adapters.memory
    await memory.write_fact(SHARED, Fact(kind="run_lesson", subject="hostguard", content="host guard"))
    await _agent(setup, None)
    original = memory.context_pack
    calls: list[int] = []

    async def busy_once(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError
        return await original(*args, **kwargs)

    memory.context_pack = busy_once
    prepared = await prepare_stage(_plan(setup))
    async with session_scope() as session:
        run = await session.get(Run, prepared["run_id"])
        assert run is not None
        assert "hostguard" in [i["subject"] for i in run.context_pack["memories"]]
    row = await _row(setup)
    assert row is not None and row.read_failing is False and row.read_failure_at is None
    assert len(calls) == 2


async def test_a_read_that_fails_both_attempts_is_recorded_once(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _seed(setup)
    await _agent(setup, None)
    calls: list[int] = []

    async def down(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        raise RuntimeError("memory down")

    setup.adapters.memory.context_pack = down
    await prepare_stage(_plan(setup))
    row = await _row(setup)
    assert len(calls) == 2
    assert row is not None and row.read_error == "RuntimeError: memory down", "the same reason, said once"


async def test_the_stage_s_bound_is_the_adapter_s_own_wait(setup: Fixture) -> None:
    """Ecphoria's client gives up at its own `read_timeout_ms` (2 s): an adapter whose read takes `timeout_s`
    waits as long as the stage does, at least 10 s under the default policy (300 ms x 10 = 3 s)."""
    from tranibor_contracts import ContextPack
    from tranibor_orchestrator.activities.stage import prepare_stage
    from tranibor_orchestrator.activities.stage_context import stage_read_bound

    assert stage_read_bound(300) == 10.0 and stage_read_bound(2000) == 20.0
    await _seed(setup)
    await _agent(setup, None)
    waits: list[float | None] = []

    async def checked(*args: Any, timeout_s: float | None = None) -> ContextPack:
        waits.append(timeout_s)
        return ContextPack.empty(args[1])

    setup.adapters.memory.checked_context_pack = checked
    await prepare_stage(_plan(setup))
    assert waits and set(waits) == {10.0}, waits


async def test_a_stage_that_reads_no_memory_records_nothing(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _seed(setup)
    await _agent(setup, None)
    await _disable_memory(setup)
    await prepare_stage(_plan(setup))
    assert await _row(setup) is None


async def _pack_of_a_plan_stage(setup: Fixture, kind: str) -> tuple[list[str], list[list[str] | None]]:
    """A `plan` stage (its role reads decisions and conventions first) over a memory of one `kind`: the
    kinds of its pack, and the kinds each read asked for."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_core.domain import Fact
    from tranibor_orchestrator.activities.stage import prepare_stage

    from .test_agent_memories_at_run import SHARED

    memory = setup.adapters.memory
    await memory.write_fact(SHARED, Fact(kind=kind, subject="hostguard", content="host guard"))
    await _agent(setup, None)
    asked: list[list[str] | None] = []
    original = memory.context_pack

    async def recorded(*args: Any, **kwargs: Any) -> Any:
        asked.append(args[4] if len(args) > 4 else kwargs.get("kinds"))
        return await original(*args, **kwargs)

    memory.context_pack = recorded
    prepared = await prepare_stage({**_plan(setup), "role": "plan", "transition_id": "t-plan"})
    async with session_scope() as session:
        run = await session.get(Run, prepared["run_id"])
        assert run is not None
        return [i["kind"] for i in run.context_pack["memories"]], asked


async def test_a_memory_with_none_of_the_role_s_kinds_still_feeds_the_stage(setup: Fixture) -> None:
    """On an operator's production instance the project's memory held only findings, ticket summaries and
    run lessons: every `plan` stage, asking for decisions and conventions, read an empty pack."""
    kinds, asked = await _pack_of_a_plan_stage(setup, "finding")
    assert kinds == ["finding"]
    assert asked == [["decision", "convention"], None], "the role's kinds first, then the whole memory"


async def test_a_memory_with_the_role_s_kinds_is_read_once_and_by_them(setup: Fixture) -> None:
    kinds, asked = await _pack_of_a_plan_stage(setup, "decision")
    assert kinds == ["decision"]
    assert asked == [["decision", "convention"]]
