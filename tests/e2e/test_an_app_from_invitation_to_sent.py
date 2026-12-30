# SPDX-License-Identifier: Apache-2.0
"""A customer of an app, from the invitation to the mail that left (S112-71, ADR 0391 to 0393).

The API, the workflows on a Temporal server with the platform's workers, and PostgreSQL under the
application's role, so the walls stand (`TRANIBOR_TEST_DATABASE_URL`; skipped without it: on SQLite a
decision's row is not locked, and the worker may write over the mark of a person's session). The mail
providers are fake: what they were asked to send is the record of what left.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from .conftest import BridgedTemporal, login

PG_URL = os.environ.get("TRANIBOR_TEST_DATABASE_URL", "")
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.asyncio,
    pytest.mark.skipif(not PG_URL.startswith("postgresql"), reason="TRANIBOR_TEST_DATABASE_URL absent"),
]

ORG = "/api/v1/orgs/northwind"
ADMIN, SECOND = "admin@northwind.dev", "second-admin@northwind.dev"
OWNER = "owner@client.test"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "plugins" / "field-desk"
SEND = {"name": "send_message", "description": "send a message", "inputSchema": {"type": "object"}}


class _Running(BridgedTemporal):
    """The API's gateway, where the interpreter of a new work item really starts."""

    async def start_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        from temporalio.exceptions import WorkflowAlreadyStartedError

        with contextlib.suppress(WorkflowAlreadyStartedError):
            await self.client.start_workflow("WorkflowInterpreter", payload, id=workflow_id, task_queue="e2e")
        return workflow_id


@dataclass
class Bench:
    app: Any
    console: AsyncClient
    env: Any
    mails: list[tuple[str, Any]]
    provider: Any

    def client(self) -> AsyncClient:
        return AsyncClient(transport=ASGITransport(app=self.app), base_url="http://e2e")

    def sent(self) -> list[dict[str, Any]]:
        """The arguments of every mail the customer's provider was asked to send."""
        return [
            body["params"]["arguments"]
            for method, _, body in self.provider.received
            if method == "tools/call"
        ]


def _plugin(root: Path) -> None:
    """The fixture plugin, with the agent its reminder and its quote are drafted by."""
    target = root / "field-desk" / "1.0.0"
    shutil.copytree(FIXTURE, target)
    (target / "agents").mkdir()
    agent = yaml.safe_load((FIXTURE.parent / "hello" / "agents" / "greeter.yaml").read_text(encoding="utf-8"))
    agent["catalogue"].update(role="drafter", summary="Drafts a reminder.")
    agent["agent"].update(slug="drafter", display_name="Drafter", spec={"instructions": "Draft it."})
    (target / "agents" / "drafter.yaml").write_text(yaml.safe_dump(agent), encoding="utf-8")
    manifest = target / "plugin.yaml"
    document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    document["contents"]["agents"] = ["agents/drafter.yaml"]
    manifest.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    flow = target / "templates" / "field-desk" / "workflows" / "reminder.yaml"
    text = flow.read_text(encoding="utf-8")
    flow.write_text(
        text.replace("{ type: agent, role: brief }", "{ type: agent, role: brief, agent: drafter }"),
        encoding="utf-8",
    )


@pytest.fixture
def testkit() -> Iterator[Any]:
    """The PostgreSQL helpers of the API's suite. Their module sets that suite's environment when it is
    imported: not at collection, and not beyond this test."""
    with mock.patch.dict(os.environ):
        from tranibor_testkit import api

        yield api


@pytest.fixture
async def bench(tmp_path: Path, testkit: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Bench]:
    import tranibor_adapters
    from tranibor_adapters import AdapterSet
    from tranibor_adapters.fakes.mcp import FakeMcpServer
    from tranibor_adapters.tracker.internal import InternalTracker
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.main import create_app
    from tranibor_api.services.apps import mail as app_mail
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply
    from tranibor_api.temporal import FakeTemporal, set_temporal
    from tranibor_orchestrator.activities import base as activities
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    monkeypatch.setenv("TRANIBOR_PLUGIN_FILES_DIR", str(tmp_path / "plugin-files"))
    await db_session.dispose_engine()
    await testkit._prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", testkit._app_url(PG_URL))
    reset_settings_cache()
    await testkit._migrate()
    set_temporal(FakeTemporal())
    # One agent runtime and one gateway for every activity; the tracker stays the project's own.
    fakes, load_project = AdapterSet.fakes(), activities.load_project
    fakes.gateway.auto_usage = True

    async def loaded(session: Any, project_id: str) -> Any:
        bundle = await load_project(session, project_id)
        bundle.adapters.executor, bundle.adapters.gateway = fakes.executor, fakes.gateway
        # What these projects run in production, where the fakes switch would have put a fake of its own.
        bundle.adapters.tracker = InternalTracker()
        return bundle

    monkeypatch.setattr(activities, "load_project", loaded)
    provider = FakeMcpServer(tools=[dict(SEND)], accepts=lambda _bearer: True)
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", provider)
    mails: list[tuple[str, Any]] = []

    async def transport(kind: str, type_: str, configuration: Any, to: str, message: Any) -> None:
        mails.append((to, message))

    app_mail.set_transport(transport)
    _plugin(tmp_path / "plugins")
    use_plugin_supply(OfflineDirectory(tmp_path / "plugins"))

    async with session_scope(orgs="*") as session:
        session.add(Organization(slug="northwind", name="Northwind"))
    environment = await start_time_skipping_server()
    set_temporal(_Running(environment.client))
    application = create_app()
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://e2e") as console:
        try:
            yield Bench(application, console, environment, mails, provider)
        finally:
            await environment.shutdown()
            app_mail.set_transport(None)
            use_plugin_supply(None)
            set_temporal(None)
            await db_session.dispose_engine()
            await testkit._prepare_postgres()  # an empty schema for whatever follows
            reset_settings_cache()


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _until(seen: Callable[[], Awaitable[Any]], what: str) -> Any:
    """What `seen` returns once it returns something; the workflows go on meanwhile."""
    for _ in range(600):
        if found := await seen():
            return found
        await asyncio.sleep(0.1)
    raise AssertionError(f"never happened: {what}")


async def _installed(bench: Bench) -> dict[str, Any]:
    """The partner installs the plugin (two administrators), a customer and its mailbox."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    console = bench.console
    await login(console, ADMIN)
    added = await console.post(f"{ORG}/members", json={"email": SECOND, "role": "org_admin"})
    assert added.status_code in (200, 201), added.text
    asked = await console.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "field-desk", "version": "1.0.0"}
    )
    assert asked.status_code == 202, asked.text
    await login(console, SECOND)
    approved = await console.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    await login(console, ADMIN)

    smtp = {"host": "smtp.northwind.example", "port": 465, "from_address": "t@northwind.example"}
    relay = {"name": "relay", "kind": "notify", "type": "email", "config": smtp, "allow_egress": True}
    made = await console.post(f"{ORG}/connectors", json=relay)
    assert made.status_code == 201, made.text
    installed = await console.post(
        f"{ORG}/apps",
        headers={"Idempotency-Key": "install-acme-0001"},
        json={
            "plugin": "field-desk",
            "app": "field-desk",
            "slug": "acme",
            "customer": "Acme",
            "settings": {"trade_name": "Acme works"},
            "people": [{"email": OWNER, "role": "owner", "send_mail": True}],
        },
    )
    assert installed.status_code == 201, installed.text
    project = dict(installed.json()["project"])

    mailbox = {"name": "acme-mailbox", "type": "mcp", "config": {"url": "https://acme-mailbox.test/mcp"},
               "secret_refs": {"token": "env:CONNECTOR_ACME_MAILBOX"}}  # fmt: skip
    created = await console.post(f"{ORG}/connectors", json=mailbox)
    assert created.status_code == 201, created.text
    assert (await console.post(f"{ORG}/connectors/acme-mailbox/discover")).status_code == 200
    opened = await console.patch(
        f"{ORG}/connectors/acme-mailbox/operations/send_message", json={"policy": "after_person"}
    )
    assert opened.status_code == 200, opened.text
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "acme-mailbox"))
        ).scalar_one()
        row.exclusive_project_id, row.serves_as = project["id"], "mailbox"
        row.availability = "selected_projects"
    return project


async def _reminder(bench: Bench, project_id: str, client_address: str, **fields: str) -> str:
    """A reminder of the customer's, drafted by its agent and waiting for the owner."""
    from tranibor_api.db.models import HumanRequest

    made = await bench.console.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={
            "title": "Reminder",
            "workflow": "reminder",
            "fields": {"client": client_address, "amount": 480, "due_on": "2026-12-12", **fields},
        },
    )
    assert made.status_code == 201, made.text
    item = str(made.json()["id"])

    async def asked() -> Any:
        return await _rows(HumanRequest, HumanRequest.work_item_id == item)

    await _until(asked, "the owner is asked about the reminder")
    return item


@pytest.fixture(autouse=True)
def _mailbox_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONNECTOR_ACME_MAILBOX", "token-of-acme")


async def test_an_invited_person_edits_and_sends_and_only_that_leaves(bench: Bench) -> None:
    from tranibor_api.db.models import Action, WorkItem
    from tranibor_orchestrator.extension_parts import all_activities, all_workflows
    from tranibor_orchestrator.testing import workers_by_queue

    async with workers_by_queue(
        bench.env.client, activities=all_activities(), workflows=all_workflows(), workflow_queue="e2e"
    ):
        project = await _installed(bench)

        # The invitation, then a code.
        ((address, invitation),) = bench.mails
        assert address == OWNER
        token = re.search(r"/join#(\S+)", str(invitation.url))
        assert token, invitation.url
        joining = bench.client()
        joined = await joining.post(
            "/api/v1/public/apps/northwind/acme/join",
            json={"token": token[1], "client": "phone", "device_name": "Phone"},
        )
        assert joined.status_code == 200, joined.text
        app = bench.client()
        asked = await app.post("/api/v1/public/apps/northwind/acme/sign-in-codes", json={"email": OWNER})
        assert asked.status_code == 202, asked.text

        async def code() -> Any:
            return re.search(r"\b\d{6}\b", bench.mails[-1][1].body) if len(bench.mails) > 1 else None

        found = await _until(code, "the code is mailed")
        signed = await app.post(
            "/api/v1/public/apps/northwind/acme/sign-in",
            json={"email": OWNER, "code": found[0], "client": "phone", "device_name": "Phone"},
        )
        assert signed.status_code == 200, signed.text
        person = {"Authorization": f"Bearer {signed.json()['credential']}"}
        base = "/api/v1/me/apps/northwind/acme"

        # One reminder, edited and sent.
        item = await _reminder(bench, project["id"], "camille@client.test")
        card = await app.get(
            f"{base}/items/{item}", headers=person, params={"screen": "reminders", "block": "to-send"}
        )
        assert card.status_code == 200, card.text
        assert bench.sent() == []
        press = {
            "screen": "reminders",
            "block": "to-send",
            "choice": "send",
            "request_id": card.json()["request_id"],
            "seen": card.json()["seen"],
            "values": {"message": "Dear Camille, 480 euros were due."},
        }
        for _ in range(2):  # the phone tries again
            sent = await app.post(
                f"{base}/items/{item}/decisions",
                headers={**person, "Idempotency-Key": "press-00000001"},
                json=press,
            )
            assert sent.status_code == 202, sent.text

        async def left() -> Any:
            rows = await _rows(WorkItem, WorkItem.id == item)
            return rows[0].state == "sent"

        await _until(left, "the reminder is sent")
        one = [{"to": "camille@client.test", "body": "Dear Camille, 480 euros were due."}]
        assert bench.sent() == one
        (action,) = await _rows(Action, Action.work_item_id == item)
        assert action.status == "succeeded"

        # A quote with a photo.
        photo = b"\x89PNG\r\n\x1a\n" + b"0" * 32
        upload = await app.post(
            f"{base}/uploads", headers=person, files={"file": ("image.png", photo, "image/png")}
        )
        assert upload.status_code == 201, upload.text
        started = await app.post(
            f"{base}/starts",
            headers={**person, "Idempotency-Key": "start-00000001"},
            json={
                "screen": "new-quote",
                "block": "dictate",
                "values": {"client": "Camille", "notes": "a new gutter"},
                "uploads": [upload.json()["id"]],
            },
        )
        assert started.status_code == 201, started.text

        async def drafted() -> Any:
            rows = await _rows(WorkItem, WorkItem.id == started.json()["item"])
            return rows[0].state == "drafted"

        await _until(drafted, "the quote is drafted from what was sent")

        # A workflow edited in the project, and a work item moved by hand: nothing leaves.
        # It carries a text already, so that the send has everything it needs but the person's Send.
        moved = await _reminder(bench, project["id"], "dana@client.test", message="Never read by anybody.")
        flows = await bench.console.get(f"/api/v1/projects/{project['id']}/workflows/reminder")
        assert flows.status_code == 200, flows.text
        edited = flows.json()["yaml"].replace("version: 1", "version: 2", 1)
        published = await bench.console.put(
            f"/api/v1/projects/{project['id']}/workflows/reminder", json={"yaml": edited}
        )
        assert published.status_code == 200, published.text
        hand = await bench.console.post(
            f"/api/v1/work-items/{moved}/actions",
            json={
                "action": "migrate",
                "workflow_def_id": published.json()["id"],
                "state_mapping": {"drafted": "approved"},
            },
        )
        assert hand.status_code == 202, hand.text

        async def waiting() -> Any:
            return await _rows(Action, Action.work_item_id == moved)

        (held,) = await _until(waiting, "the send of the moved work item is proposed")
        assert held.status == "pending_approval", held.status
        await asyncio.sleep(1)
        assert bench.sent() == one
        await joining.aclose()
        await app.aclose()
