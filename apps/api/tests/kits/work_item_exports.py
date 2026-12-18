# SPDX-License-Identifier: Apache-2.0
"""What the tests of a work item's exports share: a Markdown output, a run that reports it, and the store."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore

from .artifacts import _run, _work_item

REPORT = (
    "# Quarterly review\n\nRevenue grew on the ZEBRAQUOKKA line.\n\n"
    "# Figures\n\n| Year | Revenue |\n|---|---|\n| 2025 | 12 |\n| 2026 | 19 |\n"
)


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


async def _reported(
    client: AsyncClient, project: dict[str, Any], outputs: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """A work item whose run answered with these inline outputs, and where its artifacts are read."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import record_inline_outputs

    item = await _work_item(client, project)
    await _run(item, project, "run-write", "write")
    async with session_scope() as session:
        work_item = await session.get(WorkItem, item["id"])
        run = await session.get(Run, "run-write")
        owner = await session.get(Project, project["id"])
        assert work_item is not None and run is not None and owner is not None
        recorded = await record_inline_outputs(
            session, org_id=owner.org_id, item=work_item, run=run, outputs=outputs
        )
        assert len(recorded) == len(outputs)
    return item, f"/api/v1/work-items/{item['id']}/artifacts"
