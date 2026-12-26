"""The first-pass rate is read in a constant number of queries, and the gauges over the whole history are
not recomputed at every metrics pass."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from httpx import AsyncClient
from sqlalchemy import event, func, select


@contextmanager
def _statements() -> Iterator[list[str]]:
    from tranibor_api.db.session import get_engine

    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", count)


def _whole_history(statements: list[str]) -> list[str]:
    """Those that add up every event or every audit entry. A read of one entry, such as the first of a chain
    never signed (ADR 0363, PostgreSQL only), costs the same whatever the history."""
    return [s for s in statements if "run_events" in s or ("audit_log" in s and "count(" in s)]


async def _closed_items(project_id: str, prefix: str, attempts: list[list[tuple[str, int]]]) -> None:
    """One closed work item per entry, with its runs as `(stage role, attempt)`."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        for n, runs in enumerate(attempts):
            item = WorkItem(project_id=project_id, tracker_key=f"{prefix}-{n}", title="t", closed_at=utcnow())
            session.add(item)
            await session.flush()
            for m, (role, attempt) in enumerate(runs):
                session.add(
                    Run(
                        id=f"{prefix}-{n}-{m}",
                        project_id=project_id,
                        work_item_id=item.id,
                        stage_role=role,
                        attempt=attempt,
                        status="succeeded",
                    )
                )


async def _one_item_at_a_time(project_id: str) -> float | None:
    """The reference: the rate as it was computed before, one query per closed work item."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        ids = (
            await session.scalars(
                select(WorkItem.id).where(
                    WorkItem.project_id == project_id,
                    WorkItem.closed_at.is_not(None),
                    WorkItem.imported.is_(False),
                )
            )
        ).all()
        if not ids:
            return None
        good = 0
        for item_id in ids:
            attempts = await session.scalar(
                select(func.max(Run.attempt)).where(
                    Run.work_item_id == item_id, Run.stage_role == "implement"
                )
            )
            good += attempts is None or attempts <= 1
    return round(good / len(ids), 4)


async def test_the_grouped_rate_is_the_one_read_item_by_item(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import first_pass_merge_rate, first_pass_merge_rates

    pid = project["id"]
    async with session_scope() as session:
        assert await first_pass_merge_rate(session, pid) is None
    await _closed_items(
        pid,
        "A",
        [
            [],
            [("implement", 1)],
            [("implement", 1), ("implement", 2)],
            [("verify", 3)],
            [("implement", 1), ("verify", 2)],
            [("implement", 3)],
            [("implement", 2)],
        ],
    )
    expected = await _one_item_at_a_time(pid)
    assert expected == round(4 / 7, 4)
    async with session_scope() as session:
        assert await first_pass_merge_rates(session, [pid, "no-such-project"]) == {pid: expected}


async def test_reading_the_rate_takes_one_query_whatever_the_history(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api import metrics, usage_metrics
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import first_pass_merge_rate

    async def measured(path: str) -> tuple[int, int]:
        async with session_scope() as session:
            with _statements() as one:
                await first_pass_merge_rate(session, project["id"])
        assert len(one) == 1
        with _statements() as page:
            assert (await client.get(path)).status_code == 200
        usage_metrics.forget()  # kept ten minutes: each measure reads the open month again
        with _statements() as refresh:
            await metrics.refresh()
        return len(page), len(refresh)

    path = f"/api/v1/orgs/{project['org']}/projects"
    await _closed_items(project["id"], "A", [[("implement", 1)]])
    before = await measured(path)
    await _closed_items(project["id"], "B", [[("implement", 2)]] * 20)
    assert await measured(path) == before


async def test_the_history_is_recomputed_at_its_own_pace(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api import metrics

    slug = project["slug"]
    await _closed_items(project["id"], "A", [[("implement", 1)]])
    with _statements() as whole:
        first = await metrics.refresh()
    assert len(_whole_history(whole)) == 2
    assert first.runs_total == {("succeeded", ""): 1.0}
    assert first.first_pass[slug] == 1.0

    await _closed_items(project["id"], "B", [[("implement", 2)]])
    with _statements() as light:
        carried = await metrics.refresh(300.0)
    assert not _whole_history(light)
    assert (carried.runs_total, carried.first_pass[slug]) == ({("succeeded", ""): 1.0}, 1.0)
    assert carried.history_at == first.history_at

    again = await metrics.refresh()
    assert again.runs_total == {("succeeded", ""): 2.0}
    assert again.first_pass[slug] == 0.5
