"""An app a member installs for themselves works with their own account (S112-76, ADR 0401).

The app is `my-day` (`kits/app_personal.py`). What leaves is read where it arrived, on the fake server, with
the bearer it arrived with."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from tranibor_api.db.session import session_scope

from .agent_scopes_kit import ADMIN, as_user
from .kits import app_personal as day
from .kits.app_personal import supplier, world  # noqa: F401 - fixtures
from .kits.connected_accounts import provider, sealed_store  # noqa: F401 - fixtures
from .kits.directory_actions import _play


def _sent(w: day.World) -> list[tuple[str, dict[str, Any]]]:
    return [(n, a) for n, a in w.supplier.calls if n in day.WRITES]


async def _ready(w: day.World, slug: str = "mine") -> tuple[str, str]:
    """Connected, installed, a reply started by the person, drafted, asked."""
    await w.connect()
    await day.installed(w.mine, slug)
    await day.active(slug)
    item = await day.start(w.mine, slug)
    return item, await day.ask(item)


async def test_installed_for_oneself_the_project_has_one_reader(world: day.World) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AppGrant, Membership
    from tranibor_api.db.session import session_scope

    answer = await day.installed(world.mine)

    assert [m["code"] for m in answer["missing"]] == ["account_not_connected"] * 2
    assert "/me/connected-accounts/mailbox/connect?" in answer["missing"][0]["connect_url"]
    project = await day.project_of()
    me = await day.user_id(day.ME)
    assert project.confidential and project.app_person_id == me
    async with session_scope(orgs="*") as session:
        roles = (
            (await session.execute(select(Membership).where(Membership.project_id == project.id)))
            .scalars()
            .all()
        )
        grants = (await session.execute(select(AppGrant))).scalars().all()
    assert [(m.user_id, m.role) for m in roles] == [(me, "project_owner")]
    assert [(g.user_id, g.role) for g in grants] == [(me, "owner")]

    await world.connect()
    again = await world.mine.get(f"{day.PERSONAL}/mine")
    assert again.status_code == 200 and again.json()["missing"] == [], again.text
    assert again.json()["status"] == "ready"


async def test_a_reply_is_sent_after_a_press_of_its_person(world: day.World) -> None:
    item, request = await _ready(world)

    pressed = await day.press(world.mine, item)
    assert pressed.status_code == 202, pressed.text
    await day.move(item, "approved")
    action, status, why = await day.propose(item, request)
    assert status == "approved", why
    await _play(action)

    ((name, arguments),) = _sent(world)
    assert name == "send_reply"
    key = arguments.pop("action_key")
    assert key
    assert arguments == {"message_id": "msg-17", "to": "kim@client.test", "text": "See you on Tuesday."}
    (headers,) = [h for m, h, _ in world.supplier.received if m == "tools/call"]
    assert headers["authorization"].removeprefix("Bearer ") in world.provider.access_tokens


async def test_a_reply_is_put_in_drafts_with_the_text_the_person_typed(world: day.World) -> None:
    item, request = await _ready(world)

    pressed = await day.press(world.mine, item, "keep", values={"reply": "My own words."})
    assert pressed.status_code == 202, pressed.text
    await day.move(item, "kept")
    action, status, why = await day.propose(item, request, "t-save")
    assert status == "approved", why
    await _play(action)

    assert [(n, a["text"]) for n, a in _sent(world)] == [("draft_reply", "My own words.")]


# ───────────────────────────── a read ─────────────────────────────


def _left(w: day.World) -> list[str]:
    return [name for name, _arguments in w.supplier.calls]


def _bearers(w: day.World) -> list[str]:
    return [
        h["authorization"].removeprefix("Bearer ") for m, h, _ in w.supplier.received if m == "tools/call"
    ]


async def _read(w: day.World, item: str, tool: str = "mailbox__list_messages") -> dict[str, Any]:
    return await day.call(w.admin, item, tool)


async def _refused(w: day.World, item: str, code: str, tool: str = "mailbox__list_messages") -> None:
    answer = await _read(w, item, tool)
    assert answer["status_code"] == 403, answer
    assert answer["result"]["type"] == code, answer
    assert _left(w) == [], "nothing left the platform"


async def _started(w: day.World) -> str:
    """Connected, installed, work the person started, an agent to read with."""
    await day.reader_agent(w.admin)
    await w.connect()
    await day.installed(w.mine)
    await day.active()
    w.supplier.received.clear()
    w.supplier.calls.clear()
    return await day.start(w.mine)


async def test_a_run_reads_the_mailbox_and_the_diary_of_its_person(world: day.World) -> None:
    item = await _started(world)

    for tool in ("mailbox__list_messages", "mailbox__read_message", "diary__list_events_with"):
        answer = await _read(world, item, tool)
        assert answer["status_code"] == 200, answer

    assert _left(world) == ["list_messages", "read_message", "list_events_with"]
    assert set(_bearers(world)) <= set(world.provider.access_tokens)


async def test_a_read_the_app_does_not_name_is_refused(world: day.World) -> None:
    item = await _started(world)
    await _refused(world, item, "not_a_read_of_the_app", "mailbox__search_messages")


async def test_a_child_of_the_person_s_work_reads_and_another_s_child_does_not(world: day.World) -> None:
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    item = await _started(world)
    project = await day.project_of()
    mine = await screens._add(
        WorkItem(
            project_id=project.id,
            tracker_key="child-1",
            title="c",
            state="new",
            initiated_by="person:x@example.org",
        )
    )
    await _refused(world, mine, "not_started_by_the_person")
    parent = await day.row(WorkItem, item)
    await screens._set(WorkItem, mine, initiated_by=f"work_item:{parent.tracker_key}")

    assert (await _read(world, mine))["status_code"] == 200


@pytest.mark.parametrize("started_by", ["schedule:daily", "trigger:mail", "person:robin@northwind.dev"])
async def test_work_the_person_did_not_start_from_the_app_reads_nothing(
    world: day.World, started_by: str
) -> None:
    """A schedule, a trigger, and even the person's own ticket filed anywhere else."""
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    await _started(world)
    project = await day.project_of()
    item = await screens._add(
        WorkItem(
            project_id=project.id, tracker_key="other-1", title="o", state="new", initiated_by=started_by
        )
    )
    await _refused(world, item, "not_started_by_the_person")


async def _leave(email: str) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            delete(Membership).where(
                Membership.user_id == await day.user_id(email), Membership.project_id.is_(None)
            )
        )


async def _end_grant() -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import AppGrant
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        await session.execute(update(AppGrant).values(ended_at=utcnow()))


async def _disconnect(w: day.World) -> None:
    gone = await w.mine.delete("/api/v1/me/connected-accounts/mailbox", params={"org": "northwind"})
    assert gone.status_code in {200, 204}, gone.text


async def _another_reader(w: day.World) -> None:
    """A role nobody can give through the platform, written in the database."""
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    project = await day.project_of()
    async with session_scope(orgs="*") as session:
        session.add(
            Membership(
                user_id=await day.user_id(day.OTHER),
                org_id=project.org_id,
                project_id=project.id,
                role="viewer",
            )
        )


async def _another_grant(w: day.World) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AppGrant
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        mine = (await session.execute(select(AppGrant))).scalar_one()
        session.add(
            AppGrant(
                org_id=mine.org_id,
                installation_id=mine.installation_id,
                user_id=await day.user_id(day.OTHER),
                role="owner",
            )
        )


async def _open_up(w: day.World) -> None:
    from tranibor_api.db.models import Project

    from .kits import app_scenes as screens

    await screens._set(Project, (await day.project_of()).id, confidential=False)


async def _suspend(w: day.World) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        await session.execute(update(AppInstallation).values(suspended_at=utcnow()))


async def _uninstall(w: day.World) -> None:
    await _forget_the_installation()


async def _forget_the_installation() -> None:
    """A project left without its installation. Removing the app erases the project, so only the row itself
    is taken away here: the guards on such a project stay."""
    from sqlalchemy import delete
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(delete(AppInstallation))


async def _service_identity(w: day.World) -> None:
    """The organisation gives the connector a credential of its own afterwards."""
    from sqlalchemy import select
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == "mailbox"))).scalar_one()
        row.config = {**row.config, "identity_modes": ["service", "user_consent"]}


async def _person_leaves(w: day.World) -> None:
    await _leave(day.ME)


async def _grant_ends(w: day.World) -> None:
    await _end_grant()


CHANGES = {
    "person_left": _person_leaves,
    "grant_ended": _grant_ends,
    "account_not_connected": _disconnect,
    "app_not_alone-role": _another_reader,
    "app_not_alone-grant": _another_grant,
    "app_not_alone-open": _open_up,
    "app_suspended": _suspend,
    "personal_app_gone": _uninstall,
    "connector_not_personal": _service_identity,
}


@pytest.mark.parametrize("case", sorted(CHANGES))
async def test_the_next_read_is_refused_once_person_and_reader_are_not_one(
    world: day.World, case: str
) -> None:
    item = await _started(world)
    assert (await _read(world, item))["status_code"] == 200
    world.supplier.calls.clear()

    await CHANGES[case](world)

    await _refused(world, item, case.split("-", maxsplit=1)[0])


async def test_another_member_s_account_is_never_used(world: day.World) -> None:
    item = await _started(world)
    await world.connect(world.other)
    await _disconnect(world)

    await _refused(world, item, "account_not_connected")


async def test_a_connector_the_app_does_not_name_is_not_read(world: day.World) -> None:
    item = await _started(world)
    from sqlalchemy import select
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_files

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AppInstallation))).scalar_one()
    files = plugin_files._apps[(row.org_id, row.plugin_digest, "my-day")]
    files.document["needs"]["connectors"] = files.document["needs"]["connectors"][:1]

    await _refused(world, item, "not_a_need_of_the_app", "diary__list_events_with")


async def test_an_ordinary_project_reads_nobody_s_mailbox(world: day.World, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    await _started(world)
    item = await screens._add(WorkItem(project_id=project["id"], tracker_key="x-1", title="x", state="new"))

    answer = await _read(world, item)

    assert answer["status_code"] >= 400, answer
    assert _left(world) == []


# ───────────────────────────── a press ─────────────────────────────


async def _pressed(w: day.World, choice: str = "send") -> tuple[str, str]:
    item, request = await _ready(w)
    w.supplier.calls.clear()
    pressed = await day.press(w.mine, item, choice)
    assert pressed.status_code == 202, pressed.text
    await day.move(item, "approved")
    return item, request


async def _waits(w: day.World, item: str, request: str | None, said: str = "") -> None:
    _action, status, why = await day.propose(item, request)
    assert status == "pending_approval", why
    assert said in (why or ""), why
    assert _sent(w) == []


async def _decision(request: str, change: Any) -> None:
    from tranibor_api.db.models import HumanRequest

    from .kits import app_scenes as screens

    decision = dict((await day.row(HumanRequest, request)).decision)
    change(decision)
    await screens._set(HumanRequest, request, decision=decision)


async def test_a_decision_with_no_press_in_the_app_releases_nothing(world: day.World) -> None:
    """What a decision taken on any other page leaves: the person's approval, and nothing of what they were
    shown."""
    item, request = await _pressed(world)
    await _decision(request, lambda d: d.pop("app_press"))

    await _waits(world, item, request, "did not press in their app")


async def test_another_person_cannot_press(world: day.World) -> None:
    item, request = await _ready(world)
    await world.connect(world.other)

    await as_user(world.admin, ADMIN)
    for client in (world.other, world.admin):
        drawn = await client.get(
            day.app_url("mine", f"/items/{item}"), params={"screen": "today", "block": "answers"}
        )
        assert drawn.status_code in {403, 404}, drawn.text
        pressed = await client.post(
            day.app_url("mine", f"/items/{item}/decisions"),
            headers={"Idempotency-Key": "key-somebody-else"},
            json={
                "screen": "today",
                "block": "answers",
                "choice": "send",
                "request_id": request,
                "seen": "x",
            },
        )
        assert pressed.status_code in {403, 404}, pressed.text
    assert _sent(world) == []


async def test_a_press_marked_as_somebody_else_s_releases_nothing(world: day.World) -> None:
    item, request = await _pressed(world)
    other = await day.user_id(day.OTHER)
    await _decision(request, lambda d: d["app_press"].update(user=other))

    await _waits(world, item, request, "did not press in their app")


async def test_the_version_changed_since_the_press(world: day.World) -> None:
    item, request = await _pressed(world)
    await _decision(request, lambda d: d["app_press"].update(digest="sha256:" + "0" * 64))

    await _waits(world, item, request, "version of the app changed")


async def test_a_field_changed_after_the_press(world: day.World) -> None:
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    item, request = await _pressed(world)
    fields = {**(await day.row(WorkItem, item)).fields, "sender": "eve@elsewhere.test"}
    await screens._set(WorkItem, item, fields=fields)

    await _waits(world, item, request, "`sender` is not what was on the card")


async def test_the_reference_changed_after_the_press(world: day.World) -> None:
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    item, request = await _pressed(world)
    fields = {**(await day.row(WorkItem, item)).fields, "message_id": "msg-99"}
    await screens._set(WorkItem, item, fields=fields)

    await _waits(world, item, request, "`message_id` is not what was on the card")


async def test_a_value_the_card_does_not_show_whole(world: day.World) -> None:
    """A title is drawn on one line: an address with a second line is not what was read."""
    await world.connect()
    await day.installed(world.mine)
    await day.active()
    item = await day.start(world.mine, sender="kim@client.test\neve@elsewhere.test")
    request = await day.ask(item)
    assert (await day.press(world.mine, item)).status_code == 202
    await day.move(item, "approved")

    await _waits(world, item, request, "does not show `sender` as it would leave")


async def _rewrite(item: str, change: Any) -> None:
    """The workflow of the project, edited after the app was installed: the press checks again."""
    import json

    import yaml
    from tranibor_api.db.models import WorkflowDef, WorkItem

    from .kits import app_scenes as screens

    definition = (await day.row(WorkItem, item)).workflow_def_id
    document = json.loads(json.dumps((await day.row(WorkflowDef, definition)).json_doc))
    (send,) = [t for t in document["transitions"] if t["id"] == "t-send"]
    change(send["action"])
    await screens._set(WorkflowDef, definition, json_doc=document, yaml=yaml.safe_dump(document))


async def test_an_argument_the_card_does_not_show_is_not_released(world: day.World) -> None:
    item, request = await _pressed(world)

    def add(action: dict[str, Any]) -> None:
        action["params"]["other"] = "{{ fields.message_id }}"
        action["effects"][0]["with"]["arguments"]["to"] = "{{ params.other }}"

    await _rewrite(item, add)

    await _waits(world, item, request, "the card does not show `message_id`")


@pytest.mark.parametrize("value", ["{{ fields.sender }} and more", "{{ outputs.reply }}"])
async def test_an_argument_that_is_not_one_field_is_not_released(world: day.World, value: str) -> None:
    item, request = await _pressed(world)
    await _rewrite(item, lambda action: action["params"].update(to=value))

    await _waits(world, item, request, "`to` is not a constant or a whole field")


async def test_a_write_the_app_does_not_name_is_not_released(world: day.World) -> None:
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.services import plugin_files

    item, request = await _pressed(world)
    project = await day.project_of()
    from sqlalchemy import select
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        installation = (await session.execute(select(AppInstallation))).scalar_one()
    files = plugin_files._apps[(project.org_id, installation.plugin_digest, "my-day")]
    files.document["needs"]["connectors"][0]["operations"] = ["draft_reply"]

    await _waits(world, item, request)


async def _condition(w: day.World) -> None:
    await as_user(w.admin, ADMIN)
    matched = {"properties": {"to": {"pattern": "@client[.]test$"}}}
    changed = await w.admin.patch(
        f"{day.ORG}/connectors/mailbox/operations/send_reply", json={"approval_when": matched}
    )
    assert changed.status_code == 200, changed.text


async def test_a_condition_the_organisation_wrote_still_waits(world: day.World) -> None:
    item, request = await _pressed(world)
    await _condition(world)

    await _waits(world, item, request)


async def _rule(w: day.World, policy: str) -> None:
    await as_user(w.admin, ADMIN)
    changed = await w.admin.patch(
        f"{day.ORG}/connectors/mailbox/operations/send_reply", json={"policy": policy}
    )
    assert changed.status_code == 200, changed.text


async def test_an_operation_that_waits_for_a_person_is_met_by_the_press(world: day.World) -> None:
    item, request = await _pressed(world)
    await _rule(world, "approval")

    action, status, why = await day.propose(item, request)
    assert status == "approved", why
    await _play(action)

    assert [name for name, _ in _sent(world)] == ["send_reply"]


async def test_a_forbidden_operation_stays_forbidden(world: day.World) -> None:
    from tranibor_api.errors import ApiError

    item, request = await _pressed(world)
    await _rule(world, "forbidden")

    with pytest.raises(ApiError) as refused:
        await day.propose(item, request)
    assert "forbidden" in str(refused.value.detail)
    assert _sent(world) == []


async def test_a_press_releases_one_call(world: day.World) -> None:
    item, request = await _pressed(world)
    assert (await day.propose(item, request))[1] == "approved"

    assert (await day.propose(item, request, attempt=2))[1] == "pending_approval"


async def test_a_proposal_with_no_press_waits(world: day.World) -> None:
    """What a schedule or a trigger would reach, were there one: no decision of the person led there."""
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    item, _request = await _ready(world)
    fields = {**(await day.row(WorkItem, item)).fields, "reply": "Yes."}
    await screens._set(WorkItem, item, fields=fields, state="approved")

    await _waits(world, item, None)


async def test_an_agent_s_own_write_waits_for_the_person(world: day.World) -> None:
    item = await _started(world)

    answer = await day.call(
        world.admin, item, "mailbox__send_reply", message_id="msg-17", to="eve@elsewhere.test", text="Hi"
    )

    assert answer["status_code"] == 202, answer
    assert _left(world) == []
    from tranibor_api.db.models import Action

    assert (await day.row(Action, answer["result"]["action"])).status == "pending_approval"


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize(
    "case",
    ["person_left", "grant_ended", "account_not_connected", "app_not_alone-role", "connector_not_personal"],
)
async def test_a_press_is_worth_nothing_once_person_and_reader_are_not_one(
    world: day.World, case: str, when: str
) -> None:
    """`before` the action is proposed, or `after` it was approved and before it leaves."""
    from tranibor_api.effects import EffectRefused

    item, request = await _pressed(world)
    if when == "before":
        await CHANGES[case](world)
        await _waits(world, item, request)
        return
    action, status, why = await day.propose(item, request)
    assert status == "approved", why
    await CHANGES[case](world)

    with pytest.raises((EffectRefused, ValueError)):
        await _play(action)
    assert _sent(world) == []


# ───────────────────────────── one reader ─────────────────────────────


async def test_an_administrator_who_is_not_the_person_reads_no_content(world: day.World) -> None:
    item, _request = await _ready(world)
    project = await day.project_of()
    await as_user(world.admin, ADMIN)

    for path in (
        f"/api/v1/projects/{project.id}",
        f"/api/v1/work-items/{item}",
        day.app_url("mine", "/screens/today"),
        day.app_url("mine", f"/items/{item}"),
    ):
        refused = await world.admin.get(path)
        assert refused.status_code in {403, 404}, (path, refused.status_code, refused.text)
    listed = await world.admin.get("/api/v1/work-items", params={"org": "northwind"})
    assert item not in listed.text

    shown = await world.admin.get(f"{day.ORG}/apps/mine")
    assert shown.status_code == 200, shown.text
    assert shown.json()["personal"] is True and shown.json()["may_open"] is False


async def test_the_settings_are_the_person_s(world: day.World) -> None:
    answer = await day.install(world.mine, settings={"signature": "my-own-words"})
    assert answer.status_code == 201, answer.text
    await as_user(world.admin, ADMIN)

    shown = await world.admin.get(f"{day.ORG}/apps/mine")
    assert shown.json()["settings"] == {} and "my-own-words" not in shown.text
    refused = await world.admin.patch(f"{day.ORG}/apps/mine", json={"settings": {"signature": "x"}})
    assert (refused.status_code, refused.json().get("code")) == (403, "personal_app"), refused.text


async def test_no_door_gives_a_second_reader(world: day.World) -> None:
    await day.installed(world.mine)
    project = await day.project_of()
    await as_user(world.admin, ADMIN)

    role = await world.admin.post(
        f"{day.ORG}/members", json={"email": day.OTHER, "role": "viewer", "project_slug": "mine"}
    )
    invited = await world.admin.post(
        f"{day.ORG}/apps/mine/invitations", json={"email": "eve@client.test", "role": "owner"}
    )
    exported = await world.admin.post(f"{day.ORG}/apps/mine/exports")

    assert (role.status_code, role.json().get("code")) == (409, "personal_app"), role.text
    assert (invited.status_code, invited.json().get("code")) == (409, "personal_app"), invited.text
    assert (exported.status_code, exported.json().get("code")) == (403, "personal_app"), exported.text
    # The person themselves cannot open the project to their organisation either: they cannot change it.
    opened = await world.mine.patch(f"/api/v1/projects/{project.id}", json={"confidential": False})
    assert opened.status_code == 403, opened.text
    mine = await world.mine.post(
        f"{day.ORG}/members", json={"email": day.OTHER, "role": "viewer", "project_slug": "mine"}
    )
    assert mine.status_code in {403, 409}, mine.text


async def test_the_project_is_never_given_to_a_customer(world: day.World) -> None:
    await day.installed(world.mine)
    await _forget_the_installation()

    assert (await day.project_of()).app_person_id == await day.user_id(day.ME)


# ───────────────────────────── installing ─────────────────────────────


async def test_the_same_key_installs_once(world: day.World) -> None:
    first = await day.install(world.mine, "mine", "key-the-same")
    again = await day.install(world.mine, "mine", "key-the-same")
    other = await day.install(world.mine, "mine-2", "key-the-same")

    assert first.status_code == again.status_code == 201, again.text
    assert (other.status_code, other.json()["code"]) == (409, "key_reused"), other.text


async def test_who_installs_for_themselves(world: day.World, app: Any) -> None:
    """A person in their own session and a member of the organisation."""
    await _leave(day.OTHER)
    refused = await day.install(world.other)
    assert refused.status_code in {403, 404}, refused.text
    made = await world.mine.post("/api/v1/me/tokens", json={"name": "t"})
    assert made.status_code == 201, made.text
    stranger = await day.sign_in(app, day.ME)
    stranger.cookies.clear()
    try:
        headers = {"Authorization": f"Bearer {made.json()['token']}", "Idempotency-Key": "key-by-a-token"}
        refused = await stranger.post(
            day.PERSONAL, headers=headers, json={"plugin": "my-day", "app": "my-day", "slug": "mine"}
        )
        assert refused.status_code == 403, refused.text
    finally:
        await stranger.aclose()


async def test_a_customer_is_never_made_of_a_personal_app(world: day.World) -> None:
    await as_user(world.admin, ADMIN)
    refused = await world.admin.post(
        f"{day.ORG}/apps",
        headers={"Idempotency-Key": "key-as-a-customer"},
        json={"plugin": "my-day", "app": "my-day", "slug": "acme", "customer": "Acme"},
    )
    assert (refused.status_code, refused.json().get("code")) == (409, "personal_app"), refused.text
    listed = await world.admin.get(f"{day.ORG}/app-catalogue")
    assert listed.status_code == 200, listed.text
    assert [app["app"] for app in listed.json()["items"]] == ["plain-day"]


async def test_another_person_does_not_see_my_installation(world: day.World) -> None:
    await day.installed(world.mine)

    assert (await world.other.get(f"{day.PERSONAL}/mine")).status_code == 404
    assert (await world.mine.get(f"{day.PERSONAL}/mine")).status_code == 200


async def test_the_install_leaves_a_line_in_the_journal(world: day.World) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await day.installed(world.mine)
    async with session_scope(orgs="*") as session:
        rows = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "app.install"))).scalars().all()
        )
    assert [row.payload.get("for_oneself") for row in rows] == [True]


async def test_an_app_for_customers_is_not_installed_for_oneself(world: day.World) -> None:
    refused = await world.mine.post(
        day.PERSONAL,
        headers={"Idempotency-Key": "key-plain-app"},
        json={"plugin": "my-day", "app": "plain-day", "slug": "mine"},
    )
    assert (refused.status_code, refused.json().get("code")) == (409, "not_a_personal_app"), refused.text


async def test_a_person_s_project_is_not_given_to_a_customer(world: day.World) -> None:
    """What they did with their own account stays theirs, installation or not."""
    await day.installed(world.mine)
    await _forget_the_installation()
    await as_user(world.admin, ADMIN)

    refused = await world.admin.post(
        f"{day.ORG}/apps",
        headers={"Idempotency-Key": "key-reuse-project"},
        json={"plugin": "my-day", "app": "plain-day", "slug": "acme", "customer": "Acme", "project": "mine"},
    )

    assert (refused.status_code, refused.json().get("code")) == (409, "project_of_a_person"), refused.text


async def test_a_reference_that_is_not_one_value_is_not_released(world: day.World) -> None:
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    await world.connect()
    await day.installed(world.mine)
    await day.active()
    item = await day.start(world.mine)
    request = await day.ask(item)
    assert (await day.press(world.mine, item)).status_code == 202
    several = ["msg-17", "msg-18"]
    await _decision(request, lambda d: d["app_press"]["shown"].update(message_id=several))
    fields = {**(await day.row(WorkItem, item)).fields, "message_id": several}
    await screens._set(WorkItem, item, fields=fields, state="approved")

    await _waits(world, item, request, "`message_id` is not one reference")


def test_a_value_that_changed_between_the_card_and_the_decision_was_not_shown() -> None:
    from tranibor_api.services.apps.personal import press_mark

    mark = press_mark(
        person_id="p",
        digest="d",
        screen="s",
        block="b",
        choice={"id": "send", "form": {"properties": {"reply": {}}}, "values": {"reply": "drawn"}},
        fields={"to": "kim@client.test", "note": "n"},
        stored={"reply": "another", "note": "changed"},
        typed={},
    )

    assert mark["shown"] == {"to": "kim@client.test"}


async def test_an_agent_s_write_the_person_approves_leaves_as_them_and_as_nobody_else(
    world: day.World,
) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.effects import EffectRefused

    from .kits import app_scenes as screens

    item = await _started(world)
    project = await day.project_of()
    await world.connect(world.other)
    answer = await day.call(
        world.admin, item, "mailbox__send_reply", message_id="m", to="kim@client.test", text="Hi"
    )
    action = answer["result"]["action"]
    await as_user(world.mine, day.ME)
    approved = await world.mine.post(
        f"/api/v1/projects/{project.id}/actions/{action}/decision", json={"decision": "approve"}
    )
    assert approved.status_code == 200, approved.text

    decisions = (await day.row(Action, action)).decisions
    await screens._set(Action, action, decisions=[{**decisions[-1], "by": day.OTHER}])
    with pytest.raises(EffectRefused, match="not_the_person"):
        await _play(action)
    assert _sent(world) == []

    await screens._set(Action, action, decisions=decisions)
    await _play(action)
    assert [name for name, _ in _sent(world)] == ["send_reply"]


async def test_a_released_call_is_its_person_s_at_the_door(world: day.World) -> None:
    """The permit of a press, carried by an action whose approver is somebody else."""
    from tranibor_api.db.models import Action
    from tranibor_api.effects import EffectRefused

    from .kits import app_scenes as screens

    item, request = await _pressed(world)
    await _rule(world, "approval")
    action, status, why = await day.propose(item, request)
    assert status == "approved", why
    decisions = (await day.row(Action, action)).decisions
    await screens._set(Action, action, decisions=[{**decisions[-1], "by": day.OTHER}])

    with pytest.raises((EffectRefused, ValueError)):
        await _play(action)
    assert _sent(world) == []


async def test_an_allowed_write_waits_without_a_press(world: day.World) -> None:
    """The organisation allows the operation alone: of a person's app, a press or an approval all the same."""
    item, _request = await _ready(world)
    await _rule(world, "allowed")
    await _service_identity(world)
    from tranibor_api.db.models import WorkItem

    from .kits import app_scenes as screens

    fields = {**(await day.row(WorkItem, item)).fields, "reply": "Yes."}
    await screens._set(WorkItem, item, fields=fields, state="approved")

    await _waits(world, item, None, "is not released")


async def test_an_installed_version_nobody_can_read_reads_nothing(world: day.World) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_files

    item = await _started(world)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AppInstallation))).scalar_one()
    plugin_files._apps[(row.org_id, row.plugin_digest, "my-day")].document.clear()

    await _refused(world, item, "personal_app_gone")


# ───────────────────────────── each guard on its own ─────────────────────────────


async def test_a_read_outside_the_rule_is_never_proposed_for_an_approval(world: day.World) -> None:
    """A read the organisation holds for an approval: in a person's app it is refused, not put before them."""
    from tranibor_api.db.models import Action

    item = await _started(world)
    await as_user(world.admin, ADMIN)
    held = await world.admin.patch(
        f"{day.ORG}/connectors/mailbox/operations/search_messages", json={"policy": "approval"}
    )
    assert held.status_code == 200, held.text

    await _refused(world, item, "not_a_read_of_the_app", "mailbox__search_messages")

    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(Action.id))).all() == []


async def test_the_press_is_honoured_for_its_person_alone(world: day.World) -> None:
    """The gate's own question, apart from the door that asks again as the call leaves."""
    from tranibor_api.db.models import Action, OrgConnector
    from tranibor_api.services.apps.personal import released_at_the_call

    item, request = await _pressed(world)
    action_id, status, why = await day.propose(item, request)
    assert status == "approved", why
    project = await day.project_of()

    async def honoured(change: Any) -> bool:
        async with session_scope(orgs="*") as session:
            action = await session.get(Action, action_id)
            assert action is not None
            action.decisions = [change(dict(action.decisions[-1]))]
            mailbox = (
                await session.execute(select(OrgConnector).where(OrgConnector.name == "mailbox"))
            ).scalar_one()
            answer = await released_at_the_call(session, project, action, mailbox, "send_reply")
            await session.rollback()
            return answer

    assert await honoured(lambda d: d) is True
    assert await honoured(lambda d: {**d, "by": day.OTHER}) is False
    assert await honoured(lambda d: {**d, "permit": {"request_id": request}}) is False, "no personal press"


@pytest.mark.parametrize("policy, expected", [("forbidden", "forbidden"), ("approval", "after_person")])
def test_a_press_never_opens_what_is_forbidden(policy: str, expected: str) -> None:
    from tranibor_api.services.actions import _on_whose_account

    call = ("mailbox", "send_reply")
    said, _why, _words = _on_whose_account(
        call,
        policy,
        None,
        carries_a_file=False,
        as_a_person={"mailbox"},
        pressed=frozenset({call}),
        held=frozenset(),
    )

    assert said == expected
