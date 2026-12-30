# SPDX-License-Identifier: Apache-2.0
"""A work item waits for a work item of another project (S111-02, ADR 0390 §2).

An infrastructure project had to prepare a domain name before another project's release, and nothing could say
so: a dependency stayed within one project. `blocked_by` now takes the id or the key of a work item of another
project of the organisation the caller can read. What the readers of the waiting work item are not told, and
what a confidential project or a personal space keeps to itself, is tested here too.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.confidential_project import ADMIN, CONTRIBUTOR, KEEPER, clients, payroll

__all__ = ["clients", "payroll"]  # fixtures, used by name


@pytest.fixture
def temporal() -> Iterator[Any]:
    from tranibor_api.temporal import FakeTemporal, set_temporal

    fake = FakeTemporal()
    set_temporal(fake)
    yield fake
    set_temporal(None)


async def _project(client: AsyncClient, slug: str) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": slug, "name": slug.title(), "config": {"slug": slug, "org": "northwind"}},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _file(client: AsyncClient, project: dict[str, Any], title: str, **body: Any) -> Any:
    return await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": title, "start": False, **body}
    )


async def _create(client: AsyncClient, project: dict[str, Any], title: str, **body: Any) -> dict[str, Any]:
    response = await _file(client, project, title, **body)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _read(client: AsyncClient, item: dict[str, Any]) -> dict[str, Any]:
    response = await client.get(f"/api/v1/work-items/{item['id']}")
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _wait(client: AsyncClient, item: dict[str, Any], *refs: str) -> Any:
    return await client.patch(f"/api/v1/work-items/{item['id']}", json={"blocked_by": list(refs)})


async def _titles(client: AsyncClient, item: dict[str, Any]) -> list[str]:
    page = await client.get(f"/api/v1/work-items/{item['id']}/timeline")
    assert page.status_code == 200, page.text
    return [entry["title"] for entry in page.json()["items"]]


async def _notices() -> list[str]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(PersonalNotice.kind))).scalars())


async def test_a_work_item_waits_for_another_project_s_by_id_or_by_key(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    ops = await _project(client, "platform-ops")
    domain = await _create(client, ops, "Open the domain for the merger")
    own = await _create(client, project, "Write the release")

    by_key = await _create(client, project, "Ship", blocked_by=[domain["tracker_key"], own["id"]])
    by_id = await _create(client, project, "Ship again", blocked_by=[domain["id"]])

    assert by_key["blocked"] is True
    assert [b["tracker_key"] for b in by_key["blocked_by"]] == [own["tracker_key"], domain["tracker_key"]], (
        "its project's first"
    )
    (told,) = by_id["blocked_by"]
    assert told == {
        "id": domain["id"],
        "tracker_key": domain["tracker_key"],
        "project_slug": "platform-ops",
        "title": "A work item of another project",
        "closed": False,
    }, "its readers may not be the other project's: its title stays there"
    listed = await client.get(f"/api/v1/projects/{project['id']}/work-items")
    assert "Open the domain" not in listed.text


async def test_the_start_asked_is_made_when_the_other_project_s_work_item_is_done(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.work_item_dependencies import release_dependents
    from tranibor_core import utcnow

    ops = await _project(client, "platform-ops")
    domain = await _create(client, ops, "Open the domain")
    ship = await _create(client, project, "Ship", blocked_by=[domain["id"]], start=True)
    assert ship["start_when_unblocked"] is True and temporal.started == {}
    refused = await client.post(
        f"/api/v1/work-items/{ship['id']}/actions", json={"action": "mark_agent_ready"}
    )
    assert refused.status_code == 409 and refused.json()["blocked_by"] == [domain["tracker_key"]]

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, domain["id"])
        assert row is not None
        row.closed_at = utcnow()
        released = await release_dependents(session, row, "success")

    (start,) = released.starts
    assert start["input"]["project_slug"] == "billing-api", "its own project's interpreter"
    assert (await _read(client, ship))["blocked"] is False
    assert f"started: {domain['tracker_key']} is done" in await _titles(client, ship)


async def test_a_cycle_through_two_projects_is_refused(client: AsyncClient, project: dict[str, Any]) -> None:
    ops = await _project(client, "platform-ops")
    a = await _create(client, project, "A")
    b = await _create(client, ops, "B", blocked_by=[a["id"]])
    c = await _create(client, ops, "C", blocked_by=[b["id"]])

    refused = await _wait(client, a, c["id"])

    assert refused.status_code == 422, refused.text
    chain = f"{c['tracker_key']} → {b['tracker_key']} → {a['tracker_key']}"
    assert chain in refused.json()["detail"]
    assert (await _read(client, a))["blocked_by"] == []


async def test_a_key_two_other_projects_hold_is_named_by_id(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("one", "two"):
            other = await _project(client, slug)
            session.add(WorkItem(project_id=other["id"], tracker_key="northwind/shared#4", title=slug))
    refused = await _file(client, project, "T", blocked_by=["northwind/shared#4"])
    assert refused.status_code == 422, refused.text
    assert "in several projects (one, two): name it by its id" in refused.json()["detail"]


async def test_another_organisation_s_work_item_is_unknown(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Organization, Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = Organization(slug="contoso", name="Contoso")
        session.add(org)
        await session.flush()
        theirs = Project(org_id=org.id, slug="ledger", name="Ledger", status="active", config={})
        session.add(theirs)
        await session.flush()
        item = WorkItem(project_id=theirs.id, tracker_key="LEDGER-1", title="Theirs")
        session.add(item)
        await session.flush()
        item_id = item.id
    for ref in ("LEDGER-1", item_id):
        refused = await _file(client, project, "T", blocked_by=[ref])
        assert refused.status_code == 422 and "names no work item" in refused.json()["detail"], refused.text


async def test_a_project_the_caller_may_not_read_answers_as_an_unknown_one(
    clients: dict[str, AsyncClient], admin: str
) -> None:
    """A person whose only role is on one project names another's work item: the answer is an unknown one's.
    What someone else made wait is kept when they change the rest of the list."""
    boss = clients[ADMIN]
    mine, other = await _project(boss, "mine"), await _project(boss, "other")
    elsewhere = await _create(boss, other, "Elsewhere")
    first = await _create(boss, mine, "First")
    waiting = await _create(boss, mine, "Waiting", blocked_by=[elsewhere["id"]])
    outsider = clients[CONTRIBUTOR]
    for body in (
        {"email": CONTRIBUTOR, "role": "member"},
        {"email": CONTRIBUTOR, "role": "contributor", "project_slug": "mine"},
    ):
        added = await boss.post("/api/v1/orgs/northwind/members", json=body)
        assert added.status_code in (200, 201), added.text
    assert (await outsider.get(f"/api/v1/work-items/{elsewhere['id']}")).status_code in (403, 404)

    said = []
    for ref in (elsewhere["id"], elsewhere["tracker_key"], "NOPE-1"):
        refused = await _file(outsider, mine, "T", blocked_by=[ref])
        assert refused.status_code == 422, refused.text
        said.append(refused.json()["detail"].replace(ref, "REF"))
    assert len(set(said)) == 1, "nothing tells one from the other"

    kept = await _wait(outsider, waiting, first["tracker_key"], elsewhere["tracker_key"])
    assert kept.status_code == 200, kept.text
    assert [b["id"] for b in kept.json()["blocked_by"]] == [first["id"], elsewhere["id"]]


async def test_a_confidential_project_is_waited_for_only_within_it(
    clients: dict[str, AsyncClient], payroll: dict[str, str], admin: str
) -> None:
    """Even one of its members may not name its work item elsewhere: everyone there would read the key. Its
    own work items may wait for a shared project's, which does not say who waits for it."""
    boss, keeper = clients[ADMIN], clients[KEEPER]
    shared = await _project(boss, "shared")
    added = await boss.post(
        "/api/v1/orgs/northwind/members",
        json={"email": KEEPER, "role": "contributor", "project_slug": "shared"},
    )
    assert added.status_code in (200, 201), added.text
    refused = await _file(keeper, shared, "T", blocked_by=["PAY-1"])
    assert refused.status_code == 422, refused.text

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        payroll_id = (await session.execute(select(Project.id).where(Project.slug == "payroll"))).scalar_one()
    open_one = await _create(boss, shared, "Open the account")
    inside = await _create(keeper, {"id": payroll_id}, "Pay", blocked_by=[open_one["id"]])
    assert inside["blocked"] is True


async def test_a_personal_space_is_waited_for_only_within_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """Its owner may not name its work item in a shared project, whose readers would read the key; what is in
    the space may wait for the shared project's."""
    from .kits.org_spaces import space_of_member

    space_id, _ = await space_of_member(ADMIN)
    note = await _create(client, {"id": space_id}, "My note")
    refused = await _file(client, project, "T", blocked_by=[note["id"]])
    assert refused.status_code == 422, refused.text
    shared = await _create(client, project, "Shared")
    mine = await _create(client, {"id": space_id}, "Mine", blocked_by=[shared["id"]])
    assert [b["project_slug"] for b in mine["blocked_by"]] == ["billing-api"]


async def test_a_project_that_becomes_confidential_is_no_longer_waited_for_elsewhere(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    ops = await _project(client, "platform-ops")
    domain = await _create(client, ops, "Open the domain")
    ship = await _create(client, project, "Ship", blocked_by=[domain["id"]], start=True)
    await _create(client, ops, "After", blocked_by=[domain["id"]])

    marked = await client.patch(f"/api/v1/projects/{ops['id']}", json={"confidential": True})
    assert marked.status_code == 200, marked.text

    read = await _read(client, ship)
    assert (read["blocked_by"], read["blocked"], read["start_when_unblocked"]) == ([], False, False)
    assert temporal.started == {}, "nothing starts by itself"
    assert any("can no longer be waited for from this project" in t for t in await _titles(client, ship))
    assert "dependency_abandoned" in await _notices(), "who asked is told"
    after = await client.get(f"/api/v1/projects/{ops['id']}/work-items")
    (own,) = [item for item in after.json()["items"] if item["title"] == "After"]
    assert own["blocked"] is True, "its own work items still wait for one another"


async def test_erasing_a_project_leaves_no_start_waiting_for_it(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    ops = await _project(client, "platform-ops")
    domain = await _create(client, ops, "Open the domain")
    ship = await _create(client, project, "Ship", blocked_by=[domain["id"]], start=True)
    assert (await client.delete(f"/api/v1/projects/{ops['id']}")).status_code == 204

    erased = await client.post(f"/api/v1/projects/{ops['id']}/erase", json={"confirm": "platform-ops"})

    assert erased.status_code == 200, erased.text
    read = await _read(client, ship)
    assert (read["blocked_by"], read["start_when_unblocked"]) == ([], False)
    assert "dependency_abandoned" in await _notices()
