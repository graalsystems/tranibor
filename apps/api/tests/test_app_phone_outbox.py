# SPDX-License-Identifier: Apache-2.0
"""A message a person sent leaves by their phone, once (S112-52, ADR 0391 point 7, ADR 0394).

The app is the fixture `field-desk`, whose reminder sends its text with `phone.message` here. A person presses
Send in the app, the action is proposed as the interpreter proposes it, played by the `ActionWorkflow` on a
Temporal test server, and the phone claims and reports through the app's routes.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

import pytest
import structlog
import yaml
from httpx import AsyncClient
from sqlalchemy import select
from starlette.requests import Request
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits import app_scenes as screens
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

QUEUE = "phone-outbox"
NUMBER = "+33612345678"
TEXT = "Hello,\n  your invoice {{ params.to }} {% raw %} is due 🙂\n"
PHONE = {"name": "Phone", "messages": False, "missed_calls": False, "sends": True}


@pytest.fixture(autouse=True)
def _declared() -> None:
    from tranibor_api.services.apps import phone_effect

    phone_effect.declare()


# ───────────────────────────── the customer and their phones ─────────────────────────────


def _document() -> dict[str, Any]:
    document = screens._manifest()
    reminders = next(s for s in document["screens"] if s["id"] == "reminders")
    reminders["blocks"].append(
        {
            "id": "followed",
            "type": "list",
            "source": {"workflow": "reminder", "states": ["drafted", "approved", "sent"]},
            "card": {"title": "{fields.client}"},
        }
    )
    return document


async def _by_phone(scene: screens.Scene) -> None:
    """The reminder sends its text by the phone."""
    from tranibor_api.db.models import WorkflowDef
    from tranibor_core.dsl.parser import parse_workflow

    flow = yaml.safe_load((screens.WORKFLOWS / "reminder.yaml").read_text(encoding="utf-8"))
    send = next(t for t in flow["transitions"] if t["id"] == "t-send")
    send["on_fail"] = {"to": "drafted", "max_attempts": 3, "escalate_to": "drafted"}
    send["action"] = {
        "kind": "phone.message",
        "title": "A reminder",
        "params": {"to": "{{ fields.number }}", "body": "{{ fields.message }}"},
        "effects": [
            {"effect": "phone.message", "with": {"to": "{{ params.to }}", "text": "{{ params.body }}"}}
        ],
    }
    model, _ = parse_workflow(yaml.safe_dump(flow, sort_keys=False))
    await screens._set(
        WorkflowDef,
        scene.workflows["reminder"],
        json_doc=model.model_dump(mode="json", by_alias=True, exclude_none=True),
    )


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _messages() -> list[Any]:
    from tranibor_api.db.models import AppPhoneMessage

    return await _rows(AppPhoneMessage)


async def _action(action_id: str) -> Any:
    from tranibor_api.db.models import Action

    (row,) = await _rows(Action, Action.id == action_id)
    return row


async def _open(user_id: str, installation_id: str) -> tuple[str, str]:
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = await session.get(User, user_id)
        assert user is not None
        opened = await open_app_session(
            session,
            user,
            installation_id=installation_id,
            client="phone",
            request=Request(
                {"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"}
            ),
            settings=get_settings(),
        )
        return opened.id, app_session_value(opened, get_settings())


@dataclass
class Phone:
    scene: screens.Scene
    sid: str

    async def claim(self, client: AsyncClient) -> list[dict[str, Any]]:
        answer = await client.post(self.scene.url("/device/outbox/claims"), headers=self.scene.headers)
        assert answer.status_code == 200, answer.text
        return list(answer.json()["items"])

    async def report(self, client: AsyncClient, message: str, outcome: str = "sent", **more: Any) -> Any:
        return await client.post(
            self.scene.url(f"/device/outbox/{message}/report"),
            headers=self.scene.headers,
            json={"outcome": outcome, **more},
        )


async def _phone(
    client: AsyncClient, scene: screens.Scene, *, user_id: str | None = None, **said: Any
) -> Phone:
    sid, value = await _open(user_id or scene.user_id, scene.installation_id)
    signed_in = replace(scene, headers={"Authorization": f"Bearer cha_{value}"})
    answer = await client.put(signed_in.url("/device"), headers=signed_in.headers, json={**PHONE, **said})
    assert answer.status_code == 200, answer.text
    return Phone(signed_in, sid)


async def _colleague(scene: screens.Scene) -> str:
    """Another person of the same customer, with a grant of the same role."""
    from tranibor_api.db.models import AppGrant, User

    user_id = await screens._add(User(email=f"other-{scene.app}@example.org", display_name="Other"))
    await screens._add(
        AppGrant(org_id=scene.org_id, installation_id=scene.installation_id, user_id=user_id, role="owner")
    )
    return user_id


async def _customer(slug: str = "acme", **fields: Any) -> tuple[screens.Scene, str, str]:
    scene = await screens._scene(slug, document=_document())
    await _by_phone(scene)
    item, request = await screens._reminder(
        scene, {"client": "Camille", "number": NUMBER, "message": "A kind reminder.", **fields}
    )
    return scene, item, request


async def _card(
    client: AsyncClient, scene: screens.Scene, item: str, block: str = "to-send"
) -> dict[str, Any]:
    answer = await client.get(
        scene.url(f"/items/{item}"), headers=scene.headers, params={"screen": "reminders", "block": block}
    )
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def _press(client: AsyncClient, scene: screens.Scene, item: str, text: str | None = None) -> Any:
    card = await _card(client, scene, item)
    chosen = next(c for c in card["choices"] if c["id"] == "send")
    values = {**chosen.get("values", {}), **({"message": text} if text is not None else {})}
    body = {
        "screen": "reminders",
        "block": "to-send",
        "choice": "send",
        "request_id": card["request_id"],
        "seen": card["seen"],
        "values": values,
    }
    return await client.post(
        scene.url(f"/items/{item}/decisions"),
        headers={**scene.headers, "Idempotency-Key": f"press-{item}"[:80]},
        json=body,
    )


async def _propose(scene: screens.Scene, item: str, request: str | None, attempt: int = 1) -> Any:
    """What the interpreter does after the decision: it moves the item, then proposes the action."""
    from tranibor_api.db.models import HumanRequest, Project, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, scene.project_id)
        row = await session.get(WorkItem, item)
        stored = await session.get(WorkflowDef, scene.workflows["reminder"])
        assert project is not None and row is not None and stored is not None
        if request:
            asked = await session.get(HumanRequest, request)
            assert asked is not None
            row.fields = {**(row.fields or {}), **((asked.decision or {}).get("values") or {})}
        row.state = "approved"
        await session.flush()
        spec = next(t for t in stored.json_doc["transitions"] if t["id"] == "t-send")["action"]
        action = await propose_for_transition(
            session,
            project,
            row,
            spec,
            transition="t-send",
            attempt=attempt,
            workflow_id=f"wi-{item}",
            decided_by_request=request,
        )
        return action.id


# ───────────────────────────── the workflow that plays it ─────────────────────────────


class Temporal:
    """A Temporal test server, with the platform's workers when asked: without them, what is signalled
    waits."""

    def __init__(self, environment: Any) -> None:
        self.environment = environment
        self.first: dict[str, Any] = {}

    @asynccontextmanager
    async def workers(self) -> AsyncIterator[None]:
        from tranibor_orchestrator.extension_parts import all_activities, all_workflows
        from tranibor_orchestrator.testing import workers_by_queue

        async with workers_by_queue(
            self.environment.client,
            activities=all_activities(),
            workflows=all_workflows(),
            workflow_queue=QUEUE,
        ):
            yield

    async def start(self, action_id: str) -> None:
        self.first[action_id] = await self.environment.client.start_workflow(
            "ActionWorkflow", {"action_id": action_id}, id=f"action-{action_id}", task_queue=QUEUE
        )

    async def ended(self, action_id: str) -> dict[str, Any]:
        """How the first run ended. Its own handle: awaiting it skips the server's time."""
        return dict(await asyncio.wait_for(self.first[action_id].result(), timeout=60))

    async def restarted(self, action_id: str) -> dict[str, Any]:
        """The run a settlement started."""
        from tranibor_api.services.action_relay import start_approved_actions

        await start_approved_actions(grace=timedelta(0))
        handle = self.environment.client.get_workflow_handle(f"action-{action_id}")
        return dict(await asyncio.wait_for(handle.result(), timeout=60))


@pytest.fixture
async def temporal(client: AsyncClient) -> AsyncIterator[Temporal]:
    from tranibor_api.temporal import RealTemporal, get_temporal, set_temporal
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    environment = await start_time_skipping_server()
    before = get_temporal()
    set_temporal(
        RealTemporal(
            environment.client.service_client.config.target_host, environment.client.namespace, QUEUE
        )
    )
    try:
        yield Temporal(environment)
    finally:
        set_temporal(before)
        await environment.shutdown()


async def _awaiting(action_id: str) -> None:
    for _ in range(600):
        if (await _action(action_id)).status == "awaiting_evidence":
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"the action never awaits its evidence: {(await _action(action_id)).status}")


async def _sent_by_the_person(client: AsyncClient, scene: screens.Scene, item: str, request: str) -> str:
    """Send is pressed in the app; the action it released. The interpreter is not there: it is told by
    the test."""
    from tranibor_api.temporal import FakeTemporal, get_temporal, set_temporal

    real = get_temporal()
    set_temporal(FakeTemporal())
    try:
        answer = await _press(client, scene, item)
        assert answer.status_code == 202, answer.text
        action_id = await _propose(scene, item, request)
    finally:
        set_temporal(real)
    return str(action_id)


async def _queued(
    client: AsyncClient, temporal: Temporal, scene: screens.Scene, item: str, request: str
) -> str:
    action_id = await _sent_by_the_person(client, scene, item, request)
    assert (await _action(action_id)).status == "approved"
    await temporal.start(action_id)
    await _awaiting(action_id)
    return action_id


async def _expire(later: timedelta = timedelta()) -> int:
    from tranibor_api.config import get_settings
    from tranibor_api.services.apps import outbox

    return await outbox.expire(get_settings(), now=utcnow() + later)


async def _delivery(client: AsyncClient, scene: screens.Scene, item: str) -> Any:
    return (await _card(client, scene, item, "followed")).get("delivery")


# ───────────────────────────── sent, once, by who pressed Send ─────────────────────────────


async def test_the_text_seen_is_the_text_queued(client: AsyncClient, temporal: Temporal) -> None:
    scene, item, request = await _customer(message=TEXT)
    phone = await _phone(client, scene)
    seen = (await _card(client, scene, item))["choices"][0]["values"]["message"]

    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        (row,) = await _messages()
        assert (seen, row.text, row.to, row.status) == (TEXT, TEXT, NUMBER, "queued")
        assert (row.decided_by, row.action_id) == (scene.user_id, action_id)
        assert await _delivery(client, scene, item) == {"state": "queued"}

        (claimed,) = await phone.claim(client)
        assert (claimed["to"], claimed["text"]) == (NUMBER, TEXT)
        assert (await _delivery(client, scene, item))["state"] == "sending"
        assert await phone.claim(client) == [], "not even to the device that has it"

        first = await phone.report(client, claimed["id"])
        again = await phone.report(client, claimed["id"])
        other = await phone.report(client, claimed["id"], "failed")
        assert (first.status_code, again.status_code, other.status_code) == (204, 204, 204), first.text
        assert await temporal.ended(action_id) == {"status": "succeeded", "effects": [0]}

    assert (await _action(action_id)).status == "succeeded"
    assert await _delivery(client, scene, item) == {"state": "sent"}


async def test_it_leaves_from_the_phone_of_who_sent_it(client: AsyncClient, temporal: Temporal) -> None:
    scene, item, request = await _customer()
    theirs = await _phone(client, scene, user_id=await _colleague(scene))
    silent = await _phone(client, scene, sends=False)
    mine = await _phone(client, scene)

    async with temporal.workers():
        await _queued(client, temporal, scene, item, request)
        assert await theirs.claim(client) == []
        assert await silent.claim(client) == []
        (claimed,) = await mine.claim(client)
        another = await _phone(client, scene)
        refused = await another.report(client, claimed["id"])
        assert refused.status_code == 404, refused.text
        assert (await theirs.report(client, claimed["id"])).status_code == 404


async def test_without_a_phone_nothing_is_decided(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppGrant, HumanRequest, UserSession

    scene, item, request = await _customer()

    async def refused() -> None:
        answer = await _press(client, scene, item)
        assert (answer.status_code, answer.json().get("code")) == (409, "phone_needed"), answer.text
        (asked,) = await _rows(HumanRequest, HumanRequest.id == request)
        assert asked.decided_at is None

    await refused()
    await _phone(client, scene, sends=False)
    await refused()
    await _phone(client, scene, user_id=await _colleague(scene))
    await refused()
    revoked = await _phone(client, scene)
    await screens._set(UserSession, revoked.sid, revoked_at=utcnow())
    await refused()
    idle = await _phone(client, scene)
    await screens._set(UserSession, idle.sid, idle_expires_at=utcnow() - timedelta(minutes=1))
    await refused()
    await _phone(client, scene)
    (grant,) = await _rows(AppGrant, AppGrant.user_id == scene.user_id)
    assert grant.ended_at is None
    assert (await _press(client, scene, item)).status_code == 202
    assert await _messages() == []


async def test_a_grant_that_ended_sends_nothing(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppGrant
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import outbox

    scene, _item, _request = await _customer()
    phone = await _phone(client, scene)
    async with session_scope(orgs="*") as session:
        found = await session.execute(outbox._sending_phones(scene.installation_id, scene.user_id, utcnow()))
        assert [sid for _device, sid in found.all()] == [phone.sid]
    (grant,) = await _rows(AppGrant, AppGrant.user_id == scene.user_id)
    await screens._set(AppGrant, grant.id, ended_at=utcnow())
    async with session_scope(orgs="*") as session:
        found = await session.execute(outbox._sending_phones(scene.installation_id, scene.user_id, utcnow()))
        assert found.all() == []


# ───────────────────────────── the ends: failed, expired, in doubt ─────────────────────────────


async def test_a_phone_that_could_not_send_is_a_failure(client: AsyncClient, temporal: Temporal) -> None:
    scene, item, request = await _customer()
    phone = await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        (claimed,) = await phone.claim(client)
        said = f"could not send to {NUMBER}: A kind reminder."
        answer = await phone.report(client, claimed["id"], "failed", detail=said)
        assert answer.status_code == 204, answer.text
        ended = await temporal.ended(action_id)
    action = await _action(action_id)
    assert (ended["status"], action.status) == ("failed", "failed"), ended
    assert action.error.endswith("the phone could not send it"), action.error
    assert (await _delivery(client, scene, item))["state"] == "failed"


async def test_a_lost_phone_leaves_a_doubt_and_no_second_message(
    client: AsyncClient, temporal: Temporal
) -> None:
    scene, item, request = await _customer()
    phone = await _phone(client, scene)
    other = await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        assert len(await phone.claim(client)) == 1
        assert await _expire(timedelta(minutes=2)) == 0, "its lease runs"
        assert await _expire(timedelta(minutes=4)) == 1
        assert (await temporal.ended(action_id))["status"] == "in_doubt"
        assert await _expire(timedelta(hours=30)) == 0
    assert (await _action(action_id)).status == "in_doubt"
    (row,) = await _messages()
    assert row.status == "in_doubt"
    assert await other.claim(client) == [] and await phone.claim(client) == []
    assert (await _delivery(client, scene, item))["state"] == "in_doubt"


async def test_a_late_report_closes_the_doubt(client: AsyncClient, temporal: Temporal) -> None:
    from tranibor_api.db.models import ActionEffect

    scene, item, request = await _customer()
    phone = await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        (claimed,) = await phone.claim(client)
        await _expire(timedelta(minutes=4))
        await temporal.ended(action_id)

        answer = await phone.report(client, claimed["id"])
        assert answer.status_code == 204, answer.text
        assert (await temporal.restarted(action_id))["status"] == "succeeded"
        assert (await phone.report(client, claimed["id"])).status_code == 204

    (effect,) = await _rows(ActionEffect, ActionEffect.action_id == action_id)
    (device,) = [row.device_id for row in await _messages()]
    assert effect.settlement["by"] == f"phone:{device}"
    assert (effect.settlement["outcome"], effect.attempts) == ("made", 1)
    assert len(await _messages()) == 1
    assert (await _delivery(client, scene, item))["state"] == "sent"


async def test_a_report_between_the_doubt_and_the_closing_is_not_lost(
    client: AsyncClient, temporal: Temporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import actions

    scene, item, request = await _customer()
    phone = await _phone(client, scene)

    async def lost(*_args: Any, **_more: Any) -> None:
        raise ConnectionError("temporal is away")

    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        (claimed,) = await phone.claim(client)
        # The row says doubt, and the action has not heard it yet.
        with monkeypatch.context() as patched:
            patched.setattr(actions, "signal_evidence", lost)
            await _expire(timedelta(minutes=4))
        assert (await _action(action_id)).status == "awaiting_evidence"

        early = await phone.report(client, claimed["id"])
        assert early.status_code == 503, early.text
        assert int(early.headers["Retry-After"]) > 0
        (row,) = await _messages()
        assert (row.status, row.reported_at) == ("in_doubt", None), "nothing is written: it is given again"

        await _expire()  # told again
        assert (await temporal.ended(action_id))["status"] == "in_doubt"
        assert (await phone.report(client, claimed["id"])).status_code == 204
        assert (await temporal.restarted(action_id))["status"] == "succeeded"
    assert (await _delivery(client, scene, item))["state"] == "sent"


async def test_a_report_whose_signal_is_lost_is_told_again(
    client: AsyncClient, temporal: Temporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import actions

    scene, item, request = await _customer()
    phone = await _phone(client, scene)

    async def lost(*_args: Any, **_more: Any) -> None:
        raise ConnectionError("temporal is away")

    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        (claimed,) = await phone.claim(client)
        with monkeypatch.context() as patched:
            patched.setattr(actions, "signal_evidence", lost)
            assert (await phone.report(client, claimed["id"])).status_code == 204
        assert (await _action(action_id)).status == "awaiting_evidence"
        await _expire()
        assert (await temporal.ended(action_id))["status"] == "succeeded"


async def test_a_message_never_claimed_is_a_failure_not_a_doubt(
    client: AsyncClient, temporal: Temporal
) -> None:
    scene, item, request = await _customer()
    phone = await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        assert await _expire(timedelta(hours=22, minutes=50)) == 0
        assert await _expire(timedelta(hours=23, minutes=1)) == 1
        ended = await temporal.ended(action_id)
    action = await _action(action_id)
    assert (ended["status"], action.status) == ("failed", "failed"), ended
    assert "it did not leave" in action.error
    assert await phone.claim(client) == []
    assert (await _delivery(client, scene, item))["state"] == "expired"


async def test_a_doubt_by_silence_of_a_message_that_never_left_is_undone(
    client: AsyncClient, temporal: Temporal
) -> None:
    """The pass was down until the deadline: the action closed in doubt. The row knows it never left."""
    scene, item, request = await _customer()
    await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        assert (await temporal.ended(action_id))["status"] == "in_doubt", "the deadline is skipped to"
        await _expire(timedelta(hours=25))
        assert (await temporal.restarted(action_id))["status"] == "failed"
    assert (await _messages())[0].status == "expired"


async def test_nothing_is_claimed_in_its_last_hour(client: AsyncClient, temporal: Temporal) -> None:
    from tranibor_api.db.models import AppPhoneMessage

    scene, item, request = await _customer()
    phone = await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        (row,) = await _messages()
        await screens._set(AppPhoneMessage, row.id, expires_at=utcnow() + timedelta(minutes=59))
        assert await phone.claim(client) == []
        await screens._set(AppPhoneMessage, row.id, expires_at=utcnow() + timedelta(minutes=61))
        assert len(await phone.claim(client)) == 1
        assert action_id


async def test_an_action_ended_otherwise_sends_nothing(client: AsyncClient, temporal: Temporal) -> None:
    from tranibor_api.db.models import Action

    scene, item, request = await _customer()
    phone = await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
    await screens._set(Action, action_id, status="failed")
    assert await phone.claim(client) == []


# ───────────────────────────── never without a person ─────────────────────────────


async def test_a_message_nobody_decided_is_not_queued(client: AsyncClient, temporal: Temporal) -> None:
    from tranibor_api.db.models import Action, Project, PushDelivery
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, EffectRefused, effect
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.schemas.actions import ActionCreate
    from tranibor_api.services.actions import propose

    scene, item, request = await _customer()
    await _phone(client, scene)
    await _sent_by_the_person(client, scene, item, request)
    second, unasked = await screens._reminder(scene, {"number": NUMBER, "message": "Again."})

    # A retry after a failure: the permit is spent. A timeout: no decision led here. An edited workflow
    # that names a request nobody decided.
    retried = await _propose(scene, item, request, attempt=2)
    timed_out = await _propose(scene, second, None)
    edited = await _propose(scene, second, unasked, attempt=2)
    # After an agent: its own proposal of the effect.
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, scene.project_id)
        assert project is not None
        proposed = await propose(
            session,
            project,
            ActionCreate(
                kind="phone.message",
                title="From an agent",
                effects=[{"effect": "phone.message", "with": {"to": NUMBER, "text": "Hi"}}],
            ),
            origin="tool",
            proposed_by={"kind": "agent", "id": "agent:clerk"},
            principal=SYSTEM,
        )
        agent = proposed.id

    for action_id in (retried, timed_out, edited, agent):
        assert (await _action(action_id)).status == "pending_approval", action_id
        async with session_scope(orgs="*") as session:
            action = await session.get(Action, action_id)
            project = await session.get(Project, scene.project_id)
            assert action is not None and project is not None
            context = EffectContext(session, action, project, key=f"{action_id}:0")
            with pytest.raises(EffectRefused, match="not approved"):
                await effect("phone.message")(context, {"to": NUMBER, "text": "Hi"})
    assert await _messages() == []
    assert await _rows(PushDelivery, PushDelivery.kind == "phone_outbox") == []


async def _approved(scene: screens.Scene, *, decisions: list[dict[str, Any]]) -> str:
    from tranibor_api.db.models import Action

    return await screens._add(
        Action(
            org_id=scene.org_id,
            project_id=scene.project_id,
            origin="transition",
            kind="phone.message",
            title="A reminder",
            params={},
            effects=[{"effect": "phone.message", "with": {}}],
            proposed_by={"kind": "system", "id": "system"},
            approval={},
            decisions=decisions,
            status="approved",
        )
    )


async def _play(scene: screens.Scene, action_id: str, key: str | None = None, **params: Any) -> Any:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect

    async with session_scope(orgs="*") as session:
        action = await session.get(Action, action_id)
        project = await session.get(Project, scene.project_id)
        assert action is not None and project is not None
        context = EffectContext(session, action, project, key=key or f"{action_id}:0")
        return await effect("phone.message")(context, {"to": NUMBER, "text": "Hi", **params})


def _by(scene: screens.Scene) -> list[dict[str, Any]]:
    return [{"by": f"{scene.app.upper()}@example.org", "decision": "approve"}]


async def test_replaying_the_effect_queues_one_row(client: AsyncClient) -> None:
    scene = await screens._scene(document=_document())
    action_id = await _approved(scene, decisions=_by(scene))
    first = await _play(scene, action_id)
    again = await _play(scene, action_id)
    assert first == again and first["await_evidence"]["silence"] == "doubt"
    (row,) = await _messages()
    assert (row.decided_by, row.effect_key) == (scene.user_id, f"{action_id}:0")


@pytest.mark.parametrize(
    ("params", "said"),
    [
        ({"to": "0612345678"}, "E.164"),
        ({"to": f"{NUMBER}\n"}, "E.164"),
        ({"text": "x" * 1001}, "over 1000"),
        ({"text": "  "}, "no text"),
        ({"within_hours": 1}, "within_hours"),
        ({"within_hours": 48}, "within_hours"),
    ],
)
async def test_what_is_not_queued(client: AsyncClient, params: dict[str, Any], said: str) -> None:
    from tranibor_api.effects import EffectRefused

    scene = await screens._scene(document=_document())
    action_id = await _approved(scene, decisions=_by(scene))
    with pytest.raises(EffectRefused, match=said) as refused:
        await _play(scene, action_id, **params)
    assert NUMBER[1:] not in str(refused.value) and "xxx" not in str(refused.value)
    assert await _messages() == []


async def test_it_needs_an_app_that_sends_a_person_and_room_in_the_month(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.effects import EffectRefused

    silent = _document()
    silent["phone"]["sends"] = False
    quiet = await screens._scene("quiet", document=silent)
    with pytest.raises(EffectRefused, match="does not declare `sends`"):
        await _play(quiet, await _approved(quiet, decisions=_by(quiet)))

    scene = await screens._scene(document=_document())
    for decisions in ([], [{"by": "policy", "decision": "approve"}]):
        with pytest.raises(EffectRefused, match="no person decided"):
            await _play(scene, await _approved(scene, decisions=decisions))
    action_id = await _approved(scene, decisions=_by(scene))
    with pytest.raises(EffectRefused, match="never to undo"):
        await _play(scene, action_id, key=f"{action_id}:0:compensation")

    await screens._set(AppInstallation, scene.installation_id, phone_messages_monthly=1)
    hours = await _play(scene, action_id, within_hours="3")
    until = hours["await_evidence"]["until"]
    assert until < (utcnow() + timedelta(hours=3, minutes=1)).isoformat()
    with pytest.raises(EffectRefused, match="month's limit"):
        await _play(scene, await _approved(scene, decisions=_by(scene)))
    assert len(await _messages()) == 1


async def test_the_phone_is_told_and_no_text_is_said(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    from tranibor_api.db.models import AuditLog, PushDelivery, PushSubscription
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_push

    scene = await screens._scene(document=_document())
    phone = await _phone(client, scene)
    subscription = await screens._add(
        PushSubscription(
            user_id=scene.user_id,
            session_id=phone.sid,
            installation_id=scene.installation_id,
            endpoint="https://push.example.org/p",
            endpoint_hash="h" * 64,
            device_name="Phone",
            host="push.example.org",
            p256dh="k",
            auth="a",
            kinds=[],
            confirmed_at=utcnow(),
        )
    )

    async def told() -> list[Any]:
        async with session_scope(orgs="*") as session:
            await web_push.enqueue_pending(session, utcnow())
        async with session_scope(orgs="*") as session:
            return await web_push.take(session, utcnow())

    assert await told() == []
    action_id = await _approved(scene, decisions=_by(scene))
    with structlog.testing.capture_logs() as logged, caplog.at_level(logging.INFO):
        await _play(scene, action_id, text="The secret words.")
        (work,) = await told()
        assert await told() == [], "once for one message"
        await phone.claim(client)
        await _expire(timedelta(minutes=4))
    assert (work.kind, work.payload["url"]) == ("phone_outbox", f"/a/northwind/{scene.app}/s")
    (delivery,) = await _rows(PushDelivery, PushDelivery.subscription_id == subscription)
    said = json.dumps([work.payload, logged, caplog.text], default=str)
    said += json.dumps([row.payload for row in await _rows(AuditLog)], default=str)
    assert "secret words" not in said and NUMBER[1:] not in said
    claims = [row for row in await _rows(AuditLog) if row.action == "app.message.claim"]
    assert [row.payload["messages"] for row in claims] == [[(await _messages())[0].id]], "ids, once"
    assert delivery.reference == (await _messages())[0].id
    async with session_scope(orgs="*") as session:
        row = await session.get(PushSubscription, subscription)
        assert row is not None
        assert await web_push._payload_of_row(session, row, delivery) is None, "nothing waits any more"


# ───────────────────────────── at once, on PostgreSQL ─────────────────────────────


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_phones_claim_one_message_once(client: AsyncClient) -> None:
    scene = await screens._scene(document=_document())
    phones = [await _phone(client, scene), await _phone(client, scene)]
    for _round in range(3):
        await _play(scene, await _approved(scene, decisions=_by(scene)))
        claims = await asyncio.gather(*(phones[n % 2].claim(client) for n in range(20)))
        given = [one["id"] for items in claims for one in items]
        assert len(given) == 1, given
    assert [row.status for row in await _messages()] == ["claimed"] * 3


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_workers_play_one_effect_at_once(client: AsyncClient) -> None:
    scene = await screens._scene(document=_document())
    action_id = await _approved(scene, decisions=_by(scene))
    results = await asyncio.gather(*(_play(scene, action_id) for _ in range(5)))
    assert len({r["message_id"] for r in results}) == 1
    assert len(await _messages()) == 1


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_reports_at_once_and_behind_the_wall(client: AsyncClient, temporal: Temporal) -> None:
    """The claim, the report and the late settlement through the app's walled session."""
    scene, item, request = await _customer()
    phone = await _phone(client, scene)
    async with temporal.workers():
        action_id = await _queued(client, temporal, scene, item, request)
        (claimed,) = await phone.claim(client)
        await _expire(timedelta(minutes=4))
        await temporal.ended(action_id)
        answers = await asyncio.gather(*(phone.report(client, claimed["id"]) for _ in range(6)))
        assert [a.status_code for a in answers] == [204] * 6, answers[0].text
        assert (await temporal.restarted(action_id))["status"] == "succeeded"
    assert (await _delivery(client, scene, item))["state"] == "sent"
