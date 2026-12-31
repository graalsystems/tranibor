"""An open work item of a shared project always has a responsible person (S89-98, ADR 0403).

The project says who: its tech lead by default, or its maintainers in turn. The rule only offers. What is
refused, released, left by someone who leaves or not accepted in time goes to the tech lead; the sweep gives
what nobody holds. Someone the rule named and who has not accepted keeps nobody from taking the item, is not
excluded from an approval, and is told after the person who started the work.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, update
from tranibor_core import utcnow
from tranibor_testkit.api import without_postgres

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user
from .kits.spaces import become_space
from .test_work_item_responsible_at_birth import _create, _history, _holder, _user_id

ADA, GRACE, LEA = "ada@northwind.dev", "grace@northwind.dev", "lea@northwind.dev"


async def _rule(client: AsyncClient, project: dict[str, Any], **responsibility: Any) -> Any:
    await as_user(client, ADMIN)
    config = (await client.get(f"/api/v1/projects/{project['id']}")).json()["config"]
    return await client.patch(
        f"/api/v1/projects/{project['id']}", json={"config": {**config, "responsibility": responsibility}}
    )


async def _born(client: AsyncClient, project: dict[str, Any], **body: Any) -> str:
    created = await _create(client, project, **body)
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _gesture(client: AsyncClient, item: str, verb: str, body: dict[str, Any] | None = None) -> Any:
    return await client.post(f"/api/v1/work-items/{item}/responsible/{verb}", json=body or {})


async def _set(item: str, **values: Any) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(WorkItem).where(WorkItem.id == item).values(**values))


async def _administrator_only(project: dict[str, Any]) -> None:
    """Whoever creates a project owns it: here the administrator keeps the organisation's role alone."""
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(delete(Membership).where(Membership.project_id == project["id"]))


NOBODY = {
    "responsible_user_id": None,
    "responsible_state": None,
    "responsible_since": None,
    "responsible_source": None,
}


async def _readiness(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    answer = await client.get(f"/api/v1/projects/{project['id']}/readiness")
    assert answer.status_code == 200, answer.text
    return {item["id"]: item for item in answer.json()["items"] if item["section"] == "people"}


# ───────────────────────────── who the tech lead is ─────────────────────────────


async def test_the_tech_lead_is_the_oldest_owner_then_an_administrator_unless_the_project_names_one(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await as_user(client, ADMIN)
    await _administrator_only(project)
    assert await _holder(await _born(client, project)) == (ADMIN, "offered", "default"), "no owner: an admin"
    assert "longest-standing" in (await _readiness(client, project))["people-tech-lead"]["detail"]

    await add_member(client, ADA, "project_owner", project["slug"])
    await add_member(client, GRACE, "project_owner", project["slug"])
    assert await _holder(await _born(client, project)) == (ADA, "offered", "default"), "the oldest owner"

    assert (await _rule(client, project, tech_lead=GRACE.upper())).status_code == 200
    assert await _holder(await _born(client, project)) == (GRACE, "offered", "default"), "the one it names"
    named = (await _readiness(client, project))["people-tech-lead"]
    assert named["state"] == "done" and GRACE in named["detail"]


async def test_a_tech_lead_who_leaves_has_a_successor_at_once(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _administrator_only(project)
    await add_member(client, ADA, "project_owner", project["slug"])
    await add_member(client, GRACE, "project_owner", project["slug"])
    await _rule(client, project, tech_lead=GRACE)
    item = await _born(client, project)
    grace = await _user_id(GRACE)
    gone = await client.delete(f"{ORG}/members/{grace}", params={"project": project["slug"]})
    assert gone.status_code == 204, gone.text
    assert await _holder(item) == (ADA, "offered", "default")
    assert (await _history(item))[-1] == ("release", await _user_id(ADA), "offered", "default", "system")
    lead = (await _readiness(client, project))["people-tech-lead"]
    assert lead["state"] == "check" and GRACE in lead["detail"] and ADA in lead["detail"]


async def test_a_project_cannot_name_someone_who_may_not_be_its_tech_lead(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await add_member(client, ADA, "contributor", project["slug"])
    for who in (ADA, "stranger@elsewhere.dev"):
        refused = await _rule(client, project, tech_lead=who)
        assert refused.status_code == 422 and "cannot be the tech lead" in refused.text, refused.text
    for wrong in ({"rule": "nobody"}, {"accept_within_hours": 0}, {"tech_lead": "not an address"}):
        assert (await _rule(client, project, **wrong)).status_code == 422, wrong


# ───────────────────────────── the maintainers in turn ─────────────────────────────


async def test_the_maintainers_in_turn_take_the_next_one_each(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _administrator_only(project)
    await add_member(client, ADA, "project_owner", project["slug"])
    await add_member(client, GRACE, "approver", project["slug"])
    await add_member(client, LEA, "contributor", project["slug"])
    assert (await _rule(client, project, rule="maintainers_in_turn")).status_code == 200
    given = [(await _holder(await _born(client, project)))[0] for _ in range(4)]
    assert given == [ADA, GRACE, ADA, GRACE], "never a contributor, never twice the same in a row"

    # Grace closes hers: she holds the fewest, so the next two are hers.
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(WorkItem)
            .where(WorkItem.responsible_user_id == await _user_id(GRACE))
            .values(closed_at=utcnow())
        )
    given = [(await _holder(await _born(client, project)))[0] for _ in range(3)]
    assert given == [GRACE, GRACE, ADA]


async def test_in_turn_without_a_maintainer_is_the_tech_lead(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _administrator_only(project)
    await _rule(client, project, rule="maintainers_in_turn")
    assert await _holder(await _born(client, project)) == (ADMIN, "offered", "default")


# ───────────────────────────── free to take, and never empty again ─────────────────────────────


async def test_what_the_rule_gave_is_free_to_take_and_listed_as_such(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await add_member(client, ADA, "contributor")
    await as_user(client, ADMIN)
    free, taken = await _born(client, project), await _born(client, project)
    await as_user(client, ADA)
    claimed = await _gesture(client, taken, "claim")
    assert claimed.status_code == 200, claimed.text
    assert await _holder(taken) == (ADA, "accepted", "claim")
    listed = await client.get(f"/api/v1/projects/{project['id']}/work-items", params={"responsible": "none"})
    assert [item["id"] for item in listed.json()["items"]] == [free]

    # Whoever the rule named takes charge with the same gesture, from their own session.
    await as_user(client, ADMIN)
    assert (await _gesture(client, free, "claim")).status_code == 200
    assert await _holder(free) == (ADMIN, "accepted", "claim")


async def test_a_tech_lead_who_releases_what_they_accepted_stays_offered_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await as_user(client, ADMIN)
    item = await _born(client, project)
    assert (await _gesture(client, item, "accept")).status_code == 200
    assert (await _gesture(client, item, "release")).status_code == 200
    assert await _holder(item) == (ADMIN, "offered", "default")
    again = await _gesture(client, item, "release")
    assert again.status_code == 409 and again.json()["code"] == "tech_lead_answers"
    await add_member(client, ADA, "contributor")
    await as_user(client, ADMIN)
    handed = await _gesture(client, item, "offer", {"to": ADA, "reason": "you know this part"})
    assert handed.status_code == 200, "they hand it over instead"


# ───────────────────────────── the sweep ─────────────────────────────


async def test_the_sweep_gives_what_nobody_holds_once(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.services import default_responsible

    await as_user(client, ADMIN)
    old, closed, evaluated, trial = [await _born(client, project) for _ in range(4)]
    for item in (old, closed, evaluated, trial):
        await _set(item, **NOBODY)
    await _set(closed, closed_at=utcnow())
    await _set(evaluated, created_by="eval")
    await _set(trial, state="trial")
    assert "1 open work item" in (await _readiness(client, project))["people-unheld"]["detail"]

    assert await default_responsible.sweep() == {"given": 1, "expired": 0}
    assert await _holder(old) == (ADMIN, "offered", "default")
    assert (await _history(old))[-1][0] == "default"
    for item in (closed, evaluated, trial):
        assert await _holder(item) == (None, None, None)
    assert await default_responsible.sweep() == {"given": 0, "expired": 0}
    assert "people-unheld" not in await _readiness(client, project)


async def test_an_offer_nobody_accepted_in_time_goes_to_the_tech_lead(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.services import default_responsible

    await add_member(client, ADA, "contributor")
    await as_user(client, ADMIN)
    waiting, accepted, leads = [await _born(client, project) for _ in range(3)]
    for item in (waiting, accepted):
        await _gesture(client, item, "offer", {"to": ADA, "reason": "yours"})
    await as_user(client, ADA)
    await _gesture(client, accepted, "accept")

    now = utcnow()
    assert await default_responsible.sweep(now + timedelta(hours=23)) == {"given": 0, "expired": 0}
    assert await default_responsible.sweep(now + timedelta(hours=25)) == {"given": 0, "expired": 1}
    assert await _holder(waiting) == (ADMIN, "offered", "default")
    assert (await _history(waiting))[-1][0] == "expire"
    assert (await _holder(accepted))[:2] == (ADA, "accepted"), "what someone accepted is theirs"
    assert len(await _history(leads)) == 1, "the tech lead's own offer does not expire"


async def test_the_delay_is_the_projects(client: AsyncClient, admin: str, project: dict[str, Any]) -> None:
    from tranibor_api.services import default_responsible

    await add_member(client, ADA, "contributor")
    assert (await _rule(client, project, accept_within_hours=72)).status_code == 200
    item = await _born(client, project, responsible=ADA)
    now = utcnow()
    assert (await default_responsible.sweep(now + timedelta(hours=71)))["expired"] == 0
    assert (await default_responsible.sweep(now + timedelta(hours=73)))["expired"] == 1
    assert await _holder(item) == (ADMIN, "offered", "default")


async def test_one_project_that_fails_does_not_stop_the_others(
    client: AsyncClient, admin: str, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import default_responsible

    from .agent_scopes_kit import make_project

    other = await make_project(client, "second")
    items = [await _born(client, project), await _born(client, other)]
    for item in items:
        await _set(item, **NOBODY)
    real = default_responsible._sweep_some

    async def one_fails(session: Any, row: Any, now: Any, ids: list[str]) -> dict[str, int]:
        if row.id == project["id"]:
            raise RuntimeError("broken")
        return await real(session, row, now, ids)

    monkeypatch.setattr(default_responsible, "_sweep_some", one_fails)
    assert await default_responsible.sweep() == {"given": 1, "expired": 0}
    assert await _holder(items[1]) == (ADMIN, "offered", "default")


async def test_a_long_list_is_given_a_few_at_a_time_and_not_read_again(
    client: AsyncClient, admin: str, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import default_responsible

    items = [await _born(client, project) for _ in range(5)]
    for item in items:
        await _set(item, **NOBODY)
    sizes: list[int] = []
    real = default_responsible._sweep_some

    async def counted(session: Any, row: Any, now: Any, ids: list[str]) -> dict[str, int]:
        sizes.append(len(ids))
        return await real(session, row, now, ids)

    monkeypatch.setattr(default_responsible, "_sweep_some", counted)
    monkeypatch.setattr(default_responsible, "BATCH", 2)
    assert await default_responsible.sweep() == {"given": 5, "expired": 0}
    assert sizes == [2, 2, 1]
    # What the tech lead is offered never expires: a later pass does not even read it.
    assert await default_responsible.sweep(utcnow() + timedelta(days=3)) == {"given": 0, "expired": 0}
    assert sizes == [2, 2, 1]


async def test_the_loop_sweeps_at_most_once_per_ten_minutes(client: AsyncClient, admin: str) -> None:
    from tranibor_api.services import default_responsible

    default_responsible.forget_the_last_sweep()
    now = utcnow()
    assert await default_responsible.sweep_when_due(now=now) is not None
    assert await default_responsible.sweep_when_due(now=now + timedelta(minutes=9)) is None
    assert await default_responsible.sweep_when_due(now=now + timedelta(minutes=10)) is not None
    default_responsible.forget_the_last_sweep()


async def test_a_space_keeps_its_owner_and_is_never_swept(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.services import default_responsible

    await as_user(client, ADMIN)
    item = await _born(client, project)
    await _set(item, **NOBODY)
    await become_space(project["id"], await _user_id(ADMIN))
    assert await default_responsible.sweep() == {"given": 0, "expired": 0}
    assert await _holder(item) == (None, None, None)


# ───────────────────────────── named by a rule is not named by a person ─────────────────────────────


async def test_someone_the_rule_named_is_excluded_only_once_they_accept(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """`approval.excluded: {{ work_item.responsible }}` (ADR 0247 §10): the only approver of a project would
    otherwise never approve anything again."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import responsible_email

    async def excluded(item: str) -> str | None:
        async with session_scope(orgs="*") as session:
            return await responsible_email(session, item)

    await as_user(client, ADMIN)
    item = await _born(client, project)
    assert await excluded(item) is None
    await _gesture(client, item, "accept")
    assert await excluded(item) == ADMIN
    await add_member(client, ADA, "contributor")
    await as_user(client, ADMIN)
    offered = await _born(client, project, responsible=ADA)
    assert await excluded(offered) == ADA, "someone a person named keeps the former rule"


async def test_whoever_started_the_work_is_told_before_someone_the_rule_named(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.stopped_work import _concerned

    async def told(item: str) -> str | None:
        async with session_scope(orgs="*") as session:
            row, space = await session.get(WorkItem, item), await session.get(Project, project["id"])
            assert row is not None and space is not None
            who = await _concerned(session, space, row)
            return who.email if who is not None else None

    await add_member(client, ADA, "contributor", project["slug"])
    await as_user(client, ADA)
    item = await _born_by(client, project)
    assert (await _holder(item))[0] == ADMIN and await told(item) == ADA
    await _set(item, initiated_by="schedule:weekly")
    assert await told(item) == ADMIN, "nobody started it: the tech lead"
    await as_user(client, ADMIN)
    await _set(item, initiated_by=f"person:{ADA}")
    await _gesture(client, item, "accept")
    assert await told(item) == ADMIN, "they accepted it"


async def _born_by(client: AsyncClient, project: dict[str, Any]) -> str:
    """A work item the signed-in member opens, on the internal tracker the administrator set."""
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(Connector.id).where(Connector.project_id == project["id"], Connector.kind == "tracker")
        )
        if found.first() is None:
            session.add(Connector(project_id=project["id"], kind="tracker", type="internal", config={}))
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Mine", "start": False}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


@without_postgres
async def test_two_births_at_once_go_to_two_maintainers(pg_app: Any) -> None:
    """The choice is made under the project's row lock: the second birth waits for the first to commit, then
    counts what it gave. Both inserted their work item before (`FOR KEY SHARE` on the project), so a stronger
    lock would have each wait for the other."""
    from tranibor_api.db.models import Membership, Organization, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.default_responsible import give_by_default

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        people = [User(email=f"{name}@a.test", display_name=name) for name in ("ada", "grace")]
        session.add_all([org, *people])
        await session.flush()
        project = Project(
            org_id=org.id,
            slug="p",
            name="P",
            status="active",
            config={"slug": "p", "org": "a", "responsibility": {"rule": "maintainers_in_turn"}},
        )
        session.add(project)
        await session.flush()
        session.add_all(
            [Membership(org_id=org.id, user_id=u.id, project_id=project.id, role="approver") for u in people]
        )
        project_id = project.id

    inserted = [asyncio.Event(), asyncio.Event()]

    async def born(rank: int) -> str | None:
        async with session_scope(orgs=["a"]) as session:
            row = await session.get(Project, project_id)
            assert row is not None
            item = WorkItem(project_id=project_id, tracker_key=f"a-{rank}", title="T", state="ready")
            session.add(item)
            await session.flush()
            inserted[rank].set()
            await asyncio.gather(*(event.wait() for event in inserted))
            return await give_by_default(session, row, item)

    given = await asyncio.wait_for(asyncio.gather(born(0), born(1)), timeout=20)
    assert None not in given and len(set(given)) == 2, given


def test_every_door_that_opens_a_work_item_applies_the_rule() -> None:
    """`new_work_item` names nobody: each file that calls it gives the item by default, or is one of the
    platform's own (an evaluation, a demonstration's history)."""
    from pathlib import Path

    root = Path(__file__).parents[3]
    exempt = {"evals.py", "demo_history.py", "routing.py"}
    callers = [
        path
        for base in ("apps/api/src", "apps/orchestrator/src")
        for path in (root / base).rglob("*.py")
        if "await new_work_item(" in path.read_text(encoding="utf-8") and path.name not in exempt
    ]
    assert len(callers) >= 4
    for path in callers:
        text = path.read_text(encoding="utf-8")
        births, given = text.count("await new_work_item("), text.count("give_by_default(session, ")
        assert given >= births, f"{path.name}: {births} birth(s), {given} given by default"
