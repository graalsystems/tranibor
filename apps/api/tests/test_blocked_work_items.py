"""A blocked work item does not start, and starts once unblocked when asked to (S96-03, ADR 0308 §2).

`mark_agent_ready` and `resume` on a work item with an open blocker answer 409 naming the blockers and
remember the start; `force` goes past them, audited. `start: true` at birth files it held, the start
remembered. When the last blocker closes as done, `release_dependents` starts or resumes it as the person who
asked, audited under them and said on its timeline; a blocker that ends otherwise drops the start and tells
the responsible person.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

ADMIN = "admin@northwind.dev"


@pytest.fixture
def temporal() -> Iterator[Any]:
    from tranibor_api.temporal import FakeTemporal, set_temporal

    fake = FakeTemporal()
    set_temporal(fake)
    yield fake
    set_temporal(None)


async def _create(client: AsyncClient, project: dict[str, Any], title: str, **body: Any) -> Any:
    response = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": title, "start": False, **body}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _act(client: AsyncClient, item: dict[str, Any], action: str, **body: Any) -> Any:
    return await client.post(f"/api/v1/work-items/{item['id']}/actions", json={"action": action, **body})


async def _row(item: dict[str, Any]) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return await session.get(WorkItem, item["id"])


async def _audit(action: str, target: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == action, AuditLog.target_id == target)
                )
            )
            .scalars()
            .all()
        )


async def _close(item: dict[str, Any], outcome: str) -> Any:
    """Closes `item` as the orchestrator's `close_out` does, and releases what waited for it."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.work_item_dependencies import release_dependents
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.closed_at = row.closed_at or utcnow()
        return await release_dependents(session, row, outcome)


async def _timeline(client: AsyncClient, item: dict[str, Any]) -> list[str]:
    page = await client.get(f"/api/v1/work-items/{item['id']}/timeline")
    assert page.status_code == 200, page.text
    return [entry["title"] for entry in page.json()["items"]]


async def test_a_blocked_start_is_409_names_its_blockers_and_is_remembered(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    first = await _create(client, project, "First")
    second = await _create(client, project, "Second")
    third = await _create(client, project, "Third", blocked_by=[second["tracker_key"], first["tracker_key"]])
    refused = await _act(client, third, "mark_agent_ready")
    assert refused.status_code == 409, refused.text
    problem = refused.json()
    assert problem["blocked_by"] == [first["tracker_key"], second["tracker_key"]]
    assert problem["start_when_unblocked"] is True
    assert f"waits for {first['tracker_key']}, {second['tracker_key']}, still open" in problem["detail"]
    assert temporal.started == {}, "nothing started"
    # Remembered, though the request answered 409.
    read = (await client.get(f"/api/v1/work-items/{third['id']}")).json()
    assert read["start_when_unblocked"] is True and read["temporal_wf_id"] is None
    (asked,) = await _audit("workitem.start_when_unblocked", third["id"])
    assert asked.payload["asked"] == "mark_agent_ready"
    assert any("start asked while it waits for" in title for title in await _timeline(client, third))


async def test_force_goes_past_the_blockers_and_is_audited(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    first = await _create(client, project, "First")
    second = await _create(client, project, "Second", blocked_by=[first["tracker_key"]])
    assert (await _act(client, second, "mark_agent_ready")).status_code == 409
    forced = await _act(client, second, "mark_agent_ready", force=True)
    assert forced.status_code == 202, forced.text
    assert len(temporal.started) == 1
    (audited,) = await _audit("workitem.force", second["id"])
    assert audited.payload == {"asked": "mark_agent_ready", "blocked_by": [first["tracker_key"]]}
    # Made now: nothing waits any more.
    assert (await _row(second)).start_when_unblocked is None


async def test_an_unblocked_work_item_starts_as_before(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    first = await _create(client, project, "First")
    second = await _create(client, project, "Second", blocked_by=[first["tracker_key"]])
    await _close(first, "success")
    started = await _act(client, second, "mark_agent_ready")
    assert started.status_code == 202, started.text
    assert len(temporal.started) == 1 and await _audit("workitem.force", second["id"]) == []


async def test_a_resume_while_blocked_is_409_and_remembered(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    first = await _create(client, project, "First")
    second = await _create(client, project, "Second", start=True)
    assert (await _act(client, second, "pause", reason="hold")).status_code == 202
    patched = await client.patch(f"/api/v1/work-items/{second['id']}", json={"blocked_by": [first["id"]]})
    assert patched.status_code == 200, patched.text
    refused = await _act(client, second, "resume")
    assert refused.status_code == 409 and "it resumes by itself" in refused.json()["detail"]
    assert not any(signal[2].get("action") == "resume" for signal in temporal.signals)
    row = await _row(second)
    assert row.paused is True and row.start_when_unblocked["action"] == "resume"
    # Done: it is resumed, as the person who asked.
    released = await _close(first, "success")
    assert released.starts == [] and [r["control"]["action"] for r in released.resumes] == ["resume"]
    assert released.resumes[0]["control"]["by"] == ADMIN
    row = await _row(second)
    assert row.paused is False and row.start_when_unblocked is None
    assert "resumed: " + first["tracker_key"] + " is done" in await _timeline(client, second)


async def test_start_true_at_birth_files_it_held_until_its_blockers_are_done(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    first = await _create(client, project, "First")
    second = await _create(client, project, "Second")
    third = await _create(
        client, project, "Third", start=True, blocked_by=[first["tracker_key"], second["tracker_key"]]
    )
    assert third["start_when_unblocked"] is True and third["temporal_wf_id"] is None
    assert temporal.started == {} and (await _row(third)).start_held is True
    # The first done: the second is still open, nothing starts.
    assert not await _close(first, "success")
    assert (await _row(third)).start_when_unblocked is not None
    # The last done: it starts, as the person who asked, audited under them and said on its timeline.
    released = await _close(second, "success")
    assert [start["input"]["work_item_id"] for start in released.starts] == [third["id"]]
    row = await _row(third)
    assert row.temporal_wf_id == released.starts[0]["id"] and row.start_held is False
    assert row.start_when_unblocked is None
    async with session_scope(orgs="*") as session:
        admin = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
    (audited,) = await _audit("workitem.mark_agent_ready", third["id"])
    assert audited.actor_id == admin.id and audited.payload["by_platform"] is True
    assert f"started: {second['tracker_key']} is done" in await _timeline(client, third)
    # Replayed (an activity retried): nothing is started twice.
    assert not await _close(second, "success")


async def test_start_true_with_force_starts_at_birth(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    first = await _create(client, project, "First")
    second = await _create(
        client, project, "Second", start=True, force=True, blocked_by=[first["tracker_key"]]
    )
    assert second["temporal_wf_id"] is not None and second["start_when_unblocked"] is False
    (audited,) = await _audit("workitem.force", second["id"])
    assert audited.payload["blocked_by"] == [first["tracker_key"]]


async def test_a_blocker_that_ends_abandoned_starts_nothing_and_tells_the_responsible_person(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    first = await _create(client, project, "First")
    second = await _create(
        client, project, "Second", start=True, blocked_by=[first["tracker_key"]], responsible="me"
    )
    released = await _close(first, "cancelled")
    assert not released
    row = await _row(second)
    assert row.temporal_wf_id is None and row.start_when_unblocked is None
    async with session_scope(orgs="*") as session:
        (notice,) = (await session.execute(select(PersonalNotice))).scalars().all()
    assert notice.kind == "dependency_abandoned" and notice.user_id == row.responsible_user_id
    assert notice.reference == f"{second['id']}:{first['id']}"
    assert notice.payload["title"] == "A work item will not start by itself"
    assert any(
        title.startswith("the start asked will not be made") for title in await _timeline(client, second)
    )
    assert temporal.started == {}


async def test_clearing_what_it_waits_for_drops_the_start_that_waited(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    first = await _create(client, project, "First")
    second = await _create(client, project, "Second", start=True, blocked_by=[first["tracker_key"]])
    assert second["start_when_unblocked"] is True
    cleared = await client.patch(f"/api/v1/work-items/{second['id']}", json={"blocked_by": []})
    assert cleared.status_code == 200 and cleared.json()["start_when_unblocked"] is False
    # Nothing blocks it: a person starts it by hand.
    assert (await _act(client, second, "mark_agent_ready")).status_code == 202
    assert len(temporal.started) == 1


async def _hold_for_origin(finding: dict[str, Any], origin: dict[str, Any]) -> bool:
    """Holds `finding` behind `origin` as `triage_finding` does for a finding's work item (ADR 0308 §8)."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.work_item_dependencies import hold_for_origin

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, finding["id"])
        source = await session.get(WorkItem, origin["id"])
        assert item is not None and source is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        return await hold_for_origin(session, project, item, source, by="finding:f-1")


async def test_a_finding_waits_for_the_open_work_item_it_was_found_in_and_starts_when_it_is_done(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    """A finding about code only its origin's branch held started at once, and its
    agent asked a person where to read that code. It now waits for its origin, and the platform starts it."""
    origin = await _create(client, project, "Origin")
    finding = await _create(client, project, "Finding")
    assert await _hold_for_origin(finding, origin) is True
    row = await _row(finding)
    assert row.start_held is True and row.start_when_unblocked["by"] == "platform"
    read = (await client.get(f"/api/v1/work-items/{finding['id']}")).json()
    assert [blocker["tracker_key"] for blocker in read["blocked_by"]] == [origin["tracker_key"]]
    assert any(
        title.startswith("start asked while it waits for") for title in await _timeline(client, finding)
    )

    released = await _close(origin, "success")
    assert [start["input"]["work_item_id"] for start in released.starts] == [finding["id"]]
    row = await _row(finding)
    assert row.temporal_wf_id == released.starts[0]["id"] and row.start_held is False
    (audited,) = await _audit("workitem.mark_agent_ready", finding["id"])
    assert audited.actor_id is None and audited.actor_kind == "system"
    assert f"started: {origin['tracker_key']} is done" in await _timeline(client, finding)


async def test_a_finding_starts_even_when_its_origin_is_abandoned(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    """The hold only orders the finding after its origin: an abandoned origin leaves nothing held forever."""
    origin = await _create(client, project, "Origin")
    finding = await _create(client, project, "Finding")
    assert await _hold_for_origin(finding, origin) is True
    released = await _close(origin, "cancelled")
    assert [start["input"]["work_item_id"] for start in released.starts] == [finding["id"]]
    assert f"started: {origin['tracker_key']} ended" in await _timeline(client, finding)


async def test_a_finding_of_a_closed_work_item_is_not_held(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    origin = await _create(client, project, "Origin")
    finding = await _create(client, project, "Finding")
    await _close(origin, "success")
    assert await _hold_for_origin(finding, origin) is False
    row = await _row(finding)
    assert row.start_when_unblocked is None
    read = (await client.get(f"/api/v1/work-items/{finding['id']}")).json()
    assert read["blocked_by"] == []
