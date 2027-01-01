# SPDX-License-Identifier: Apache-2.0
"""A customer of an app is made in one request (S112-24, ADR 0393).

The plugin is the fixture `field-desk`, copied with one agent that its `reminder` workflow names, so that a
customer has an agent to pin."""

from __future__ import annotations

import asyncio
import io
import shutil
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_core import utcnow

from .agent_scopes_kit import add_member, as_user, make_project
from .conftest import SUITE_ON_POSTGRES
from .kits.exclusive_connectors import _reserve

ORG = "/api/v1/orgs/northwind"
APPS = f"{ORG}/apps"
FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins"
ADMIN, SECOND = "admin@northwind.dev", "second-admin@northwind.dev"
SECRET_WORDS = "zebra-umbrella-4417"  # made up; gitleaks:allow
SEND = {
    "name": "send_message",
    "description": "send a message",
    "inputSchema": {"type": "object"},
}


def _plugin(root: Path) -> None:
    """The fixture, with an agent its `reminder` workflow names, a price list each customer has its own of
    (S112-75) and a `gate_code` setting."""
    target = root / "field-desk" / "1.0.0"
    shutil.copytree(FIXTURES / "field-desk", target)
    app = target / "apps" / "field-desk.yaml"
    asked = yaml.safe_load(app.read_text(encoding="utf-8"))
    asked["settings"]["properties"]["gate_code"] = {"type": "string"}
    app.write_text(yaml.safe_dump(asked, sort_keys=False), encoding="utf-8")
    (target / "agents").mkdir()
    agent = yaml.safe_load((FIXTURES / "hello" / "agents" / "greeter.yaml").read_text(encoding="utf-8"))
    agent["catalogue"].update(role="drafter", summary="Drafts a reminder.")
    spec = {"instructions": "Draft it.", "knowledge": [{"slug": "{project}-price-list"}]}
    agent["agent"].update(slug="drafter", display_name="Drafter", spec=spec)
    (target / "agents" / "drafter.yaml").write_text(yaml.safe_dump(agent), encoding="utf-8")
    manifest = target / "plugin.yaml"
    document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    document["contents"]["agents"] = ["agents/drafter.yaml"]
    manifest.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    stack = target / "templates" / "field-desk" / "manifest.yaml"
    shipped = yaml.safe_load(stack.read_text(encoding="utf-8"))
    shipped["defaults"]["knowledge"] = [{"slug": "price-list", "name": "Price list", "per_project": True}]
    shipped["inputs"].append({"name": "gate_code", "type": "string"})
    stack.write_text(yaml.safe_dump(shipped, sort_keys=False), encoding="utf-8")
    flow = target / "templates" / "field-desk" / "workflows" / "reminder.yaml"
    flow.write_text(
        flow.read_text(encoding="utf-8").replace(
            "{ type: agent, role: brief }", "{ type: agent, role: brief, agent: drafter }"
        ),
        encoding="utf-8",
    )


@dataclass
class Mail:
    sent: list[tuple[str, Any]] = field(default_factory=list)


@pytest.fixture
def mail() -> Iterator[Mail]:
    from tranibor_api.services.apps import mail as app_mail

    box = Mail()

    async def transport(kind: str, type_: str, configuration: Any, to: str, message: Any) -> None:
        box.sent.append((to, message))

    app_mail.set_transport(transport)
    yield box
    app_mail.set_transport(None)


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(SEND)], accepts=lambda _bearer: True)
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    yield server


@pytest.fixture
async def desk(client: AsyncClient, admin: str, tmp_path: Path) -> Any:
    """The organisation's administrator, and `field-desk` installed."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    _plugin(tmp_path / "plugins")
    use_plugin_supply(OfflineDirectory(tmp_path / "plugins"))
    await as_user(client, ADMIN)
    body = {"source": "offline", "name": "field-desk", "version": "1.0.0"}
    asked = await client.post(f"{ORG}/plugins/install", json=body)
    assert asked.status_code == 202, asked.text
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    await as_user(client, ADMIN)
    await _marked_secret_as_an_earlier_version_could("gate_code")
    yield client
    use_plugin_supply(None)


async def _marked_secret_as_an_earlier_version_could(name: str) -> None:
    """A version installed before the validator refused secret settings (S112-75): its kept files say
    `writeOnly`."""
    from tranibor_api.db.models import OrgPlugin
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.plugin_files import app_at

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(OrgPlugin).where(OrgPlugin.name == "field-desk"))).scalar_one()
        files = await app_at(session, row.org_id, row.digest, "field-desk")
        assert files is not None
        files.document["settings"]["properties"][name]["writeOnly"] = True


def _body(slug: str, **more: Any) -> dict[str, Any]:
    return {
        "plugin": "field-desk",
        "app": "field-desk",
        "slug": slug,
        "customer": slug.title(),
        "settings": {"trade_name": f"{slug} services"},
        **more,
    }


async def _make(client: AsyncClient, slug: str, key: str | None = None, **more: Any) -> Response:
    headers = {"Idempotency-Key": key or f"key-for-{slug}"}
    return await client.post(APPS, json=_body(slug, **more), headers=headers)


async def _made(client: AsyncClient, slug: str, **more: Any) -> dict[str, Any]:
    response = await _make(client, slug, **more)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _read(client: AsyncClient, slug: str) -> dict[str, Any]:
    response = await client.get(f"{APPS}/{slug}")
    assert response.status_code == 200, response.text
    return dict(response.json())


def _codes(answer: dict[str, Any]) -> list[str]:
    return sorted(m["code"] for m in answer["missing"])


async def _count(model: Any, *where: Any) -> int:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int(
            (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()
        )


async def _user_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == email))).scalar_one())


async def _footprint() -> dict[str, int]:
    from tranibor_api.db.models import (
        AppInstallation,
        AppInvitation,
        AuditLog,
        Membership,
        OrgConnector,
        Project,
        ProjectAgent,
    )

    return {
        "projects": await _count(Project),
        "installations": await _count(AppInstallation),
        "invitations": await _count(AppInvitation),
        "memberships": await _count(Membership),
        "pins": await _count(ProjectAgent),
        "connectors": await _count(OrgConnector),
        "audit": await _count(AuditLog, AuditLog.action.in_(["app.install", "app.invitation.create"])),
    }


# ───────────────────────────── one request ─────────────────────────────


async def test_a_failure_leaves_no_project(
    desk: AsyncClient, mail: Mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services.apps import installations

    await _mailer(desk)
    before = await _footprint()
    record = installations._record

    async def at_the_last_step(session: Any, principal: Any, action: str, *args: Any, **more: Any) -> None:
        if action == "app.install":
            raise RuntimeError("the last step fails")
        await record(session, principal, action, *args, **more)

    monkeypatch.setattr(installations, "_record", at_the_last_step)
    people = [{"email": "owner@client.test", "role": "owner", "send_mail": True}]
    try:
        failed = await _make(desk, "acme", people=people)
    except RuntimeError as broke:
        assert "the last step fails" in str(broke)
    else:
        assert failed.status_code == 500, failed.text
    assert await _footprint() == before
    assert not mail.sent


async def _mailer(client: AsyncClient) -> None:
    smtp = {"host": "smtp.test", "port": 587, "from": "apps@northwind.dev"}
    body = {"name": "relay", "kind": "notify", "type": "email", "config": smtp, "allow_egress": True}
    made = await client.post(f"{ORG}/connectors", json=body)
    assert made.status_code == 201, made.text


async def test_the_project_is_confidential_and_pins_its_agents(desk: AsyncClient) -> None:
    from tranibor_api.db.models import Project, ProjectAgent
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import get_temporal

    answer = await _made(desk, "acme", time_zone="Europe/Paris")
    assert answer["may_open"] is True and answer["version"] == "1.0.0"
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, answer["project"]["id"])
        assert project is not None and project.confidential
        assert project.template_ref.startswith("plugin:field-desk/field-desk")
        pins = (
            (await session.execute(select(ProjectAgent).where(ProjectAgent.project_id == project.id)))
            .scalars()
            .all()
        )
        assert [p.version for p in pins] == [1]
        assert project.provision_state["inputs"]["vat_rate"] == 10
        assert project.status == "provisioning"
    from tranibor_api.db.models import AuditLog

    assert await _count(AuditLog, AuditLog.action == "project.provision") == 1
    assert any(p.get("project_slug") == "acme" or "acme" in wid for wid, p in get_temporal().started.items())


async def test_two_customers_of_one_plugin_reach_two_mailboxes(
    desk: AsyncClient, vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, call_of_operation

    projects = {}
    for slug in ("acme", "bolt"):
        projects[slug] = (await _made(desk, slug))["project"]
        await _mailbox(desk, monkeypatch, projects[slug], slug)
    for slug, project in projects.items():
        async with session_scope(orgs="*") as session:
            row = await session.get(Project, project["id"])
            assert row is not None
            action = Action(
                org_id=row.org_id, project_id=row.id, kind="x", title="x", params={}, effects=[],
                status="approved", proposed_by={"kind": "agent", "id": "drafter"}, justification="x",
                origin="workflow",
            )  # fmt: skip
            session.add(action)
            await session.flush()
            vendor.received.clear()
            await call_of_operation(EffectContext(session, action, row), "mailbox", "send_message", {})
        called = [h["authorization"] for m, h, _ in vendor.received if m == "tools/call"]
        assert called == [f"Bearer token-of-{slug}-mailbox"]
    assert projects["acme"]["id"] != projects["bolt"]["id"]


async def _mailbox(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    project: dict[str, Any],
    slug: str,
    *,
    reserve: bool = True,
    policy: str = "after_person",
) -> str:
    """The customer's own mailbox connector, as the console would declare it."""
    await as_user(client, ADMIN)
    name = f"{slug}-mailbox"
    variable = f"CONNECTOR_{name.upper().replace('-', '_')}_TEST"
    monkeypatch.setenv(variable, f"token-of-{name}")
    body = {"name": name, "type": "mcp", "config": {"url": f"https://{name}.test/mcp"},
            "secret_refs": {"token": f"env:{variable}"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/{name}/discover")).status_code == 200
    await _policy(client, name, policy)
    if reserve:
        await _reserve(name, project, "mailbox")
    return name


async def _policy(client: AsyncClient, name: str, policy: str) -> None:
    changed = await client.patch(f"{ORG}/connectors/{name}/operations/send_message", json={"policy": policy})
    assert changed.status_code == 200, changed.text


# ───────────────────────────── what is missing ─────────────────────────────


async def test_each_missing_item_disappears_when_it_is_done(
    desk: AsyncClient, vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import AppInstallation, WorkflowDef
    from tranibor_api.db.session import session_scope

    answer = await _made(desk, "acme")
    project = answer["project"]
    assert answer["status"] == "incomplete"
    by_code = {m["code"]: m for m in answer["missing"]}
    assert by_code["connector"]["name"] == "acme-mailbox"
    assert by_code["connector"]["server"] == "plugin:mailbox/mailbox"
    # `person`: nobody is invited or present
    assert "person" in by_code and "mail_sender" in by_code

    # setting: a required one emptied
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AppInstallation))).scalar_one()
        kept, row.settings = dict(row.settings), {"vat_rate": 10}
    assert "setting" in _codes(await _read(desk, "acme"))
    changed = await desk.patch(f"{APPS}/acme", json={"settings": kept})
    assert changed.status_code == 200, changed.text
    assert "setting" not in _codes(changed.json())

    # connector_shared, then connector
    await _mailbox(desk, monkeypatch, project, "acme", reserve=False)
    assert "connector_shared" in _codes(await _read(desk, "acme"))
    await _reserve("acme-mailbox", project, "mailbox")
    assert not {"connector", "connector_shared"} & set(_codes(await _read(desk, "acme")))

    # operation_waits, sends_alone
    await _policy(desk, "acme-mailbox", "approval")
    waits = [m for m in (await _read(desk, "acme"))["missing"] if m["code"] == "operation_waits"]
    assert [(m["name"], m["operation"]) for m in waits] == [("acme-mailbox", "send_message")]
    await _policy(desk, "acme-mailbox", "allowed")
    assert "sends_alone" in _codes(await _read(desk, "acme"))
    await _policy(desk, "acme-mailbox", "after_person")
    assert not {"operation_waits", "sends_alone"} & set(_codes(await _read(desk, "acme")))

    # workflow
    async with session_scope(orgs="*") as session:
        flows = (
            (
                await session.execute(
                    select(WorkflowDef).where(
                        WorkflowDef.project_id == project["id"], WorkflowDef.name == "quote"
                    )
                )
            )
            .scalars()
            .all()
        )
        was = [(f.id, f.is_active) for f in flows]
        for flow in flows:
            flow.is_active = False
    assert [m["name"] for m in (await _read(desk, "acme"))["missing"] if m["code"] == "workflow"] == ["quote"]
    async with session_scope(orgs="*") as session:
        for flow_id, active in was:
            flow = await session.get(WorkflowDef, flow_id)
            assert flow is not None
            flow.is_active = active
    assert "workflow" not in _codes(await _read(desk, "acme"))

    # group and person: the app's role `owner` answers for `owner`; nobody holds it
    assert "group" in _codes(await _read(desk, "acme")) or "person" in _codes(await _read(desk, "acme"))
    invited = await desk.post(f"{APPS}/acme/invitations", json={"email": "o@client.test", "role": "owner"})
    assert invited.status_code == 201, invited.text
    assert not {"group", "person"} & set(_codes(await _read(desk, "acme")))

    # mail_sender
    await _mailer(desk)
    after = await _read(desk, "acme")
    assert "mail_sender" not in _codes(after)
    assert _codes(after) in ([], ["transcription"])
    assert after["status"] == "ready"
    listed = await desk.get(APPS, params={"status": "ready"})
    assert [i["slug"] for i in listed.json()["items"]] == ["acme"]


async def test_a_shared_mailbox_is_said(
    desk: AsyncClient, vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = await _made(desk, "acme")
    await _mailbox(desk, monkeypatch, answer["project"], "acme", reserve=False)
    said = {m["code"]: m for m in (await _read(desk, "acme"))["missing"]}
    assert said["connector_shared"]["name"] == "acme-mailbox"
    assert "reserved" in said["connector_shared"]["says"]


async def test_what_a_person_sends_waits_for_nobody_else(
    desk: AsyncClient, vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import HumanRequest, Project, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition
    from tranibor_core import utcnow

    project = (await _made(desk, "acme"))["project"]
    await _mailbox(desk, monkeypatch, project, "acme")
    assert not {"operation_waits", "sends_alone"} & set(_codes(await _read(desk, "acme")))

    async def decide_and_send(number: int) -> dict[str, Any]:
        created = await desk.post(
            f"/api/v1/projects/{project['id']}/work-items",
            json={"title": f"Reminder {number}", "workflow": "reminder",
                  "fields": {"client": "Ann", "message": "Please pay"}},
        )  # fmt: skip
        assert created.status_code == 201, created.text
        item_id = str(created.json()["id"])
        async with session_scope(orgs="*") as session:
            item = await session.get(WorkItem, item_id)
            assert item is not None
            item.state = "drafted"
            request = HumanRequest(
                work_item_id=item_id, project_id=project["id"], transition_id="t-approve", kind="task",
                payload={"form": {"type": "object", "properties": {"message": {"type": "string"}}}},
                requested_at=utcnow(),
            )  # fmt: skip
            session.add(request)
            await session.flush()
            request_id = str(request.id)
        decided = await desk.post(
            f"/api/v1/work-items/{item_id}/decisions",
            json={"kind": "complete", "request_id": request_id, "values": {"message": "Please pay"}},
        )
        assert decided.status_code == 202, decided.text
        async with session_scope(orgs="*") as session:
            row = await session.get(Project, project["id"])
            item = await session.get(WorkItem, item_id)
            flow = (
                (
                    await session.execute(
                        select(WorkflowDef).where(
                            WorkflowDef.project_id == project["id"], WorkflowDef.name == "reminder"
                        )
                    )
                )
                .scalars()
                .first()
            )
            assert row is not None and item is not None and flow is not None
            transition = next(t for t in flow.json_doc["transitions"] if t["id"] == "t-send")
            action = await propose_for_transition(
                session, row, item, transition["action"], transition="t-send", attempt=1,
                workflow_id=f"wi-{number}", decided_by_request=request_id,
            )  # fmt: skip
            return {"status": action.status, "why": action.justification}

    sent = await decide_and_send(1)
    assert sent["status"] != "pending_approval", sent
    await _policy(desk, "acme-mailbox", "approval")
    assert "operation_waits" in _codes(await _read(desk, "acme"))
    assert (await decide_and_send(2))["status"] == "pending_approval"
    assert (await _read(desk, "acme"))["held"] == 1
    await _policy(desk, "acme-mailbox", "allowed")
    assert "sends_alone" in _codes(await _read(desk, "acme"))


# ───────────────────────────── the same key, the status ─────────────────────────────


async def test_the_same_key_makes_one_customer(desk: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation, Project

    people = [{"email": "owner@client.test", "role": "owner"}]
    first = await _made(desk, "acme", people=people)
    assert first["invitations"][0]["link"] and first["invitations"][0]["mailed"] is False
    again = await _made(desk, "acme", people=people)
    assert "invitations" not in again and again["slug"] == "acme"
    assert await _count(AppInstallation) == 1 and await _count(Project, Project.slug == "acme") == 1
    other = await _make(desk, "bolt", key="key-for-acme")
    assert other.status_code == 409 and other.json()["code"] == "key_reused", other.text
    taken = await _make(desk, "acme", key="another-key-1")
    assert taken.status_code == 409 and "acme" in taken.text, taken.text


@pytest.mark.skipif(not SUITE_ON_POSTGRES, reason="SQLite has one writer: nothing to race")
async def test_the_same_key_at_the_same_time_makes_one_customer(desk: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation

    answers = await asyncio.gather(*(_make(desk, "acme") for _ in range(3)))
    assert [a.status_code for a in answers] == [201, 201, 201], [a.text for a in answers]
    assert await _count(AppInstallation) == 1


async def test_a_suspended_customer_stays_suspended_when_it_is_read(desk: AsyncClient) -> None:
    await _made(desk, "acme")
    suspended = await desk.patch(f"{APPS}/acme", json={"status": "suspended"})
    assert suspended.json()["status"] == "suspended", suspended.text
    for _ in range(2):
        assert (await _read(desk, "acme"))["status"] == "suspended"
    listed = await desk.get(APPS, params={"status": "suspended"})
    assert [i["slug"] for i in listed.json()["items"]] == ["acme"]
    assert (await desk.get(APPS, params={"status": "incomplete"})).json()["items"] == []
    back = await desk.patch(f"{APPS}/acme", json={"status": "ready"})
    assert back.json()["status"] == "incomplete"


# ───────────────────────────── who reads what ─────────────────────────────


async def test_whoever_adds_a_customer_reads_it_only_if_the_team_says_so(desk: AsyncClient) -> None:
    await add_member(desk, "lead@northwind.dev", "viewer")
    lead = await _user_id("lead@northwind.dev")
    me = await _user_id(ADMIN)
    none_owns = await _make(desk, "zero", team=[{"user": lead, "role": "contributor"}])
    assert none_owns.status_code == 422, none_owns.text

    theirs = await _made(desk, "acme", team=[{"user": lead, "role": "project_owner"}])
    assert theirs["may_open"] is False
    assert (await desk.get(f"/api/v1/projects/{theirs['project']['id']}")).status_code in {403, 404}

    mine = await _made(
        desk, "bolt", team=[{"user": lead, "role": "project_owner"}, {"user": me, "role": "viewer"}]
    )
    assert mine["may_open"] is True
    from tranibor_api.db.models import Membership

    roles = await _count(Membership, Membership.project_id == mine["project"]["id"], Membership.user_id == me)
    assert roles == 1


async def test_an_administrator_without_a_role_sees_the_customer_and_none_of_its_work(
    desk: AsyncClient,
) -> None:
    from tranibor_api.db.models import AppInstallation, Project, WorkItem, WorkItemMessage
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await add_member(desk, "lead@northwind.dev", "viewer")
    lead = await _user_id("lead@northwind.dev")
    made = await _made(
        desk,
        "acme",
        team=[{"user": lead, "role": "project_owner"}],
        settings={"trade_name": "Acme services", "gate_code": SECRET_WORDS},
    )
    assert SECRET_WORDS not in str(made)
    async with session_scope(orgs="*") as session:
        item = WorkItem(
            project_id=made["project"]["id"], tracker_key="a#1", title=SECRET_WORDS, state="new",
            fields={"text": SECRET_WORDS},
        )  # fmt: skip
        session.add(item)
        await session.flush()
        project = await session.get(Project, made["project"]["id"])
        assert project is not None
        session.add(
            WorkItemMessage(
                org_id=project.org_id, project_id=project.id, work_item_id=item.id, via="message",
                source_id="m-1", sender="Ann", text=SECRET_WORDS, at=utcnow(),
            )
        )  # fmt: skip
    listed = await desk.get(APPS)
    assert [i["slug"] for i in listed.json()["items"]] == ["acme"], listed.text
    assert listed.json()["versions"] == [
        {"app": "field-desk/field-desk", "version": "1.0.0", "installations": 1}
    ]
    one = await desk.get(f"{APPS}/acme")
    assert one.status_code == 200 and one.json()["may_open"] is False
    again = await desk.patch(f"{APPS}/acme", json={"settings": {"trade_name": "Acme"}})
    assert again.status_code == 200, again.text
    items = await desk.get(f"/api/v1/projects/{made['project']['id']}/work-items")
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AppInstallation))).scalar_one()
        assert row.settings["gate_code"] == SECRET_WORDS  # kept, though no answer says it
    for response in (listed, one, again, items):
        assert SECRET_WORDS not in response.text
    assert items.status_code in {403, 404}


async def test_only_an_administrator_manages_apps(desk: AsyncClient) -> None:
    await _made(desk, "acme")
    await add_member(desk, "someone@northwind.dev", "viewer")
    await as_user(desk, "someone@northwind.dev")
    asked = [
        await desk.get(f"{ORG}/app-catalogue"),
        await desk.get(APPS),
        await _make(desk, "bolt"),
        await desk.get(f"{APPS}/acme"),
        await desk.patch(f"{APPS}/acme", json={"customer": "x"}),
        await desk.delete(f"{APPS}/acme"),
        await desk.get(f"{APPS}/no-such-app"),
    ]
    assert {a.status_code for a in asked} == {403}


# ───────────────────────────── the rest of the story ─────────────────────────────


async def test_the_catalogue_names_what_an_app_asks(desk: AsyncClient) -> None:
    listed = await desk.get(f"{ORG}/app-catalogue")
    assert listed.status_code == 200, listed.text
    (app,) = listed.json()["items"]
    assert (app["plugin"], app["app"], app["version"]) == ("field-desk", "field-desk", "1.0.0")
    assert {r["name"] for r in app["roles"]} == {"owner", "office"}
    assert app["needs"]["connectors"][0]["name"] == "mailbox"


async def test_what_is_refused_leaves_nothing(desk: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation

    before = await _footprint()
    bad = await _make(desk, "acme", settings={"vat_rate": "ten " + SECRET_WORDS})
    assert bad.status_code == 422, bad.text
    paths = {".".join(str(p) for p in e["loc"]) for e in bad.json()["errors"]}
    assert {"body.settings.trade_name", "body.settings.vat_rate"} <= paths, bad.text
    assert SECRET_WORDS not in bad.text
    pale = await _make(desk, "acme", look={"colour": "#ffff00"})
    assert pale.status_code == 422 and "1.05" in pale.text, pale.text
    stranger = await _make(desk, "acme", team=[{"user": "nobody", "role": "project_owner"}])
    assert stranger.status_code == 422, stranger.text
    assert (await _make(desk, "acme", time_zone="Mars/Base")).status_code == 422
    assert await _footprint() == before and await _count(AppInstallation) == 0


async def test_a_given_project_is_taken_only_when_it_fits(desk: AsyncClient) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    plain = await make_project(desk, "plain")
    refused = await _make(desk, "acme", project="plain")
    assert refused.status_code == 409 and refused.json()["code"] == "project_not_confidential", refused.text
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, plain["id"])
        assert row is not None
        row.confidential = True
    refused = await _make(desk, "acme", project="plain")
    assert refused.json()["code"] == "project_other_template", refused.text
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, plain["id"])
        assert row is not None
        row.template_ref = "plugin:field-desk/field-desk@1.0.0"
    made = await _made(desk, "acme", project="plain")
    assert made["project"]["slug"] == "plain"
    bound = await _make(desk, "bolt", project="plain")
    assert bound.json()["code"] == "project_bound", bound.text


async def test_the_list_is_searched_and_paged(desk: AsyncClient) -> None:
    for slug in ("acme", "bolt", "crux"):
        await _made(desk, slug)
    first = (await desk.get(APPS, params={"limit": 2})).json()
    assert [i["slug"] for i in first["items"]] == ["acme", "bolt"] and first["meta"]["has_more"]
    rest = (await desk.get(APPS, params={"limit": 2, "cursor": first["meta"]["next_cursor"]})).json()
    assert [i["slug"] for i in rest["items"]] == ["crux"]
    assert [i["slug"] for i in (await desk.get(APPS, params={"q": "BOL"})).json()["items"]] == ["bolt"]
    assert (await desk.get(APPS, params={"q": "%"})).json()["items"] == []
    assert (await desk.get(APPS, params={"app": "field-desk/other"})).json()["items"] == []


async def test_a_change_is_written_where_it_is_read(desk: AsyncClient) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    made = await _made(desk, "acme")
    changed = await desk.patch(
        f"{APPS}/acme",
        json={"settings": {"trade_name": "New name"}, "customer": "Acme & co", "reference": "R-1",
              "language": "fr", "look": {"colour": "#1d4ed8"}},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    answer = changed.json()
    assert answer["settings"] == {"trade_name": "New name", "vat_rate": 10}
    assert (answer["customer"], answer["reference"], answer["language"]) == ("Acme & co", "R-1", "fr")
    assert answer["look"] == {"colour": "#1d4ed8"} and answer["project"]["name"] == "Acme & co"
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, made["project"]["id"])
        assert project is not None and project.provision_state["inputs"]["trade_name"] == "New name"


async def test_a_removed_app_loses_its_people_and_keeps_its_project(desk: AsyncClient) -> None:
    from tranibor_api.db.models import (
        AppGrant,
        AppInstallation,
        AppInvitation,
        AppRollout,
        AppRolloutStep,
        Project,
        ProjectAgent,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    made = await _made(desk, "acme", people=[{"email": "o@client.test", "role": "owner"}])
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AppInstallation))).scalar_one()
        rollout = AppRollout(
            org_id=row.org_id, app="field-desk/field-desk", to_version="1.1.0", to_digest="sha256:0",
            status="running", started_at=utcnow(),
        )  # fmt: skip
        session.add(rollout)
        await session.flush()
        session.add(
            AppRolloutStep(
                rollout_id=rollout.id,
                org_id=row.org_id,
                installation_id=row.id,
                position=0,
                from_version="1.0.0",
            )
        )
    refused = await desk.delete(f"{APPS}/acme")
    assert refused.status_code == 409 and refused.json()["code"] == "rollout_running", refused.text
    async with session_scope(orgs="*") as session:
        for rollout in (await session.execute(select(AppRollout))).scalars():
            rollout.status = "done"
    gone = await desk.delete(f"{APPS}/acme")
    assert gone.status_code == 204, gone.text
    for model in (AppInstallation, AppInvitation, AppGrant):
        assert await _count(model) == 0, model
    assert await _count(ProjectAgent, ProjectAgent.project_id == made["project"]["id"]) == 0
    assert await _count(Project, Project.id == made["project"]["id"]) == 1


async def _add_again(values: dict[str, Any]) -> None:
    from tranibor_api.db.models import ProjectAgent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(ProjectAgent(**values))


async def test_removing_an_app_keeps_the_pins_the_project_already_held(desk: AsyncClient) -> None:
    from tranibor_api.db.models import ProjectAgent
    from tranibor_api.db.session import session_scope

    made = await _made(desk, "acme")
    held = ProjectAgent.project_id == made["project"]["id"]
    async with session_scope(orgs="*") as session:
        pin = (await session.execute(select(ProjectAgent).where(held))).scalar_one()
        by_hand = {c.name: getattr(pin, c.name) for c in ProjectAgent.__table__.columns if c.name != "id"}
    # Removed, then added again on the same project, which holds a pin of its own by then.
    assert (await desk.delete(f"{APPS}/acme")).status_code == 204
    assert await _count(ProjectAgent, held) == 0
    await _add_again(by_hand)
    again = await _make(desk, "acme", key="a-second-time", project=made["project"]["slug"])
    assert again.status_code == 201, again.text
    assert (await desk.delete(f"{APPS}/acme")).status_code == 204
    assert await _count(ProjectAgent, held) == 1


async def test_a_removed_customer_s_project_is_given_to_nobody_else(desk: AsyncClient) -> None:
    """Its work stays in it, and is the first customer's."""
    made = await _made(desk, "acme")
    project = made["project"]["slug"]
    assert (await desk.delete(f"{APPS}/acme")).status_code == 204
    other = await _make(desk, "bolt", project=project)
    assert (other.status_code, other.json()["code"]) == (409, "project_of_another_customer")
    back = await _make(desk, "acme", key="a-second-time", project=project)
    assert back.status_code == 201, back.text
    assert (await desk.delete(f"{APPS}/acme")).status_code == 204
    assert (await _make(desk, "bolt", key="bolt-again", project=project)).status_code == 409


async def test_a_name_from_another_organisation_is_not_shown(desk: AsyncClient) -> None:
    from tranibor_api.db.models import AppGrant, AppInstallation, User
    from tranibor_api.db.session import session_scope

    await _made(desk, "acme")
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AppInstallation))).scalar_one()
        elsewhere = User(email="ann@other.test", display_name="Ann as another organisation knows them")
        session.add(elsewhere)
        await session.flush()
        session.add(AppGrant(org_id=row.org_id, installation_id=row.id, user_id=elsewhere.id, role="office"))
    people = await desk.get(f"{APPS}/acme/people")
    assert people.status_code == 200, people.text
    assert "another organisation knows" not in people.text


async def test_the_mails_of_invitations_are_bounded(
    desk: AsyncClient, mail: Mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services.apps import people

    monkeypatch.setattr(people, "MAILS_AN_HOUR", 2)
    await _mailer(desk)
    await _made(desk, "acme")

    async def invite(number: int, send_mail: bool) -> Response:
        body = {"email": f"p{number}@client.test", "role": "office", "send_mail": send_mail}
        return await desk.post(f"{APPS}/acme/invitations", json=body)

    assert [(await invite(n, True)).status_code for n in (1, 2)] == [201, 201]
    third = await invite(3, True)
    assert third.status_code == 429 and third.json()["code"] == "too_many_invitation_mails", third.text
    without = await invite(3, False)
    assert without.status_code == 201 and without.json()["link"], without.text
    assert len(mail.sent) == 2


async def test_one_request_makes_a_customer_that_opens_on_a_phone(
    desk: AsyncClient, app: Any, mail: Mail
) -> None:
    await _mailer(desk)
    people = [{"email": "owner@client.test", "role": "owner", "send_mail": True}]
    made = await _made(desk, "acme", people=people)
    (invited,) = made["invitations"]
    assert invited["mailed"] is True and [to for to, _ in mail.sent] == ["owner@client.test"]
    token = invited["link"].rpartition("#")[2]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as phone:
        joined = await phone.post(
            "/api/v1/public/apps/northwind/acme/join", json={"token": token, "client": "phone"}
        )
    assert joined.status_code == 200, joined.text
    assert joined.json()["credential"] and not {"group", "person"} & set(_codes(await _read(desk, "acme")))


async def test_the_app_s_role_counts_as_a_member_of_the_group(desk: AsyncClient) -> None:
    from tranibor_api.db.models import AppGrant, AppInstallation, User
    from tranibor_api.db.session import session_scope

    project = (await _made(desk, "acme"))["project"]

    async def unknown() -> bool:
        read = await desk.get(f"/api/v1/projects/{project['id']}/readiness")
        assert read.status_code == 200, read.text
        return "people-group-owner" in read.text

    assert await unknown()
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AppInstallation))).scalar_one()
        holder = User(email="o@client.test", display_name="O")
        session.add(holder)
        await session.flush()
        session.add(AppGrant(org_id=row.org_id, installation_id=row.id, user_id=holder.id, role="owner"))
    assert not await unknown()


async def _bases() -> dict[str, tuple[str, list[str], str | None]]:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = (await session.execute(select(KnowledgeBase))).scalars()
        return {b.slug: (str(b.owner_project), list(b.projects), b.created_by) for b in found}


async def _with_a_document(slug: str, words: str) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        base = (await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == slug))).scalar_one()
        session.add(
            KnowledgeDocument(
                org_id=base.org_id, knowledge_base_id=base.id, filename=f"{slug}.md", title=slug,
                mime="text/markdown", size_bytes=len(words), digest=f"sha256:{slug}", markdown=words,
                status="ready",
            )
        )  # fmt: skip


async def _taken_away(client: AsyncClient, app: str) -> dict[str, str]:
    """The files of the customer's export."""
    from tranibor_api import object_store as module
    from tranibor_api.config import get_settings
    from tranibor_api.services.apps import exports

    before = module._store
    module._store = FakeObjectStore()
    try:
        asked = await client.post(f"{APPS}/{app}/exports")
        assert asked.status_code == 202, asked.text
        assert await exports.run(get_settings(), now=utcnow()) == 1
        got = await client.get(f"{APPS}/{app}/exports/{asked.json()['id']}/file")
        assert got.status_code == 200, got.text
    finally:
        module._store = before
    with zipfile.ZipFile(io.BytesIO(got.content)) as archive:
        return {name: archive.read(name).decode("utf-8", "replace") for name in archive.namelist()}


async def test_each_customer_has_its_own_base_and_it_goes_with_the_customer(desk: AsyncClient) -> None:
    """S112-75: a `per_project` base of the template is born with each customer, served to it alone, and
    removed with it; the other customer's stays."""
    await _made(desk, "acme")
    await _made(desk, "borealis")
    author = "own-template:plugin:field-desk/field-desk"
    assert await _bases() == {
        "acme-price-list": ("acme", ["acme"], author),
        "borealis-price-list": ("borealis", ["borealis"], author),
    }
    await _with_a_document("acme-price-list", "Tap ; unit ; 41")
    await _with_a_document("borealis-price-list", "Socket ; unit ; 97")
    exported = await _taken_away(desk, "acme")
    theirs = [text for name, text in exported.items() if name.startswith("knowledge/acme-price-list/")]
    assert theirs == ["Tap ; unit ; 41"]
    assert not [name for name in exported if "borealis" in name]

    removed = await desk.delete(f"{APPS}/acme")

    assert removed.status_code == 204, removed.text
    assert list(await _bases()) == ["borealis-price-list"]

    again = await _made(desk, "acme", project="acme")

    assert again["project"]["slug"] == "acme"
    assert sorted(await _bases()) == ["acme-price-list", "borealis-price-list"]


async def test_a_step_is_given_what_the_template_declares_and_no_secret(desk: AsyncClient) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.step_settings import settings_for_steps

    made = await _made(
        desk, "acme", settings={"trade_name": "Acme services", "gate_code": SECRET_WORDS, "vat_rate": 20}
    )
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, made["project"]["id"])
        assert project is not None
        assert await settings_for_steps(session, project) == {"trade_name": "Acme services", "vat_rate": 20}
