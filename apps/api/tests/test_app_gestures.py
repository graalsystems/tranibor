"""What a person of an app does: `decideInApp`, `startFromApp`, `uploadToApp` (S112-26).

The app is the fixture `field-desk` (`kits/app_scenes.py`). The action that follows a reminder goes to the
fake directory, the connector the tests of `after_person` use, so that what left is read where it arrived."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from tranibor_core import utcnow

from .agent_scopes_kit import ADMIN, as_user
from .conftest import without_postgres
from .kits import app_scenes as screens
from .kits.directory_actions import _directory, _play, _policy, graph  # noqa: F401 - fixture
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPEG = b"\xff\xd8\xff" + b"1" * 32
ORG = "/api/v1/orgs/northwind"
CALL = {"connector": "entra-acme", "operation": "create_user",
        "arguments": {"upn": "{{ params.to }}", "display_name": "{{ params.body }}"}}  # fmt: skip


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _count(model: Any, *where: Any) -> int:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int(
            (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()
        )


async def _decisions_delivered() -> int:
    from tranibor_api.temporal import get_temporal

    return len([1 for _wf, name, _payload in get_temporal().signals if "decision" in name])  # type: ignore[attr-defined]


async def _card(client: AsyncClient, scene: screens.Scene, item: str) -> dict[str, Any]:
    answer = await client.get(
        scene.url(f"/items/{item}"), headers=scene.headers, params={"screen": "reminders", "block": "to-send"}
    )
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _press(card: dict[str, Any], choice: str = "send", **more: Any) -> dict[str, Any]:
    chosen = next((c for c in card["choices"] if c["id"] == choice), {})
    body = {
        "screen": "reminders",
        "block": "to-send",
        "choice": choice,
        "request_id": card.get("request_id"),
        "seen": card["seen"],
    }
    if "values" in chosen:
        body["values"] = chosen["values"]
    return {**body, **more}


async def _decide(
    client: AsyncClient, scene: screens.Scene, item: str, body: dict[str, Any], key: str = "key-00000001"
) -> Any:
    return await client.post(
        scene.url(f"/items/{item}/decisions"), headers={**scene.headers, "Idempotency-Key": key}, json=body
    )


# ───────────────────────────── a decision ─────────────────────────────


async def test_two_taps_send_once(client: AsyncClient) -> None:
    from tranibor_api.db.models import AuditLog

    scene = await screens._scene()
    item, _request = await screens._reminder(scene)
    card = await _card(client, scene, item)
    body = _press(card)

    first = await _decide(client, scene, item, body)
    again = await _decide(client, scene, item, body)

    assert first.status_code == 202, first.text
    assert (again.status_code, again.json()) == (202, first.json())
    assert first.json()["card"]["status"] == "working" and first.json()["card"]["choices"] == []
    assert await _decisions_delivered() == 1
    (row,) = await _rows(AuditLog, AuditLog.action == "workitem.decision")
    assert (row.payload["canal"], row.payload["drawn_by"]) == ("app/acme", "blocks")

    other_key = await _decide(client, scene, item, body, "key-00000002")
    assert (other_key.status_code, other_key.json()["code"]) == (409, "already_decided"), other_key.text
    reused = await _decide(client, scene, item, {**body, "values": {"message": "Other."}})
    assert (reused.status_code, reused.json()["code"]) == (409, "key_reused"), reused.text
    assert await _decisions_delivered() == 1


@without_postgres
@pytest.mark.usefixtures("on_postgres")
@pytest.mark.parametrize("keys", [("key-same-001", "key-same-001"), ("key-one-0001", "key-two-0001")])
async def test_two_taps_at_once_send_once(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, keys: tuple[str, str]
) -> None:
    """The first transaction is held open while the second one arrives."""
    from tranibor_api.db.models import AppRequest
    from tranibor_api.services import human_decisions

    delivered = human_decisions.deliver_decision

    async def _slow(*args: Any) -> None:
        await asyncio.sleep(0.7)
        await delivered(*args)

    monkeypatch.setattr(human_decisions, "deliver_decision", _slow)
    scene = await screens._scene()
    item, _request = await screens._reminder(scene)
    body = _press(await _card(client, scene, item))

    async def _later() -> Any:
        await asyncio.sleep(0.2)
        return await _decide(client, scene, item, body, keys[1])

    one, two = await asyncio.gather(_decide(client, scene, item, body, keys[0]), _later())

    assert await _decisions_delivered() == 1
    if keys[0] == keys[1]:
        assert (one.status_code, two.status_code) == (202, 202), (one.text, two.text)
        assert one.json() == two.json()
    else:
        assert (one.status_code, two.status_code) == (202, 409), (one.text, two.text)
        assert two.json()["code"] == "already_decided"
    assert await _count(AppRequest) == 1


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_console_and_an_app_at_once_decide_once(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.services import human_decisions

    delivered = human_decisions.deliver_decision

    async def _slow(*args: Any) -> None:
        await asyncio.sleep(0.7)
        await delivered(*args)

    monkeypatch.setattr(human_decisions, "deliver_decision", _slow)
    scene = await screens._scene()
    item, request = await screens._reminder(scene)
    body = _press(await _card(client, scene, item))
    said = {"request_id": request, "kind": "reject", "reason": "Not this one."}
    console_client = AsyncClient(transport=client._transport, base_url="http://test")
    await as_user(console_client, ADMIN)
    (boss,) = await _rows(User, User.email == ADMIN)
    await screens._add(
        Membership(org_id=scene.org_id, user_id=boss.id, project_id=scene.project_id, role="project_owner")
    )

    async def _console() -> Any:
        await asyncio.sleep(0.2)
        return await console_client.post(f"/api/v1/work-items/{item}/decisions", json=said)

    app, console = await asyncio.gather(_decide(client, scene, item, body), _console())

    assert app.status_code == 202, app.text
    assert (console.status_code, console.json().get("code")) == (409, "already_decided"), console.text
    assert await _decisions_delivered() == 1


async def test_a_card_that_changed_is_not_decided(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppRequest, HumanRequest

    scene = await screens._scene()
    item, request_id = await screens._reminder(scene)
    body = _press(await _card(client, scene, item))
    await screens._output(scene, item, "message", "Pay now.", version=2)

    refused = await _decide(client, scene, item, body)

    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since"), refused.text
    now = refused.json()["card"]
    assert now["choices"][0]["values"] == {"message": "Pay now."} and now["seen"] != body["seen"]
    assert await _decisions_delivered() == 0
    (request,) = await _rows(HumanRequest, HumanRequest.id == request_id)
    assert request.decided_at is None
    # A refusal is not kept: the same key decides once the card was read again.
    assert await _count(AppRequest) == 0
    assert (await _decide(client, scene, item, _press(now))).status_code == 202


async def test_a_value_the_card_does_not_ask_is_refused(client: AsyncClient) -> None:
    scene = await screens._scene()
    item, _request = await screens._reminder(scene)
    card = await _card(client, scene, item)

    refused = await _decide(client, scene, item, _press(card, values={"message": "Hi.", "amount": 1}))
    on_no_form = await _decide(client, scene, item, _press(card, "leave", values={"message": "Hi."}))

    assert (refused.status_code, on_no_form.status_code) == (422, 422), (refused.text, on_no_form.text)
    assert await _decisions_delivered() == 0


async def test_leave_it_is_decided_on_the_other_transition(client: AsyncClient) -> None:
    scene = await screens._scene()
    item, _request = await screens._reminder(scene)

    left = await _decide(client, scene, item, _press(await _card(client, scene, item), "leave"))

    assert left.status_code == 202, left.text
    from tranibor_api.temporal import get_temporal

    (payload,) = [p for _w, name, p in get_temporal().signals if "decision" in name]  # type: ignore[attr-defined]
    said = payload if isinstance(payload, dict) else payload.model_dump(mode="json")
    assert (said["kind"], said["approved"], said["transition_id"]) == ("approval", True, "t-drop"), said


async def test_a_role_without_the_group_sees_no_choice_and_cannot_force_one(client: AsyncClient) -> None:
    document = screens._manifest()
    document["screens"][1]["roles"] = ["owner", "office"]
    owner = await screens._scene(document=document)
    item, _request = await screens._reminder(owner)
    owners = await _card(client, owner, item)
    office = await _an_other_person(owner, role="office")

    theirs = await _card(client, office, item)
    assert theirs["choices"] == [] and "request_id" not in theirs

    forced = await _decide(client, office, item, _press(owners, seen=theirs["seen"]))
    borrowed = await _decide(client, office, item, _press(owners), "key-00000002")

    assert forced.status_code == 422, forced.text
    assert (borrowed.status_code, borrowed.json()["code"]) == (409, "changed_since"), borrowed.text
    assert await _decisions_delivered() == 0


async def test_a_step_that_wants_a_recent_sign_in_asks_for_a_code(client: AsyncClient) -> None:
    from dataclasses import replace

    from tranibor_api.browser_sessions import app_session_value
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import Organization, UserSession

    scene = await screens._scene()
    item, _request = await screens._reminder(scene)
    card = await _card(client, scene, item)
    await screens._set(Organization, scene.org_id, settings={"approval_freshness_s": 60})
    # An app's session is as old as the sign-in that opened it: one opened an hour ago.
    (row,) = await _rows(UserSession, UserSession.app_installation_id == scene.installation_id)
    row.created_at = utcnow() - timedelta(hours=1)
    value = app_session_value(row, get_settings())
    scene = replace(scene, headers={"Authorization": f"Bearer cha_{value}"})

    refused = await _decide(client, scene, item, _press(card, "leave"))

    assert (refused.status_code, refused.json().get("code")) == (401, "code_required"), refused.text
    assert await _decisions_delivered() == 0
    # A task's completion needs none.
    assert (await _decide(client, scene, item, _press(card), "key-00000002")).status_code == 202


# ───────────────────────────── what leaves ─────────────────────────────


async def _to_the_directory(client: AsyncClient, scene: screens.Scene) -> dict[str, Any]:
    """The fixture's reminder, its sending pointed at the fake directory under `after_person`; returns the
    action of `t-send`."""
    import yaml
    from tranibor_api.db.models import WorkflowDef

    await _directory(client)
    await _policy(client, "after_person")
    (row,) = await _rows(WorkflowDef, WorkflowDef.id == scene.workflows["reminder"])
    doc = json.loads(json.dumps(row.json_doc))
    (send,) = [t for t in doc["transitions"] if t["id"] == "t-send"]
    send["action"]["effects"] = [{"effect": "connector.call", "with": CALL}]
    await screens._set(WorkflowDef, row.id, json_doc=doc, yaml=yaml.safe_dump(doc))
    return dict(send["action"])


async def _propose(
    scene: screens.Scene, item: str, request: str, spec: dict[str, Any], attempt: int = 1
) -> Any:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition

    async with session_scope(orgs="*") as session:
        project, row = await session.get(Project, scene.project_id), await session.get(WorkItem, item)
        assert project is not None and row is not None
        action = await propose_for_transition(
            session, project, row, spec, transition="t-send", attempt=attempt, workflow_id="wi-x",
            decided_by_request=request,
        )  # fmt: skip
        return action.id, action.status


async def test_the_text_not_edited_is_the_text_sent(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    """The six reminders of the fixture, each sent once with the text its card showed (after_person)."""
    scene = await screens._scene()
    spec = await _to_the_directory(client, scene)
    sent: list[str] = []
    for number in range(6):
        text = f"Reminder number {number}, with an accent é."
        item = await screens._item(
            scene, "reminder", "drafted", {"client": f"c{number}@acme.test", "amount": 10}
        )
        await screens._output(scene, item, "message", text)
        request = await screens._ask(scene, item, "t-approve", kind="task", payload=screens.TASK)
        card = await _card(client, scene, item)
        assert card["choices"][0]["values"] == {"message": text}
        body = _press(card)
        del body["values"]  # nobody typed anything, and the client sends nothing

        answer = await _decide(client, scene, item, body, f"key-reminder-{number}")
        assert answer.status_code == 202, answer.text
        action, status = await _propose(scene, item, request, spec)
        assert status == "approved"
        await _play(action)
        assert (await _propose(scene, item, request, spec, attempt=2))[1] == "pending_approval"
        sent.append(text)

    assert sorted(a["displayName"] for a in graph.accounts.values()) == sorted(sent)


async def test_what_the_person_changed_is_what_is_sent(
    client: AsyncClient, project: dict[str, Any], graph: Any
) -> None:
    scene = await screens._scene()
    spec = await _to_the_directory(client, scene)
    item, request = await screens._reminder(scene)
    body = _press(await _card(client, scene, item), values={"message": "My own words."}, drawn_by="page")

    assert (await _decide(client, scene, item, body)).status_code == 202
    action, _status = await _propose(scene, item, request, spec)
    await _play(action)

    assert [a["displayName"] for a in graph.accounts.values()] == ["My own words."]


# ───────────────────────────── a start ─────────────────────────────


async def _an_other_person(scene: screens.Scene, *, role: str = "owner") -> screens.Scene:
    """Another person of the same installation, with their own session."""
    from dataclasses import replace

    from starlette.requests import Request
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AppGrant, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = User(email=f"{role}-{next(screens._NUMBERS)}@example.org", display_name=role)
        session.add(user)
        await session.flush()
        session.add(
            AppGrant(org_id=scene.org_id, installation_id=scene.installation_id, user_id=user.id, role=role)
        )
        opened = await open_app_session(
            session,
            user,
            installation_id=scene.installation_id,
            client="browser",
            request=Request(
                {"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"}
            ),
            settings=get_settings(),
        )
        value = app_session_value(opened, get_settings())
    return replace(scene, user_id=user.id, headers={"Authorization": f"Bearer cha_{value}"})


async def _upload(
    client: AsyncClient, scene: screens.Scene, data: bytes, name: str = "image.jpg", media: str = "image/jpeg"
) -> Any:
    return await client.post(
        scene.url("/uploads"), headers=scene.headers, files={"file": (name, data, media)}
    )


async def _uploaded(client: AsyncClient, scene: screens.Scene, data: bytes = JPEG) -> str:
    answer = await _upload(client, scene, data)
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


async def _start(client: AsyncClient, scene: screens.Scene, key: str = "key-start-01", **body: Any) -> Any:
    said = {"screen": "new-quote", "block": "dictate", "values": {"client": "Camille"}, **body}
    return await client.post(
        scene.url("/starts"), headers={**scene.headers, "Idempotency-Key": key}, json=said
    )


async def _started(scene: screens.Scene) -> list[Any]:
    from tranibor_api.db.models import WorkItem

    return await _rows(WorkItem, WorkItem.project_id == scene.project_id)


async def test_a_start_opens_one_work_item(client: AsyncClient) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.temporal import get_temporal

    scene = await screens._scene()
    first = await _start(client, scene, values={"client": "Camille", "notes": "Two doors."})
    again = await _start(client, scene, values={"client": "Camille", "notes": "Two doors."})

    assert first.status_code == 201, first.text
    assert again.json() == first.json()
    assert first.json()["done"] == "The quote is being prepared" and first.json()["screen"] is None
    (item,) = await _started(scene)
    assert (item.title, item.id, item.start_held) == ("Quote for Camille", first.json()["item"], False)
    assert item.fields == {"client": "Camille", "notes": "Two doors."}
    assert item.initiated_by.startswith("person:")
    assert len(get_temporal().started) == 1  # type: ignore[attr-defined]
    (row,) = await _rows(AuditLog, AuditLog.action == "workitem.create")
    assert row.payload["canal"] == "app"
    reused = await _start(client, scene, values={"client": "Other"})
    assert (reused.status_code, reused.json()["code"]) == (409, "key_reused")


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_starts_at_once_open_one_work_item(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import tickets

    scene = await screens._scene()
    upload = await _uploaded(client, scene)
    created = tickets.create_work_item

    async def _slow(*args: Any, **more: Any) -> Any:
        item = await created(*args, **more)
        await asyncio.sleep(0.7)
        return item

    monkeypatch.setattr(tickets, "create_work_item", _slow)

    async def _later() -> Any:
        await asyncio.sleep(0.2)
        return await _start(client, scene, uploads=[upload])

    one, two = await asyncio.gather(_start(client, scene, uploads=[upload]), _later())

    assert (one.status_code, two.status_code) == (201, 201), (one.text, two.text)
    assert one.json() == two.json() and len(await _started(scene)) == 1


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_one_upload_goes_to_one_of_two_starts(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import tickets

    scene = await screens._scene()
    upload = await _uploaded(client, scene)
    created = tickets.create_work_item

    async def _slow(*args: Any, **more: Any) -> Any:
        await asyncio.sleep(0.7)
        return await created(*args, **more)

    monkeypatch.setattr(tickets, "create_work_item", _slow)

    async def _later() -> Any:
        await asyncio.sleep(0.2)
        return await _start(client, scene, "key-start-02", uploads=[upload])

    one, two = await asyncio.gather(_start(client, scene, uploads=[upload]), _later())

    assert (one.status_code, two.status_code) == (201, 422), (one.text, two.text)
    assert two.json()["code"] == "upload_gone" and len(await _started(scene)) == 1


async def test_two_photos_of_one_name_are_two_files(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppUpload, ArtifactRecord

    scene = await screens._scene()
    one = await _uploaded(client, scene, JPEG)
    two = await _uploaded(client, scene, PNG)

    answer = await _start(client, scene, uploads=[one, two])

    assert answer.status_code == 201, answer.text
    item = answer.json()["item"]
    files = await _rows(ArtifactRecord, ArtifactRecord.work_item_id == item)
    assert sorted((f.name, f.version) for f in files) == [("photo-1.jpg", 1), ("photo-2.png", 1)]
    assert all(f.run_id.startswith("person:") for f in files)
    assert {u.used_by for u in await _rows(AppUpload)} == {item}
    (row,) = await _started(scene)
    assert row.start_held is False
    # Taken: the same upload is not sent twice.
    again = await _start(client, scene, "key-start-02", uploads=[one])
    assert (again.status_code, again.json()["code"]) == (422, "upload_gone")


async def test_a_workflow_that_takes_no_photo_refuses_them(client: AsyncClient) -> None:
    document = screens._manifest()
    block = document["screens"][2]["blocks"][0]
    block["start"] = {"workflow": "request", "label": "New", "fields": ["number"], "photos": 3}
    scene = await screens._scene(document=document)
    upload = await _uploaded(client, scene)

    refused = await _start(client, scene, values={"number": "1"}, uploads=[upload])

    assert refused.status_code == 422, refused.text
    assert await _started(scene) == []


@pytest.mark.parametrize("failing", ["refuse_start_below_min", "start_work_item"])
async def test_photos_and_work_item_appear_together(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    from tranibor_api.db.models import AppRequest, AppUpload, ArtifactRecord
    from tranibor_api.errors import conflict
    from tranibor_api.services import tickets
    from tranibor_api.services.apps import gestures

    scene = await screens._scene()
    upload = await _uploaded(client, scene)

    async def _fail(*_args: Any, **_more: Any) -> None:
        raise conflict("not now")

    where = gestures if failing == "refuse_start_below_min" else tickets
    with monkeypatch.context() as patched:
        patched.setattr(where, failing, _fail)
        refused = await _start(client, scene, uploads=[upload])

    assert refused.status_code == 409, refused.text
    assert await _started(scene) == []
    assert await _count(ArtifactRecord) == 0 and await _count(AppRequest) == 0
    assert [u.used_by for u in await _rows(AppUpload)] == [None]
    # The same key, and the same upload, once the cause is gone.
    assert (await _start(client, scene, uploads=[upload])).status_code == 201


async def test_a_lost_answer_is_answered_even_though_the_uploads_are_gone(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppUpload

    scene = await screens._scene()
    upload = await _uploaded(client, scene)
    first = await _start(client, scene, uploads=[upload])
    for row in await _rows(AppUpload):
        await screens._set(AppUpload, row.id, expires_at=utcnow() - timedelta(minutes=1))

    again = await _start(client, scene, uploads=[upload])

    assert (again.status_code, again.json()) == (201, first.json()), again.text


async def test_somebody_else_s_upload_is_refused(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppUpload

    scene = await screens._scene()
    elsewhere = await screens._scene("beta")
    colleague = await _an_other_person(scene)
    theirs = await _uploaded(client, colleague)
    of_another_installation = await _uploaded(client, elsewhere)
    expired = await _uploaded(client, scene)
    await screens._set(AppUpload, expired, expires_at=utcnow() - timedelta(seconds=1))

    said = []
    for number, upload in enumerate((theirs, of_another_installation, expired, "no-such-upload")):
        refused = await _start(client, scene, f"key-other-{number}", uploads=[upload])
        assert refused.status_code == 422, refused.text
        said.append({k: v for k, v in refused.json().items() if k != "instance"})

    assert said[0]["code"] == "upload_gone" and all(one == said[0] for one in said)
    assert await _started(scene) == []


async def test_a_value_the_form_does_not_ask_is_refused(client: AsyncClient) -> None:
    scene = await screens._scene()

    outside = await _start(client, scene, values={"client": "C", "tracker": "x"})
    missing = await _start(client, scene, values={})

    assert (outside.status_code, missing.status_code) == (422, 422), (outside.text, missing.text)
    assert await _started(scene) == []


async def test_a_project_of_an_external_tracker_starts_nothing(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import tickets

    async def _external(*_args: Any) -> Any:
        return None, object()

    scene = await screens._scene()
    monkeypatch.setattr(tickets, "project_tracker", _external)

    assert (await _start(client, scene)).status_code == 409
    assert await _started(scene) == []


# ───────────────────────────── uploads ─────────────────────────────


async def test_a_file_is_judged_by_its_first_bytes(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppUpload
    from tranibor_api.object_store import object_store

    scene = await screens._scene()

    lied = await _upload(client, scene, b"<svg onload=alert(1)>", "a.png", "image/png")
    kept = await _upload(client, scene, PNG, "../../etc/passwd.exe", "text/html")
    large = await _upload(client, scene, JPEG + b"0" * (10 * 1024 * 1024))

    assert (lied.status_code, lied.json()["code"]) == (422, "not_accepted"), lied.text
    assert (large.status_code, large.json()["code"]) == (422, "too_large")
    assert kept.status_code == 201 and kept.json()["media_type"] == "image/png", kept.text
    (row,) = await _rows(AppUpload)
    assert row.storage_key == f"orgs/{scene.org_id}/app-uploads/{row.id}"
    assert await object_store().get(row.storage_key) == PNG


async def test_a_person_holds_twenty_files_at_most(client: AsyncClient) -> None:
    scene = await screens._scene()
    for _ in range(20):
        await _uploaded(client, scene)

    refused = await _upload(client, scene, JPEG)

    assert (refused.status_code, refused.json()["code"]) == (409, "too_many_uploads"), refused.text
    assert (await _upload(client, await _an_other_person(scene), JPEG)).status_code == 201


async def test_what_expired_is_deleted(client: AsyncClient) -> None:
    from tranibor_adapters.storage import ObjectStoreError
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AppRequest, AppUpload
    from tranibor_api.object_store import object_store
    from tranibor_api.services.apps import requests, uploads

    scene = await screens._scene()
    await _start(client, scene)
    await _uploaded(client, scene)
    (row,) = await _rows(AppUpload)

    assert await uploads.purge(get_settings(), now=utcnow()) == 0
    assert await requests.purge(get_settings(), now=utcnow() + timedelta(days=6)) == 0
    assert await uploads.purge(get_settings(), now=utcnow() + timedelta(hours=2)) == 1
    assert await requests.purge(get_settings(), now=utcnow() + timedelta(days=8)) == 1
    assert await _count(AppUpload) == 0 and await _count(AppRequest) == 0
    with pytest.raises(ObjectStoreError):
        await object_store().get(row.storage_key)
