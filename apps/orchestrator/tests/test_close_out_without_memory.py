"""A work item closes when its memory is down (production, 2026-12-05).

The memory's embeddings answered 429 (no credits left at the model provider), the lesson's write
ended in a `ReadTimeout`, and `close_out` failed on every attempt: a stopped work item stayed waiting
for its approval. The lesson is a courtesy, as a finding's is (`findings.triage_finding`).
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


async def test_close_out_closes_when_the_memory_times_out(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.tracker import close_out

    async def timeout(*_: Any, **__: Any) -> str:
        raise httpx.ReadTimeout("the memory did not answer")

    monkeypatch.setattr(setup.adapters.memory, "write_fact", timeout)

    closed = await close_out({"project_id": setup.project_id, "work_item_id": setup.work_item_id})

    assert closed["closed"] is True
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        assert item.closed_at is not None
