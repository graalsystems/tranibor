"""The interpreter asks a person only for the paths still outside the scope (#3262).

At the end of a stage, the interpreter files a `scope_change` request for each entry of the result's
`scope_changes_requested`. A path the API granted during the run (`scope.auto_grant_max_files`) is in the
work item's scope already: a person was asked to approve what had been granted.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


async def _scoped(setup: Fixture, allowed_paths: list[str]) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.allowed_paths = list(allowed_paths)


async def _ask(setup: Fixture, paths: list[str]) -> dict[str, Any]:
    from tranibor_orchestrator.activities.tracker import create_human_request

    return await create_human_request(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-implement",
            "kind": "scope_change",
            "payload": {"paths": paths, "justification": "the section lives there"},
        }
    )


async def _requests() -> list[Any]:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(HumanRequest))).scalars())


async def test_no_request_for_a_path_granted_during_the_run(setup: Fixture) -> None:
    await _scoped(setup, ["src/a.py", "tests/test_a.py", "README.md"])

    created = await _ask(setup, ["README.md"])

    assert created == {"request_id": None, "within_scope": True}
    assert await _requests() == [], "nobody is asked to approve what was granted"


async def test_the_request_asks_only_for_what_is_still_outside(setup: Fixture) -> None:
    await _scoped(setup, ["src/**", "README.md"])

    created = await _ask(setup, ["README.md", "src/b.py", "docs/guide.md"])

    rows = await _requests()
    assert [row.id for row in rows] == [created["request_id"]]
    assert rows[0].payload["paths"] == ["docs/guide.md"]
    assert rows[0].payload["justification"] == "the section lives there"


async def test_a_work_item_without_a_scope_asks_as_before(setup: Fixture) -> None:
    await _scoped(setup, [])

    created = await _ask(setup, ["README.md"])

    rows = await _requests()
    assert [row.id for row in rows] == [created["request_id"]]
    assert rows[0].payload["paths"] == ["README.md"]


async def test_two_open_requests_of_the_step_never_fail_the_activity(setup: Fixture) -> None:
    """Rows filed before the API merged a step's asks: the oldest is answered, the activity does not fail
    ("Multiple rows were found when one or none was required"), and a retry answers the same id."""
    from datetime import timedelta

    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _scoped(setup, ["src/a.py"])
    now = utcnow()
    async with session_scope() as session:
        rows = [
            HumanRequest(
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                transition_id="t-implement",
                kind="scope_change",
                payload={"paths": ["README.md"], "justification": "first"},
                requested_at=now - timedelta(seconds=offset),
            )
            for offset in (0, 1)
        ]
        session.add_all(rows)
        await session.flush()
        oldest = rows[1].id

    first = await _ask(setup, ["README.md", "docs/guide.md"])
    again = await _ask(setup, ["README.md", "docs/guide.md"])

    assert first == again == {"request_id": oldest, "reused": True}
    by_id = {row.id: row for row in await _requests()}
    assert by_id[oldest].payload["paths"] == ["README.md", "docs/guide.md"], "what the result adds joins it"


async def test_the_newer_open_requests_of_the_step_are_closed_as_superseded(setup: Fixture) -> None:
    """The interpreter waits for the oldest; a newer open one, shown to a person by default, took a decision
    the interpreter dropped as stale (LEARNING-22, 2026-12-19). It is closed, superseded by the oldest, and
    what it asked joins the oldest."""
    from datetime import timedelta

    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _scoped(setup, ["src/a.py"])
    now = utcnow()
    async with session_scope() as session:
        older = HumanRequest(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-implement",
            kind="scope_change",
            payload={"paths": ["README.md"], "justification": "first"},
            requested_at=now - timedelta(minutes=5),
        )
        newer = HumanRequest(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-implement",
            kind="scope_change",
            payload={"paths": ["docs/adr/0006-x.md"], "justification": "second"},
            requested_at=now,
        )
        session.add_all([older, newer])
        await session.flush()
        older_id, newer_id = older.id, newer.id

    answered = await _ask(setup, ["README.md"])

    assert answered == {"request_id": older_id, "reused": True}
    by_id = {row.id: row for row in await _requests()}
    assert by_id[older_id].decided_at is None, "the one the interpreter waits for stays open"
    assert by_id[newer_id].decided_at is not None
    assert by_id[newer_id].decided_by == "tranibor"
    assert by_id[newer_id].decision["superseded"].endswith(f"{older_id}, which stays open")
    assert by_id[older_id].payload["paths"] == ["README.md", "docs/adr/0006-x.md"]
