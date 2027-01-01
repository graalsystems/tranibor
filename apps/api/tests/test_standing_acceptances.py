"""A person accepts in advance the work items given to them (S89-99, ADR 0404).

Only the person gives the agreement, from their own session freshly signed in. It accepts for them what
someone it names opened, under the project's own limit and a number of open items; what came from outside
always waits. It lends their subscription for what a maintainer opened, never their rights nor their machine.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from tranibor_core import utcnow
from tranibor_testkit.api import without_postgres

from .agent_scopes_kit import ADMIN, add_member, as_user
from .test_default_responsible import ADA, GRACE, LEA, _born, _gesture, _rule, _set
from .test_work_item_responsible_at_birth import _history, _holder, _user_id

ORG = "northwind"
ME = "/api/v1/me/standing-acceptances"


async def _agree(client: AsyncClient, who: str, **body: Any) -> Response:
    await as_user(client, who)
    return await client.post(ME, params={"org": ORG}, json=body)


async def _listed(client: AsyncClient, who: str) -> dict[str, Any]:
    await as_user(client, who)
    answer = await client.get(ME, params={"org": ORG})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def _opened_by(client: AsyncClient, project: dict[str, Any], who: str, to: str = ADMIN) -> str:
    await as_user(client, who)
    return await _born(client, project, responsible=to)


async def _maintainer(client: AsyncClient, project: dict[str, Any], who: str) -> None:
    await add_member(client, who, "contributor")
    await add_member(client, who, "approver", project=project["slug"])


async def _asked(item: str, question: str) -> Any:
    """What placement and the restricted reads ask about the item's holder."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.on_behalf import accepted_holder, acts_for_item
    from tranibor_api.services.standing_acceptances import who_carries

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item)
        assert row is not None
        project = await session.get(Project, row.project_id)
        assert project is not None
        if question == "acts_for":
            return (await acts_for_item(session, project.org_id, row)).email
        found = await (accepted_holder if question == "by_hand" else who_carries)(session, project, row)
        return found.email if found else None


# ───────────────────────────── what it accepts ─────────────────────────────


async def test_what_a_maintainer_opened_is_accepted_and_says_so(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _maintainer(client, project, ADA)
    assert (await _agree(client, ADMIN)).status_code == 201
    item = await _opened_by(client, project, ADA)
    assert (await _holder(item))[:2] == (ADMIN, "accepted")
    gestures = [row[0] for row in await _history(item)]
    assert gestures == ["birth", "accept"], "the offer, then the acceptance: two facts"
    read = (await client.get(f"/api/v1/work-items/{item}")).json()["responsible"]
    assert read["agreed_in_advance_at"], read
    assert (await _listed(client, ADMIN))["open_items"] == 1


async def test_what_the_projects_rule_gives_is_accepted_too(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _agree(client, ADMIN)
    item = await _born(client, project)
    assert await _holder(item) == (ADMIN, "accepted", "default")


@pytest.mark.parametrize(
    ("openers", "admitted", "accepted"),
    [
        ("maintainers", "maintainers", {"maintainer"}),
        ("mine", "members", set()),
        ("members", "maintainers", {"maintainer"}),
        ("members", "members", {"maintainer", "member"}),
        ("members", "mine", set()),
        ("members", "none", set()),
    ],
)
async def test_the_agreement_and_the_project_must_both_admit_who_opened_it(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    openers: str,
    admitted: str,
    accepted: set[str],
) -> None:
    await _maintainer(client, project, ADA)
    await add_member(client, GRACE, "contributor")
    assert (await _rule(client, project, standing_acceptance=admitted)).status_code == 200
    await _agree(client, ADMIN, openers=openers)
    found = set()
    for who, name in ((ADA, "maintainer"), (GRACE, "member")):
        item = await _opened_by(client, project, who)
        if (await _holder(item))[1] == "accepted":
            found.add(name)
    assert found == accepted


@pytest.mark.parametrize(
    "initiated_by",
    ["tracker:github", "trigger:ci", "schedule:nightly", "finding:f1", "a2a:x", "system", None],
)
async def test_what_came_from_outside_waits_for_the_person(
    client: AsyncClient, admin: str, project: dict[str, Any], initiated_by: str | None
) -> None:
    """Whatever the item says of its author: the reporter is a text anybody writes."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.default_responsible import give_by_default

    await _agree(client, ADMIN, openers="members")
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        item = WorkItem(
            project_id=row.id, tracker_key="x-1", title="T", state="ready", initiated_by=initiated_by,
            reporter=ADMIN, created_by=ADMIN,
        )  # fmt: skip
        session.add(item)
        await session.flush()
        await give_by_default(session, row, item)
        key = item.id
    assert await _holder(key) == (ADMIN, "offered", "default")


async def test_above_the_number_of_open_items_an_offer_waits(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _agree(client, ADMIN, max_open=2)
    items = [await _born(client, project) for _ in range(3)]
    assert [(await _holder(item))[1] for item in items] == ["accepted", "accepted", "offered"]
    await _set(items[0], closed_at=utcnow())
    assert (await _holder(await _born(client, project)))[1] == "accepted", "a closed item leaves its place"


async def test_an_item_a_person_lets_go_is_not_accepted_for_them_again(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _agree(client, ADMIN)
    item = await _born(client, project)
    assert (await _gesture(client, item, "release")).status_code == 200
    assert await _holder(item) == (ADMIN, "offered", "default")


async def test_a_workflow_that_excludes_the_responsible_person_waits_for_their_gesture() -> None:
    from tranibor_api.services.standing_acceptances import excludes_the_responsible

    excluded = {"transitions": [{"action": {"approval": {"excluded": ["{{ work_item.responsible }}"]}}}]}
    addressed = {"transitions": [{"actor": {"user": "{{ work_item.responsible }}"}}]}
    assert excludes_the_responsible(excluded)
    assert not excludes_the_responsible(addressed), "a step they answer is theirs to answer"
    assert not excludes_the_responsible({"approval": {"excluded": ["ada@example.org"]}})


# ───────────────────────────── what it lends ─────────────────────────────


async def test_it_lends_neither_their_rights_nor_their_machine(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _maintainer(client, project, ADA)
    await _agree(client, ADMIN)
    item = await _opened_by(client, project, ADA)
    assert await _asked(item, "by_hand") is None, "their runner and what they publish are read from this"
    assert await _asked(item, "acts_for") == ADA, "the run reads what its initiator may read"
    assert await _asked(item, "carries") == ADMIN, "their lent subscription may serve it"
    # By hand, from their own session, they lend the rest.
    await as_user(client, ADMIN)
    assert (await _gesture(client, item, "accept")).status_code == 200
    assert await _asked(item, "by_hand") == ADMIN
    assert await _asked(item, "acts_for") == ADMIN
    assert await _asked(item, "carries") is None
    read = (await client.get(f"/api/v1/work-items/{item}")).json()["responsible"]
    assert "agreed_in_advance_at" not in read


async def test_a_members_item_is_not_served_by_their_subscription(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await add_member(client, GRACE, "contributor")
    await _rule(client, project, standing_acceptance="members")
    await _agree(client, ADMIN, openers="members")
    item = await _opened_by(client, project, GRACE)
    assert (await _holder(item))[1] == "accepted"
    assert await _asked(item, "carries") is None


async def test_the_opener_is_judged_as_the_memberships_are_now(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    await _maintainer(client, project, ADA)
    await _agree(client, ADMIN)
    item = await _opened_by(client, project, ADA)
    ada = await _user_id(ADA)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Membership)
            .where(Membership.user_id == ada, Membership.project_id == project["id"])
            .values(role="contributor")
        )
    assert await _asked(item, "carries") is None


# ───────────────────────────── who gives it, and how it ends ─────────────────────────────


async def test_only_a_person_in_their_session_freshly_signed_in_gives_it(
    client: AsyncClient, admin: str, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness

    await as_user(client, ADMIN)
    token = (await client.post("/api/v1/me/tokens", json={"name": "script"})).json()
    secret = token.get("token") or token.get("value") or token.get("secret")
    assert secret, token
    import time

    async with AsyncClient(transport=client._transport, base_url=client.base_url) as script:
        by_token = await script.post(
            ME, params={"org": ORG}, json={}, headers={"Authorization": f"Bearer {secret}"}
        )
    assert (by_token.status_code, by_token.json()["code"]) == (403, "decision_requires_session")
    later = time.time() + 11 * 60
    monkeypatch.setattr(freshness.time, "time", lambda: later)
    stale = await client.post(ME, params={"org": ORG}, json={})
    assert (stale.status_code, stale.json()["errors"][0]["error"]) == (401, "step_up_required")
    monkeypatch.undo()
    assert (await _listed(client, ADMIN))["items"] == []


async def test_a_contributor_has_none_to_give_and_nobody_reads_or_ends_someone_elses(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await add_member(client, LEA, "contributor")
    assert (await _agree(client, LEA)).status_code == 422
    assert (await _agree(client, LEA, project=project["slug"])).status_code == 422
    given = (await _agree(client, ADMIN)).json()
    assert (await _listed(client, LEA))["items"] == []
    ended = await client.delete(f"{ME}/{given['id']}", params={"org": ORG})
    assert ended.status_code == 404
    assert len((await _listed(client, ADMIN))["items"]) == 1


async def test_revoked_it_accepts_nothing_more_and_keeps_what_it_accepted(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    given = (await _agree(client, ADMIN)).json()
    before = await _born(client, project)
    assert (await client.delete(f"{ME}/{given['id']}", params={"org": ORG})).status_code == 204
    after = await _born(client, project)
    assert [(await _holder(item))[1] for item in (before, after)] == ["accepted", "offered"]


async def test_it_ends_with_its_date_and_with_the_role(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Membership, StandingAcceptance
    from tranibor_api.db.session import session_scope

    await _maintainer(client, project, ADA)
    await _agree(client, ADA, project=project["slug"])
    assert (await _holder(await _opened_by(client, project, ADMIN, to=ADA)))[1] == "accepted"
    ada = await _user_id(ADA)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Membership)
            .where(Membership.user_id == ada, Membership.project_id == project["id"])
            .values(role="contributor")
        )
    assert (await _holder(await _opened_by(client, project, ADMIN, to=ADA)))[1] == "offered"
    assert (await _listed(client, ADA))["items"][0]["ended"] == "not_a_maintainer"

    given = (await _agree(client, ADMIN)).json()
    async with session_scope(orgs="*") as session:
        past = utcnow() - timedelta(minutes=1)
        await session.execute(
            update(StandingAcceptance)
            .where(StandingAcceptance.id == given["id"])
            .values(given_at=past - timedelta(days=90), expires_at=past)
        )
    await as_user(client, ADMIN)
    assert (await _holder(await _born(client, project)))[1] == "offered"
    assert (await _listed(client, ADMIN))["items"][0]["ended"] == "expired"


async def test_giving_another_replaces_the_one_in_force_and_a_projects_own_comes_first(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _agree(client, ADMIN, max_open=5)
    await _agree(client, ADMIN, max_open=7, days=30)
    listed = (await _listed(client, ADMIN))["items"]
    assert [row["max_open"] for row in listed] == [7]
    await _maintainer(client, project, ADA)
    await _agree(client, ADMIN, project=project["slug"], openers="mine")
    assert (await _holder(await _opened_by(client, project, ADA)))[1] == "offered", "the project's own"
    assert (await _agree(client, ADMIN, days=91)).status_code == 422


async def test_giving_and_ending_are_audited(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    given = (await _agree(client, ADMIN)).json()
    await client.delete(f"{ME}/{given['id']}", params={"org": ORG})
    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AuditLog.action).where(AuditLog.target_id == given["id"]).order_by(AuditLog.ts)
        )
        assert list(rows.scalars()) == [
            "responsibility.standing_acceptance.given",
            "responsibility.standing_acceptance.revoked",
        ]


# ───────────────────────────── what the database holds ─────────────────────────────


@without_postgres
@pytest.mark.parametrize("wrong", ["another_person", "revoked", "expired", "another_project", "not_named"])
async def test_the_database_refuses_an_acceptance_no_agreement_of_that_person_covers(
    pg_app: Any, wrong: str
) -> None:
    from tranibor_api.db.models import (
        Organization,
        Project,
        StandingAcceptance,
        User,
        WorkItem,
        WorkItemResponsibility,
    )
    from tranibor_api.db.session import session_scope

    now = utcnow()
    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        ada, grace = (User(email=f"{name}@a.test", display_name=name) for name in ("ada", "grace"))
        session.add_all([org, ada, grace])
        await session.flush()
        here, there = (
            Project(org_id=org.id, slug=slug, name=slug, status="active", config={"slug": slug, "org": "a"})
            for slug in ("here", "there")
        )
        session.add_all([here, there])
        await session.flush()
        item = WorkItem(project_id=here.id, tracker_key="a-1", title="T", state="ready")
        agreement = StandingAcceptance(
            org_id=org.id,
            user_id=grace.id if wrong == "another_person" else ada.id,
            project_id=there.id if wrong == "another_project" else here.id,
            openers="maintainers",
            max_open=10,
            via="cookie",
            given_at=now - timedelta(days=10),
            expires_at=now + timedelta(days=-1 if wrong == "expired" else 1),
            revoked_at=now if wrong == "revoked" else None,
        )
        session.add_all([item, agreement])
        await session.flush()
        facts = {"item": item.id, "project": here.id, "to": ada.id, "agreement": agreement.id}

    def change(agreement_id: str | None) -> WorkItemResponsibility:
        return WorkItemResponsibility(
            work_item_id=facts["item"], project_id=facts["project"], to_user_id=facts["to"], state="accepted",
            gesture="accept", source="door", via="system", agreement_id=agreement_id, at=now,
        )  # fmt: skip

    with pytest.raises(DBAPIError):
        async with session_scope(orgs=["a"]) as session:
            session.add(change(None if wrong == "not_named" else facts["agreement"]))
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(StandingAcceptance).values(
                user_id=facts["to"], project_id=facts["project"], revoked_at=None,
                expires_at=now + timedelta(days=1),
            )
        )  # fmt: skip
    async with session_scope(orgs=["a"]) as session:
        session.add(change(facts["agreement"]))


@without_postgres
async def test_two_offers_at_once_never_pass_the_number_of_open_items(pg_app: Any) -> None:
    """The agreement's row is locked by the first: the second waits, counts what it accepted, and stays an
    offer. As the application's role, under the organisation's row-level security."""
    from tranibor_api.db.models import Membership, Organization, Project, StandingAcceptance, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.default_responsible import give_by_default

    now = utcnow()
    async with session_scope(orgs="*") as session:
        org, ada = Organization(slug="a", name="A"), User(email="ada@a.test", display_name="ada")
        session.add_all([org, ada])
        await session.flush()
        config = {"slug": "p", "org": "a"}
        project = Project(org_id=org.id, slug="p", name="P", status="active", config=config)
        session.add(project)
        await session.flush()
        session.add(Membership(org_id=org.id, user_id=ada.id, project_id=project.id, role="project_owner"))
        session.add(
            StandingAcceptance(
                org_id=org.id, user_id=ada.id, openers="mine", max_open=1, via="cookie", given_at=now,
                expires_at=now + timedelta(days=1),
            )
        )  # fmt: skip
        project_id = project.id
    inserted = [asyncio.Event(), asyncio.Event()]

    async def born(rank: int) -> str | None:
        async with session_scope(orgs=["a"]) as session:
            row = await session.get(Project, project_id)
            assert row is not None
            item = WorkItem(
                project_id=project_id, tracker_key=f"p-{rank}", title="T", state="ready",
                initiated_by="person:ada@a.test",
            )  # fmt: skip
            session.add(item)
            await session.flush()
            inserted[rank].set()
            await asyncio.gather(*(event.wait() for event in inserted))
            await give_by_default(session, row, item)
            return item.responsible_state

    states = await asyncio.wait_for(asyncio.gather(born(0), born(1)), timeout=20)
    assert sorted(str(state) for state in states) == ["accepted", "offered"]
