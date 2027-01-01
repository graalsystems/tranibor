"""What a member does with their own app, and what nobody else does with it (S112-76, ADR 0401)."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import copy
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_api.config import get_settings
from tranibor_api.db.models import AppGrant, AppInstallation, AppInvitation, Project, WorkItem
from tranibor_api.db.session import session_scope
from tranibor_api.services.apps import exports, rollouts
from tranibor_core import utcnow

from .agent_scopes_kit import ADMIN, as_user
from .kits import app_personal as day
from .kits.app_personal import supplier, world  # noqa: F401 - fixtures
from .kits.app_scenes import _set
from .kits.connected_accounts import provider, sealed_store  # noqa: F401 - fixtures
from .kits.mcp_admin_kit import mint_token

MINE = f"{day.PERSONAL}/mine"


def _newer_app() -> dict[str, Any]:
    """The next version reads one thing more, and names its one role otherwise."""
    app = copy.deepcopy(day.APP)
    app["roles"] = {"me": app["roles"]["owner"]}
    app["needs"]["connectors"][0]["reads"] = [*day.READS["mailbox"], "search_messages"]
    return app


@pytest.fixture
async def mine(world: day.World) -> day.World:
    await world.connect()
    await day.installed(world.mine)
    await day.active()
    return world


async def _rows(model: Any, *where: Any) -> list[Any]:
    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _get(w: day.World) -> dict[str, Any]:
    answer = await w.mine.get(MINE)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _code(answer: Any) -> tuple[int, str | None]:
    return answer.status_code, answer.json().get("code")


async def _off(w: day.World, value: str | None = "off") -> None:
    await as_user(w.admin, ADMIN)
    answer = await w.admin.patch(day.ORG, json={"personal_apps": value})
    assert answer.status_code == 200, answer.text


# ───────────────────────────── what is offered ─────────────────────────────


async def test_a_member_is_offered_the_personal_apps_and_sees_their_own(mine: day.World) -> None:
    listed = (await mine.mine.get(day.PERSONAL)).json()
    others = (await mine.other.get(day.PERSONAL)).json()

    assert (listed["enabled"], [o["app"] for o in listed["offers"]]) == (True, ["my-day"])
    (mail,) = [n for n in listed["offers"][0]["needs"] if n["connector"] == "mailbox"]
    assert (mail["as"], mail["reads"], mail["operations"], mail["unshown"]["send_reply"]) == (
        "person",
        ["list_messages", "read_message"],
        ["draft_reply", "send_reply"],
        ["message_id"],
    )
    (item,) = listed["items"]
    assert (item["slug"], item["display"], item["update"], [n["connector"] for n in item["agreed"]]) == (
        "mine",
        "My day",
        None,
        ["diary", "mailbox"],
    )
    assert others["items"] == []


# ───────────────────────────── versions ─────────────────────────────


async def test_no_rollout_counts_a_personal_app(mine: day.World) -> None:
    project = await day.project_of()
    async with session_scope(orgs="*") as session:
        assert await rollouts._customers(session, project.org_id, "my-day", "my-day") == []


async def test_the_person_alone_moves_after_reading_what_it_asks(mine: day.World, tmp_path: Path) -> None:
    await day.upgrade(mine, tmp_path, _newer_app())

    before = await _get(mine)
    update = before["update"]
    assert (before["version"], update["version"], update["adds"]) == (
        "1.0.0",
        "1.1.0",
        ["`mailbox/search_messages`"],
    )
    assert "search_messages" not in str(before["agreed"])
    assert (await mine.other.post(f"{MINE}/version", json={"digest": update["digest"]})).status_code == 404

    stale = await mine.mine.post(f"{MINE}/version", json={"digest": "sha256:other"})
    assert _code(stale) == (409, "version_changed"), stale.text

    moved = await mine.mine.post(f"{MINE}/version", json={"digest": update["digest"]})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["version"], moved.json()["update"]) == ("1.1.0", None)
    project = await day.project_of()
    assert "search_messages" in project.app_agreed["mailbox"]["reads"]
    assert [g.role for g in await _rows(AppGrant)] == ["me"]

    again = await mine.mine.post(f"{MINE}/version", json={"digest": update["digest"]})
    assert _code(again) == (409, "no_newer_version"), again.text


# ───────────────────────────── one's own app ─────────────────────────────


async def test_the_person_changes_their_settings_and_nobody_else_does(mine: day.World) -> None:
    changed = await mine.mine.patch(MINE, json={"settings": {"signature": "R."}, "time_zone": "Europe/Paris"})
    assert changed.status_code == 200, changed.text
    assert (changed.json()["settings"], changed.json()["time_zone"]) == ({"signature": "R."}, "Europe/Paris")

    assert (await mine.other.patch(MINE, json={"settings": {}})).status_code == 404
    await as_user(mine.admin, ADMIN)
    route = f"{day.ORG}/apps/mine"
    for body in ({"settings": {}}, {"time_zone": "UTC"}, {"customer": "x"}, {"language": "fr"}):
        answer = await mine.admin.patch(route, json=body)
        assert _code(answer) == (403, "personal_app"), (body, answer.text)
    seen = (await mine.admin.get(route)).json()
    assert (seen["personal"], seen["settings"], seen["status"] != "suspended") == (True, {}, True)

    stopped = await mine.admin.patch(route, json={"status": "suspended"})
    assert stopped.status_code == 200, stopped.text
    assert (await _get(mine))["status"] == "suspended"


async def test_the_person_exports_their_data(mine: day.World) -> None:
    await day.start(mine.mine)

    asked = await mine.mine.post(f"{MINE}/exports")
    assert asked.status_code == 202, asked.text
    one = f"{MINE}/exports/{asked.json()['id']}"
    assert await exports.run(get_settings(), now=utcnow()) == 1

    assert (await mine.mine.get(one)).json()["status"] == "ready"
    file = await mine.mine.get(f"{one}/file")
    assert (file.status_code, file.content[:2]) == (200, b"PK")
    assert (await _get(mine))["latest_export"]["id"] == asked.json()["id"]
    for answer in [await mine.other.get(one), await mine.other.get(f"{one}/file")]:
        assert answer.status_code == 404, answer.text
    assert (await mine.other.post(f"{MINE}/exports")).status_code == 404


@pytest.mark.parametrize("by", ["the person", "an administrator"])
async def test_removing_the_app_erases_what_it_held(mine: day.World, by: str) -> None:
    await day.start(mine.mine)
    project = await day.project_of()
    assert await _rows(WorkItem, WorkItem.project_id == project.id)
    assert (await mine.other.delete(MINE)).status_code == 404

    if by == "the person":
        answer = await mine.mine.delete(MINE)
    else:
        await as_user(mine.admin, ADMIN)
        answer = await mine.admin.delete(f"{day.ORG}/apps/mine")

    assert answer.status_code == 204, answer.text
    assert await _rows(Project, Project.id == project.id) == []
    assert await _rows(WorkItem, WorkItem.project_id == project.id) == []
    assert await _rows(AppInstallation) == []
    assert (await mine.mine.get(day.PERSONAL)).json()["items"] == []


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("PATCH", "", {"settings": {}}),
        ("DELETE", "", None),
        ("POST", "/version", {"digest": "sha256:x"}),
        ("POST", "/phone-link", None),
        ("POST", "/exports", None),
        ("GET", "/exports/none", None),
        ("GET", "/exports/none/file", None),
    ],
)
async def test_a_token_does_nothing_with_the_app(
    mine: day.World, app: Any, method: str, path: str, body: dict[str, Any] | None
) -> None:
    token = await mint_token(app, day.ME, "*")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        client.headers["Authorization"] = f"Bearer {token}"
        answer = await client.request(method, f"{MINE}{path}", json=body)

    assert answer.status_code == 403, answer.text
    assert await _rows(AppInstallation)


# ───────────────────────────── their own phone ─────────────────────────────


async def _link(w: day.World) -> str:
    answer = await w.mine.post(f"{MINE}/phone-link")
    assert answer.status_code == 201, answer.text
    assert answer.headers["cache-control"] == "no-store"
    address, token = answer.json()["link"].split("#")
    assert address.endswith("/join")
    return str(token)


async def _join(app: Any, token: str) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as phone:
        return await phone.post(
            "/api/v1/public/apps/northwind/mine/join", json={"token": token, "client": "phone"}
        )


async def test_the_link_opens_the_app_once_for_its_person(mine: day.World, app: Any) -> None:
    token = await _link(mine)
    (invitation,) = await _rows(AppInvitation)
    assert invitation.expires_at.replace(tzinfo=utcnow().tzinfo) <= utcnow() + timedelta(minutes=15)

    opened = await _join(app, token)

    assert opened.status_code == 200, opened.text
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as phone:
        phone.headers["Authorization"] = f"Bearer {opened.json()['credential']}"
        theirs = await phone.get(day.app_url("mine"))
    assert theirs.status_code == 200, theirs.text
    assert len(await _rows(AppGrant)) == 1
    assert _code(await _join(app, token)) == (422, "invitation_not_usable")


async def test_a_link_ends_with_the_next_one_and_with_its_time(mine: day.World, app: Any) -> None:
    first = await _link(mine)
    second = await _link(mine)
    assert _code(await _join(app, first)) == (422, "invitation_not_usable")

    (live,) = [i for i in await _rows(AppInvitation) if i.revoked_at is None]
    await _set(AppInvitation, live.id, expires_at=utcnow() - timedelta(seconds=1))

    assert _code(await _join(app, second)) == (422, "invitation_not_usable")


async def test_a_link_somebody_else_made_opens_nothing(mine: day.World, app: Any) -> None:
    token = await _link(mine)
    (invitation,) = await _rows(AppInvitation)
    await _set(AppInvitation, invitation.id, invited_by=await day.user_id(day.OTHER))

    assert _code(await _join(app, token)) == (422, "invitation_not_usable")


async def test_a_link_opens_nothing_once_the_access_ended(mine: day.World, app: Any) -> None:
    token = await _link(mine)
    (grant,) = await _rows(AppGrant)
    await _set(AppGrant, grant.id, ended_at=utcnow())

    assert _code(await _join(app, token)) == (422, "invitation_not_usable")
    assert _code(await mine.mine.post(f"{MINE}/phone-link")) == (409, "grant_ended")


async def test_nobody_else_makes_a_link(mine: day.World) -> None:
    assert (await mine.other.post(f"{MINE}/phone-link")).status_code == 404
    await as_user(mine.admin, ADMIN)
    assert (await mine.admin.post(f"{MINE}/phone-link")).status_code == 404
    project = await day.project_of()
    await as_user(mine.admin, ADMIN)
    suspended = await mine.admin.patch(f"{day.ORG}/apps/mine", json={"status": "suspended"})
    assert suspended.status_code == 200, (suspended.text, project.id)

    assert _code(await mine.mine.post(f"{MINE}/phone-link")) == (409, "app_suspended")


# ───────────────────────────── turned off ─────────────────────────────


async def test_an_organisation_turns_personal_apps_off(mine: day.World, app: Any, tmp_path: Path) -> None:
    token = await _link(mine)
    item = await day.start(mine.mine)
    await day.reader_agent(mine.admin)
    await day.upgrade(mine, tmp_path, _newer_app())
    digest = (await _get(mine))["update"]["digest"]
    assert (await mine.mine.patch(day.ORG, json={"personal_apps": "on"})).status_code == 403

    await _off(mine)

    listed = (await mine.mine.get(day.PERSONAL)).json()
    assert (listed["enabled"], listed["offers"], len(listed["items"])) == (False, [], 1)
    for answer in (
        await day.install(mine.mine, "again"),
        await mine.mine.post(f"{MINE}/phone-link"),
        await mine.mine.post(f"{MINE}/version", json={"digest": digest}),
    ):
        assert _code(answer) == (403, "personal_apps_off"), answer.text
    assert _code(await _join(app, token)) == (422, "invitation_not_usable")
    refused = await day.call(mine.admin, item, "mailbox__list_messages")
    assert (refused["status_code"], refused["result"]["type"]) == (403, "personal_apps_off"), refused
    assert (await mine.mine.post(f"{MINE}/exports")).status_code == 202
    assert (await mine.mine.delete(MINE)).status_code == 204

    await _off(mine, None)
    assert (await day.install(mine.mine, "again")).status_code == 201


# ───────────────────────────── what their role is worth, by any door ─────────────────────────────


async def test_a_discussion_of_the_person_changes_nothing_of_their_app(mine: day.World) -> None:
    """Ask acts with rights it builds itself, not with a request's: they stop at the same line."""
    from tranibor_api.db.models import AgentSessionRecord, Organization
    from tranibor_api.rbac import PERSONAL_APP_PERMISSIONS
    from tranibor_api.services.conversation_launches import person_of

    (project,) = await _rows(Project, Project.app_person_id.is_not(None))
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, project.org_id)
        assert organisation is not None
        record = AgentSessionRecord(org_id=organisation.id, user_id=project.app_person_id)
        person = await person_of(session, record)
    assert person is not None
    assert person.project_roles.get(f"{organisation.slug}/{project.slug}"), "the control: they hold a role"
    held = person.permissions(organisation.slug, project.slug)
    assert held and held <= PERSONAL_APP_PERMISSIONS
