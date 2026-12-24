"""A skill shared by copying one version (S109-04, ADR 0362 §4).

Who may write at the destination shares at once, anybody else asks and one request waits at most; accepting
checks the copy again and never publishes over a name taken there; the request and its files are read by who
asked and, while pending, by who decides.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.services import skill_scanner
from tranibor_api.services.skill_gate import Finding

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user, make_project

DEV = "dev@northwind.dev"
OTHER = "other@northwind.dev"
LEAD = "lead@northwind.dev"
SKILLS = f"{ORG}/scoped-skills"
REQUESTS = f"{ORG}/skill-share-requests"
FILES = {"SKILL.md": "---\nname: my-way\ndescription: How it is done\n---\nDo it my way.\n"}


async def _setup(client: AsyncClient) -> str:
    """A project with its owner and a contributor, who has a skill; returns its id, signed in as them."""
    await make_project(client, "billing")
    await add_member(client, LEAD, "project_owner", "billing")
    await add_member(client, DEV, "contributor", "billing")
    await add_member(client, OTHER, "contributor", "billing")
    await as_user(client, DEV)
    created = await client.post(SKILLS, json={"scope": "personal", "files": FILES})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _share(client: AsyncClient, skill: str, **body: Any) -> Any:
    return await client.post(f"{SKILLS}/{skill}/share", json={"scope": "org", **body})


async def _decide(client: AsyncClient, request: str, status: str, **body: Any) -> Any:
    return await client.patch(f"{REQUESTS}/{request}", json={"status": status, **body})


async def _listed(client: AsyncClient, who: str, **params: str) -> list[str]:
    await as_user(client, who)
    listed = await client.get(REQUESTS, params=params)
    assert listed.status_code == 200, listed.text
    return [item["id"] for item in listed.json()["items"]]


async def test_one_request_waits_and_only_who_asked_or_decides_reads_it(
    client: AsyncClient, org: str
) -> None:
    skill = await _setup(client)
    asked = await _share(client, skill, message="For everybody")
    assert asked.status_code == 201, asked.text
    request = asked.json()
    assert (request["status"], request["may_decide"], request["version"]) == ("pending", False, 1)
    assert "@" not in str(request["asked_by"])
    assert (await _share(client, skill, scope="project", project="billing")).status_code == 409
    one = f"{REQUESTS}/{request['id']}"
    assert (await client.get(one)).json()["files"] == FILES
    assert (await client.get(f"{SKILLS}/{skill}")).json()["share_request"]["id"] == request["id"]
    assert (await _decide(client, request["id"], "accepted")).status_code == 403

    for who in (OTHER, LEAD):
        assert await _listed(client, who) == []
        assert (await client.get(one)).status_code == 404, who
        assert (await _decide(client, request["id"], "accepted")).status_code == 404, who

    assert await _listed(client, ADMIN) == [request["id"]]
    read = (await client.get(one)).json()
    assert read["files"] == FILES and read["may_decide"] is True and read["skill_id"] is None
    assert (await client.get(f"{SKILLS}/{skill}")).status_code == 404, "the original stays its owner's"
    assert (await _decide(client, request["id"], "refused")).status_code == 422
    assert (await _decide(client, request["id"], "withdrawn")).status_code == 403
    refused = await _decide(client, request["id"], "refused", reason="Not for all")
    assert refused.status_code == 200 and refused.json()["status"] == "refused", refused.text
    assert (await client.get(one)).status_code == 404, "decided: no longer the decider's to read"
    assert await _listed(client, ADMIN) == []
    assert (await _decide(client, request["id"], "accepted")).status_code == 409
    assert (await client.get(f"{ORG}/skills")).json()["items"] == []
    assert await _listed(client, DEV) == [request["id"]]


async def test_accepting_copies_the_version_asked_and_the_project_owner_decides_for_their_project(
    client: AsyncClient, org: str
) -> None:
    skill = await _setup(client)
    request = (await _share(client, skill, scope="project", project="billing")).json()
    later = {"SKILL.md": FILES["SKILL.md"] + "And more.\n"}
    assert (await client.post(f"{SKILLS}/{skill}/versions", json={"files": later})).status_code == 201

    assert await _listed(client, LEAD, status="pending") == [request["id"]]
    accepted = await _decide(client, request["id"], "accepted")
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted", accepted.text
    listing = {"scope": "project", "project": "billing"}
    (copy,) = (await client.get(SKILLS, params=listing)).json()["items"]
    assert (copy["name"], copy["latest_version"]) == ("my-way", 1) and copy["id"] != skill
    assert (await client.get(f"{SKILLS}/{copy['id']}/versions/1")).json()["files"] == FILES


async def test_who_may_write_there_shares_at_once_and_a_taken_name_is_refused(
    client: AsyncClient, org: str
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _setup(client)
    await as_user(client, ADMIN)
    mine = (await client.post(SKILLS, json={"scope": "personal", "files": FILES})).json()["id"]
    shared = await _share(client, mine)
    assert shared.status_code == 201 and shared.json()["status"] == "accepted", shared.text
    library = (await client.get(f"{ORG}/skills/my-way")).json()
    assert library["latest_version"] == 1
    again = await _share(client, mine)
    assert again.status_code == 409, again.text
    assert (await client.get(f"{ORG}/skills/my-way")).json()["latest_version"] == 1

    async with session_scope(orgs="*") as session:
        (entry,) = (
            await session.execute(select(AuditLog.payload).where(AuditLog.action == "skill.share"))
        ).scalars()
    assert entry["status"] == "accepted" and "my-way" not in str(entry)


async def test_a_name_taken_while_the_request_waits_is_a_409_at_accept(client: AsyncClient, org: str) -> None:
    skill = await _setup(client)
    request = (await _share(client, skill)).json()
    await as_user(client, ADMIN)
    assert (await client.post(f"{ORG}/skills", json={"files": FILES})).status_code == 201
    assert (await _decide(client, request["id"], "accepted")).status_code == 409
    assert (await client.get(f"{ORG}/skills/my-way")).json()["latest_version"] == 1
    assert await _listed(client, ADMIN) == [request["id"]], "still pending"
    await as_user(client, DEV)
    assert (await _decide(client, request["id"], "withdrawn")).status_code == 200
    assert (await _share(client, skill)).status_code == 409, "not asked for what cannot be accepted"
    assert len(await _listed(client, DEV)) == 1


async def test_the_gate_reads_the_copy_again(client: AsyncClient, org: str) -> None:
    skill = await _setup(client)
    request = (await _share(client, skill, scope="project", project="billing")).json()
    finding = Finding("prompt_injection", "critical", "found since")
    skill_scanner.set_scanner(skill_scanner.FakeSkillScanner(answer=skill_scanner.Scan(findings=[finding])))
    try:
        await as_user(client, LEAD)
        refused = await _decide(client, request["id"], "accepted")
    finally:
        skill_scanner.set_scanner(None)
    assert refused.status_code == 422 and refused.json()["findings"], refused.text
    assert await _listed(client, LEAD, status="pending") == [request["id"]]


async def test_who_asked_withdraws_and_may_ask_again(client: AsyncClient, org: str) -> None:
    skill = await _setup(client)
    request = (await _share(client, skill)).json()
    withdrawn = await _decide(client, request["id"], "withdrawn")
    assert withdrawn.status_code == 200 and withdrawn.json()["status"] == "withdrawn", withdrawn.text
    assert (await _share(client, skill)).status_code == 201


@pytest.mark.parametrize("who", [OTHER, ADMIN])
async def test_nobody_shares_a_personal_skill_of_another(client: AsyncClient, org: str, who: str) -> None:
    skill = await _setup(client)
    await as_user(client, who)
    refused = await _share(client, skill)
    assert refused.status_code == 404 and "my-way" not in refused.text


async def test_another_owner_of_the_project_withdraws_what_blocks_them(client: AsyncClient, org: str) -> None:
    await _setup(client)
    await add_member(client, "lead2@northwind.dev", "project_owner", "billing")
    await as_user(client, LEAD)
    body = {"scope": "project", "project": "billing", "files": FILES}
    skill = (await client.post(SKILLS, json=body)).json()["id"]
    request = (await _share(client, skill)).json()
    for who in (DEV, OTHER):  # they read the skill, and edit nothing of it
        await as_user(client, who)
        assert (await _decide(client, request["id"], "withdrawn")).status_code == 404
    await as_user(client, "lead2@northwind.dev")
    assert (await _share(client, skill)).status_code == 409
    assert (await _decide(client, request["id"], "accepted")).status_code == 403
    assert (await _decide(client, request["id"], "withdrawn")).status_code == 200
    assert (await _share(client, skill)).status_code == 201


async def test_a_skill_archived_while_its_request_waits_is_not_shared(client: AsyncClient, org: str) -> None:
    skill = await _setup(client)
    request = (await _share(client, skill)).json()
    assert (await client.patch(f"{SKILLS}/{skill}", json={"status": "archived"})).status_code == 200
    await as_user(client, ADMIN)
    refused = await _decide(client, request["id"], "accepted")
    assert refused.status_code == 409 and "archived" in refused.json()["detail"], refused.text
    assert (await _decide(client, request["id"], "refused", reason="Archived")).status_code == 200


async def test_a_request_of_a_person_who_left_waits_no_more(client: AsyncClient, org: str) -> None:
    """Whoever may decide a waiting request reads the skill: it must not outlive its owner's membership."""
    skill = await _setup(client)
    request = (await _share(client, skill)).json()["id"]
    assert await _listed(client, ADMIN) == [request]
    members = (await client.get(f"{ORG}/members", params={"limit": 100})).json()["items"]
    dev = next(m for m in members if m["email"] == DEV)["user_id"]
    for whose in ({"project": "billing"}, {}):  # the development sign-in gave a role in the organisation too
        left = await client.delete(f"{ORG}/members/{dev}", params=whose)
        assert left.status_code == 204, left.text
    assert await _listed(client, ADMIN) == []
    assert (await client.get(f"{REQUESTS}/{request}")).status_code == 404
    assert (await _decide(client, request, "accepted")).status_code == 409

    await add_member(client, DEV, "contributor", "billing")
    await as_user(client, DEV)
    assert (await _share(client, skill)).status_code == 201, "back, they may ask again"
