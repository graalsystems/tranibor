"""The skills of a project and of a person (S109-03, ADR 0362 §1 to §3).

A personal one is its owner's alone, an administrator included; a project's is read by whoever reads the
project and written by its `project_owner`; a `high` version is refused and nothing is stored; no lookup of
the library, an agent or a run finds one; a membership that ends and an erased project take theirs.
"""

from __future__ import annotations

import io
import zipfile
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from tranibor_core import utcnow

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user, make_project

DEV = "dev@northwind.dev"
OTHER = "other@northwind.dev"
LEAD = "lead@northwind.dev"
SKILLS = f"{ORG}/scoped-skills"


def _files(name: str = "my-way", body: str = "Do it my way.", **more: str) -> dict[str, str]:
    head = f"---\nname: {name}\ndescription: How {name} is done\n---\n"
    return {"SKILL.md": head + body + "\n", **more}


async def _create(client: AsyncClient, who: str, **body: Any) -> Any:
    await as_user(client, who)
    return await client.post(SKILLS, json={"scope": "personal", "files": _files(), **body})


async def _only_project_roles(email: str) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.scalars(
            select(Membership)
            .join(User, User.id == Membership.user_id)
            .where(User.email == email, Membership.project_id.is_(None))
        )
        for row in rows:
            await session.delete(row)


async def _rows() -> list[Any]:
    from tranibor_api.db.models import ScopedSkill
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(await session.scalars(select(ScopedSkill).order_by(ScopedSkill.slug)))


async def _names(client: AsyncClient, who: str, **params: str) -> list[str]:
    await as_user(client, who)
    listed = await client.get(SKILLS, params={"scope": "personal", **params})
    assert listed.status_code == 200, listed.text
    return [item["name"] for item in listed.json()["items"]]


async def _two_members(client: AsyncClient) -> None:
    await add_member(client, DEV, "contributor")
    await add_member(client, OTHER, "contributor")


async def test_a_personal_skill_is_its_owners_alone_an_administrator_included(
    client: AsyncClient, org: str
) -> None:
    await _two_members(client)
    created = await _create(client, DEV)
    assert created.status_code == 201, created.text
    skill = created.json()
    assert (skill["name"], skill["scope"], skill["latest_version"], skill["may_edit"]) == (
        "my-way",
        "personal",
        1,
        True,
    )
    one = f"{SKILLS}/{skill['id']}"
    assert (await client.get(f"{one}/versions/1")).json()["files"] == _files()
    assert await _names(client, DEV) == ["my-way"]

    for who in (OTHER, ADMIN):
        await as_user(client, who)
        answers = [
            await client.get(one),
            await client.get(f"{one}/versions/1"),
            await client.patch(one, json={"status": "archived"}),
            await client.post(f"{one}/versions", json={"files": _files()}),
            await client.delete(one),
        ]
        assert [a.status_code for a in answers] == [404] * 5, who
        missing = await client.get(f"{SKILLS}/no-such-skill")
        assert answers[0].json()["title"] == missing.json()["title"]
        assert not any("my-way" in a.text for a in answers)
        assert await _names(client, who) == []
    assert [row.status for row in await _rows()] == ["active"]


async def test_versions_archive_delete_and_their_audit_name_no_personal_skill(
    client: AsyncClient, org: str
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _two_members(client)
    skill = (await _create(client, DEV)).json()
    one = f"{SKILLS}/{skill['id']}"
    second = await client.post(f"{one}/versions", json={"files": _files(body="Differently.")})
    assert second.status_code == 201 and second.json()["version"] == 2, second.text
    assert [v["version"] for v in (await client.get(one)).json()["versions"]] == [2, 1]
    other_name = await client.post(f"{one}/versions", json={"files": _files("another")})
    assert other_name.status_code == 422 and "must match" in other_name.text
    assert (await _create(client, DEV)).status_code == 409
    assert (await client.patch(one, json={"status": "archived"})).json()["status"] == "archived"
    assert await _names(client, DEV) == [] and await _names(client, DEV, archived="true") == ["my-way"]
    assert (await client.delete(one)).status_code == 204
    assert (await client.get(one)).status_code == 404 and await _rows() == []

    async with session_scope(orgs="*") as session:
        entries = (
            await session.execute(
                select(AuditLog.action, AuditLog.payload)
                .where(AuditLog.action.startswith("skill.scoped."))
                .order_by(AuditLog.ts, AuditLog.id)
            )
        ).all()
    assert sorted(action for action, _ in entries) == [
        "skill.scoped.archive",
        "skill.scoped.delete",
        "skill.scoped.publish",
        "skill.scoped.publish",
    ]
    assert not any("my-way" in str(payload) or "Differently" in str(payload) for _, payload in entries)


async def test_a_project_skill_is_read_with_the_project_and_written_by_its_owner(
    client: AsyncClient, org: str
) -> None:
    await make_project(client, "billing")
    await make_project(client, "payments")
    await add_member(client, LEAD, "project_owner", "billing")
    await add_member(client, DEV, "contributor", "billing")
    await add_member(client, OTHER, "contributor", "payments")

    body = {"scope": "project", "project": "billing"}
    assert (await _create(client, DEV, **body)).status_code == 403
    created = await _create(client, LEAD, **body)
    assert created.status_code == 201, created.text
    one = f"{SKILLS}/{created.json()['id']}"
    listing = {"scope": "project", "project": "billing"}

    await as_user(client, DEV)
    assert [s["name"] for s in (await client.get(SKILLS, params=listing)).json()["items"]] == ["my-way"]
    assert (await client.get(one)).json()["may_edit"] is False
    assert (await client.patch(one, json={"status": "archived"})).status_code == 403
    assert (await client.post(f"{one}/versions", json={"files": _files()})).status_code == 403
    assert (await client.delete(one)).status_code == 403

    # The development sign-in gives a role on the whole organisation: taken away once signed in.
    await as_user(client, OTHER)
    await _only_project_roles(OTHER)
    assert (await client.get(one)).status_code == 404
    assert (await client.get(SKILLS, params=listing)).status_code == 404
    mine = await client.post(SKILLS, json={"files": _files(), **body})
    assert mine.status_code == 404, mine.text

    await as_user(client, ADMIN)
    assert (await client.post(f"{one}/versions", json={"files": _files()})).status_code == 201
    assert (await client.get(SKILLS, params={"scope": "project"})).status_code == 422
    assert (await client.get(SKILLS, params={"scope": "personal", "project": "billing"})).status_code == 422


async def test_a_version_found_high_is_refused_and_nothing_is_stored(client: AsyncClient, org: str) -> None:
    await _two_members(client)
    script = _files(**{"scripts/run.sh": "echo hello\n"})
    refused = await _create(client, DEV, files=script)
    assert refused.status_code == 422, refused.text
    assert "script" in {f["code"] for f in refused.json()["findings"]}
    assert await _rows() == []

    skill = (await _create(client, DEV)).json()
    again = await client.post(f"{SKILLS}/{skill['id']}/versions", json={"files": script})
    assert again.status_code == 422 and again.json()["findings"]
    assert (await client.get(f"{SKILLS}/{skill['id']}")).json()["latest_version"] == 1


async def test_a_zip_creates_the_skill_then_its_next_version(client: AsyncClient, org: str) -> None:
    await _two_members(client)
    await as_user(client, DEV)

    async def upload(files: dict[str, str], **more: str) -> Any:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for path, text in files.items():
                archive.writestr(f"my-way/{path}", text)
        return await client.post(
            f"{SKILLS}/import",
            params={"scope": "personal", **more},
            content=buffer.getvalue(),
            headers={"Content-Type": "application/zip"},
        )

    first = await upload(_files())
    assert first.status_code == 201 and first.json()["latest_version"] == 1, first.text
    second = await upload(_files(body="Again."))
    assert second.json()["latest_version"] == 2 and second.json()["id"] == first.json()["id"]

    # "New version of X" never makes another skill out of an archive that names one.
    other = {"SKILL.md": _files()["SKILL.md"].replace("name: ", "name: other-", 1)}
    strayed = await upload(other, skill=first.json()["id"])
    assert strayed.status_code == 422 and "other-" in strayed.json()["detail"], strayed.text
    assert len((await client.get(SKILLS, params={"scope": "personal"})).json()["items"]) == 1
    third = await upload(_files(body="Once more."), skill=first.json()["id"])
    assert third.status_code == 201 and third.json()["latest_version"] == 3, third.text


async def test_switched_off_what_exists_is_kept_and_nothing_new_is_written(
    client: AsyncClient, org: str
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    await _two_members(client)
    skill = (await _create(client, DEV)).json()
    async with session_scope(orgs="*") as session:
        organisation = await session.scalar(select(Organization).where(Organization.slug == "northwind"))
        organisation.settings = {**(organisation.settings or {}), "ask_skills": {"own_skills": False}}
    assert (await _create(client, DEV, files=_files("new-one"))).status_code == 409
    one = f"{SKILLS}/{skill['id']}"
    assert (await client.post(f"{one}/versions", json={"files": _files()})).status_code == 409
    assert (await client.get(one)).status_code == 200


async def test_no_library_agent_or_run_lookup_finds_a_skill_of_a_person(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The same name in the library and in a person's skills: an agent and its run get the library's; with
    the person's alone, there is no such skill."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    await add_member(client, DEV, "contributor")
    mine = _files("release-style", "My private way.")
    assert (await _create(client, DEV, files=mine)).status_code == 201

    await as_user(client, ADMIN)
    library = f"{ORG}/skills"
    assert (await client.get(library)).json()["items"] == []
    assert (await client.get(f"{library}/release-style")).status_code == 404
    agent = {"display_name": "Releaser", "spec": {"skills": [{"slug": "release-style", "version": 1}]}}

    shared = _files("release-style", "The organisation's way.")
    published = await client.post(library, json={"files": shared})
    assert published.status_code == 201, published.text
    pinned = await client.post(f"{ORG}/agents", json={"slug": "releaser", **agent})
    assert pinned.status_code == 201, pinned.text
    assert (await _create(client, DEV, files=_files("other-style"))).status_code == 201
    await as_user(client, DEV)
    next_of_mine = {"files": _files("release-style", "My second private way.")}
    mine_id = next(r.id for r in await _rows() if r.slug == "release-style")
    assert (await client.post(f"{SKILLS}/{mine_id}/versions", json=next_of_mine)).status_code == 201

    await as_user(client, ADMIN)
    (item,) = (await client.get(library)).json()["items"]
    assert (item["slug"], item["latest_version"]) == ("release-style", 1)
    assert (await client.get(f"{library}/release-style/versions/2")).status_code == 404
    async with session_scope() as session:
        work = WorkItem(project_id=project["id"], tracker_key="BILLING-9", title="T", state="ready")
        session.add(work)
        await session.flush()
        for run_id, version in (("run-v1", 1), ("run-v2", 2)):
            session.add(
                Run(
                    id=run_id,
                    work_item_id=work.id,
                    project_id=project["id"],
                    stage_role="implement",
                    status="running",
                    stage_input={"skills": [{"slug": "release-style", "version": version}]},
                )
            )
    client.cookies.clear()
    answers = []
    for run_id in ("run-v1", "run-v2"):
        token = mint_run_token(run_id, project_slug="billing-api", work_item_key="BILLING-9", ttl_minutes=30)
        answers.append(
            await client.get(
                f"/api/v1/internal/runs/{run_id}/skills", headers={"Authorization": f"Bearer {token}"}
            )
        )
    assert answers[0].json()["items"][0]["files"] == shared
    assert answers[1].status_code == 404, "version 2 exists among the person's only"


async def _leave(client: AsyncClient, who: str, **params: str) -> None:
    await as_user(client, ADMIN)
    members = (await client.get(f"{ORG}/members", params={"limit": 100})).json()["items"]
    person = next(m for m in members if m["email"] == who)["user_id"]
    left = await client.delete(f"{ORG}/members/{person}", params=params)
    assert left.status_code == 204, left.text


async def _purge(**later: float) -> int:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import scoped_skills

    async with session_scope(orgs="*") as session:
        return await scoped_skills.purge_left(session, utcnow() + timedelta(**later))


async def test_the_skills_of_a_person_go_thirty_days_after_their_last_membership(
    client: AsyncClient, org: str
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services import scoped_skills

    await make_project(client, "billing")
    await _two_members(client)
    await add_member(client, DEV, "contributor", "billing")
    skill = (await _create(client, DEV)).json()["id"]
    assert (await _create(client, OTHER)).status_code == 201
    written = {row.id: row.updated_at for row in await _rows()}

    await _leave(client, DEV, project="billing")
    assert all(row.owner_left_at is None for row in await _rows()), "still a member of the organisation"
    await _leave(client, DEV)
    assert [row.id for row in await _rows() if row.owner_left_at is not None] == [skill]
    assert {row.id: row.updated_at for row in await _rows()} == written
    for who in (OTHER, ADMIN):
        await as_user(client, who)
        assert (await client.get(f"{SKILLS}/{skill}")).status_code == 404, who
    # The development sign-in would make them a member again: their rights without a role, instead.
    async with session_scope(orgs="*") as session:
        organisation = await session.scalar(select(Organization).where(Organization.slug == "northwind"))
        owner = next(row.owner_id for row in await _rows() if row.id == skill)
        gone = Principal(user_id=owner, email=DEV)
        assert await scoped_skills.readable(session, gone, organisation, skill) is None
    assert await _purge(days=29) == 0
    assert await _purge(days=31) == 1
    assert skill not in [row.id for row in await _rows()] and len(await _rows()) == 1


async def test_a_person_back_within_the_delay_finds_their_skills(client: AsyncClient, org: str) -> None:
    await _two_members(client)
    assert (await _create(client, DEV)).status_code == 201
    await _leave(client, DEV)
    await add_member(client, DEV, "contributor")
    assert await _names(client, DEV) == ["my-way"]
    assert await _purge(days=31) == 0, "a member again: the date of the first departure deletes nothing"
    assert [row.owner_left_at for row in await _rows()] == [None]
    await _leave(client, DEV)
    assert await _purge(days=29) == 0
    assert await _purge(days=31) == 1


async def test_a_second_departure_starts_the_delay_again(client: AsyncClient, org: str) -> None:
    """Back and gone again between two passes of the retention: the first date must not be the one counted."""
    await _two_members(client)
    assert (await _create(client, DEV)).status_code == 201
    await _leave(client, DEV)
    from tranibor_api.db.models import ScopedSkill
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(ScopedSkill).values(owner_left_at=utcnow() - timedelta(days=40)))
    await add_member(client, DEV, "contributor")
    await _leave(client, DEV)
    assert await _purge() == 0


async def test_an_erased_project_takes_its_skills(client: AsyncClient, admin: str) -> None:
    project = await make_project(client, "old-probe")
    assert (await _create(client, ADMIN, scope="project", project="old-probe")).status_code == 201
    assert (await _create(client, ADMIN)).status_code == 201
    assert (await client.delete(f"/api/v1/projects/{project['id']}")).status_code == 204
    erased = await client.post(f"/api/v1/projects/{project['id']}/erase", json={"confirm": "old-probe"})
    assert erased.status_code == 200, erased.text
    assert [row.scope for row in await _rows()] == ["personal"]


async def test_a_machine_account_and_an_embed_token_write_nothing(client: AsyncClient, org: str) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.services import scoped_skills
    from tranibor_contracts import Role

    await _two_members(client)
    skill = (await _create(client, DEV)).json()
    owner = (await _rows())[0].owner_id
    roles = {"northwind": Role.CONTRIBUTOR}
    machine = Principal(user_id=owner, email=DEV, kind="machine", org_roles=roles)
    frame = Principal(user_id=owner, email=DEV, credential="frame", org_roles=roles)
    async with session_scope(orgs="*") as session:
        organisation = await session.scalar(select(Organization).where(Organization.slug == "northwind"))
        for principal in (machine, frame):
            with pytest.raises(ApiError) as refused:
                await scoped_skills.publish(
                    session, principal, organisation, scope="personal", project=None, files=_files("x-y")
                )
            assert refused.value.status_code == 403
        assert await scoped_skills.readable(session, frame, organisation, skill["id"]) is None
    assert len(await _rows()) == 1


async def test_a_merged_account_hands_its_skills_to_the_other(client: AsyncClient, org: str) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services import user_admin

    await _two_members(client)
    assert (await _create(client, DEV)).status_code == 201
    async with session_scope(orgs="*") as session:
        source = await session.scalar(select(User).where(User.email == DEV))
        target = await session.scalar(select(User).where(User.email == OTHER))
        await user_admin.merge(session, SYSTEM, source, target)
    assert await _names(client, OTHER) == ["my-way"]


async def test_the_retention_deletes_what_no_member_owns_any_more(client: AsyncClient, org: str) -> None:
    """Two accounts with a skill of the same name are merged: one stays with an account that has left."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services import user_admin

    await _two_members(client)
    for who in (DEV, OTHER):
        assert (await _create(client, who)).status_code == 201
    async with session_scope(orgs="*") as session:
        source = await session.scalar(select(User).where(User.email == DEV))
        target = await session.scalar(select(User).where(User.email == OTHER))
        await user_admin.merge(session, SYSTEM, source, target)
    assert await _purge() == 0, "nothing said when its owner left: dated by this pass"
    assert await _purge(days=29) == 0
    assert await _purge(days=31) == 1
    assert await _names(client, OTHER) == ["my-way"]
    assert len(await _rows()) == 1
