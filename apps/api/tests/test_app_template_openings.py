# SPDX-License-Identifier: Apache-2.0
"""A template brings its schedules and its triggers, and an update of the app moves them (S112-74)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_contracts import ChatEvent

from .kits import app_fleet as kit
from .kits.mailbox import Mailbox, box, message
from .kits.mailbox import items_of as _items
from .kits.mailbox import mail_connector as _connector
from .kits.mailbox import poll_mail as _poll

__all__ = ["box"]

ORG, APPS = kit.ORG, kit.APPS

INVOICES = {
    "name": "invoices",
    "cron": "0 8 * * mon",
    "title": "Unpaid invoices, {window}",
    "workflow": "reminder",
}
DIGEST = {"name": "digest", "cron": "0 7 * * *", "title": "Digest", "workflow": "request"}
MAIL = {
    "name": "mail",
    "connector": "mailbox",
    "title": "{/subject}",
    "body": "{/text}",
    "when_open": "append",
    "workflow": "request",
    "fields": {"number": "/from/email"},
}
CHAT = {
    "name": "chat",
    "connector": "team-chat",
    "title": "{/text}",
    "workflow": "reminder",
    "when_open": "ignore",
}


def template(root: Path, version: str, **defaults: list[dict[str, Any]]) -> None:
    """The template of `version` ships these schedules and triggers."""
    path = root / "field-desk" / version / "templates" / "field-desk" / "manifest.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["defaults"].update(defaults)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "plugins"


Desk = Callable[..., Any]


@pytest.fixture
async def desk(client: AsyncClient, admin: str, root: Path) -> AsyncIterator[Desk]:
    """The fleet, after the templates of 1.0.0 and 1.1.0 were given what the test says."""
    opened: list[Any] = []
    built = kit.plugin

    async def make(first: dict[str, Any] | None = None, second: dict[str, Any] | None = None) -> AsyncClient:
        def with_openings(where: Path, version: str, app: Any = None) -> None:
            built(where, version, app)
            if said := {"1.0.0": first, "1.1.0": second or first}.get(version):
                template(where, version, **said)

        fleet = kit.fleet(client, root)
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(kit, "plugin", with_openings)
            signed_in = await fleet.__aenter__()
        opened.append(fleet)
        return signed_in

    yield make
    for fleet in opened:
        await fleet.__aexit__(None, None, None)


async def _project(slug: str) -> Any:
    from tranibor_api.db.models import AppInstallation, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (
            await session.execute(
                select(Project)
                .join(AppInstallation, AppInstallation.project_id == Project.id)
                .where(AppInstallation.slug == slug)
            )
        ).scalar_one()


async def _config(slug: str) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    config = (await _project(slug)).config
    return (
        {s["name"]: s for s in config.get("schedules") or []},
        {t["name"]: t for t in config.get("triggers") or []},
    )


async def _by_hand(client: AsyncClient, slug: str, change: Callable[[dict[str, Any]], None]) -> None:
    """The partner writes a customer's configuration."""
    project = await _project(slug)
    config = (await client.get(f"/api/v1/projects/{project.id}")).json()["config"]
    change(config)
    saved = await client.patch(f"/api/v1/projects/{project.id}", json={"config": config})
    assert saved.status_code == 200, saved.text


FIRST = {"schedules": [INVOICES], "triggers": [MAIL, CHAT]}


async def test_each_customer_has_its_own_in_its_own_zone_and_reads_its_own_mailbox(
    desk: Desk, box: Mailbox
) -> None:
    client = await desk(FIRST)
    await kit.make(client, "acme", time_zone="Europe/Paris")
    await kit.make(client, "baker", time_zone="Asia/Tokyo")

    for slug, zone in (("acme", "Europe/Paris"), ("baker", "Asia/Tokyo")):
        schedules, triggers = await _config(slug)
        assert schedules["invoices"]["time_zone"] == zone and schedules["invoices"]["cron"] == "0 8 * * mon"
        assert triggers["mail"]["connector"] == "mailbox" and triggers["mail"]["when_open"] == "append"

    acme, baker = await _project("acme"), await _project("baker")
    # Each customer's mailbox, under the one name the workflows call it: reserved to its project.
    for slug, project in (("acme", acme), ("baker", baker)):
        await _connector(project.id, f"{slug}-mailbox")
        await _named(f"{slug}-mailbox", "mailbox")
    box.add(message(1))
    for project in (acme, baker):
        await _poll({"id": project.id})
    box.add(message(2, subject="For whoever reads"))
    await _poll({"id": acme.id})

    assert [i.title for i in await _items({"id": acme.id})] == ["For whoever reads"]
    assert await _items({"id": baker.id}) == []


async def _named(connector: str, name: str) -> None:
    """The customer's project calls its mailbox `name`, as the installation's screen has it done."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == connector))).scalar_one()
        row.serves_as = name


async def test_the_organisation_s_chat_opens_nothing_in_a_customer_s_project(desk: Desk) -> None:
    client = await desk(FIRST)
    await kit.make(client, "acme")
    await kit.make(client, "baker")
    from tranibor_api.db.models import OrgConnector, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.triggers import from_chat

    acme = await _project("acme")
    async with session_scope(orgs="*") as session:
        session.add(
            OrgConnector(
                org_id=acme.org_id, name="team-chat", kind="chat", type="slack", config={}, status="ok"
            )
        )
    event = ChatEvent.model_validate(
        {
            "event_id": "e1",
            "source": "slack",
            "connector": "team-chat",
            "instance": "T1",
            "kind": "mention",
            "addressed": [],
            "text": "something said in the organisation",
            "actor": {"id": "U1"},
            "ts": "2026-12-30T09:00:00Z",
        }
    )
    async with session_scope(orgs="*") as session:
        admin = (await session.execute(select(User.id).where(User.email == kit.ADMIN))).scalar_one()
        assert await from_chat(session, acme.org_id, event, admin) == ("no_rule", None)
    for slug in ("acme", "baker"):
        assert await _items({"id": (await _project(slug)).id}) == []


SECOND_VERSION = {
    "schedules": [{**INVOICES, "cron": "0 9 * * mon"}, DIGEST],
    "triggers": [{**MAIL, "title": "Mail: {/subject}"}],
}


async def test_an_update_adds_changes_and_removes_them_and_going_back_restores_them(desk: Desk) -> None:
    client = await desk(FIRST, SECOND_VERSION)
    await kit.make(client, "acme", time_zone="Asia/Tokyo")
    await kit.upgrade(client)
    own = {"name": "ours", "cron": "0 6 * * *", "title": "Ours"}
    await _by_hand(client, "acme", lambda config: config["schedules"].append(own))
    before = await _config("acme")

    dry = kit.steps(await kit.start(client, dry_run=True))["acme"]
    assert dry["status"] == "planned", dry
    said = {c for c in dry["changes"] if c.startswith(("schedule ", "trigger "))}
    assert said == {
        "schedule `digest` added",
        "schedule `invoices` updated",
        "trigger `chat` removed",
        "trigger `mail` updated",
    }
    assert await _config("acme") == before

    there = await kit.start(client)
    assert await kit.drive(there["id"]) == "done"
    schedules, triggers = await _config("acme")
    assert schedules["invoices"]["cron"] == "0 9 * * mon" and schedules["digest"]["time_zone"] == "Asia/Tokyo"
    assert schedules["ours"]["title"] == "Ours"
    assert set(triggers) == {"mail"} and triggers["mail"]["title"] == "Mail: {/subject}"

    back = await kit.start(client, "1.0.0")
    assert await kit.drive(back["id"]) == "done"
    assert await _config("acme") == before


@pytest.mark.parametrize(
    ("change", "named"),
    [
        (lambda c: c["schedules"][0].update(cron="0 10 * * fri"), "schedule:invoices"),
        (lambda c: c.update(schedules=[]), "schedule:invoices"),
        (lambda c: c["triggers"][0].update(title="Theirs"), "trigger:mail"),
        (lambda c: c["schedules"].append({**DIGEST, "title": "Theirs"}), "schedule:digest"),
    ],
    ids=["changed", "removed", "trigger", "added-under-a-name-the-version-ships"],
)
async def test_one_changed_by_hand_stops_that_customer_by_name(
    desk: Desk, change: Callable[[dict[str, Any]], None], named: str
) -> None:
    client = await desk(FIRST, SECOND_VERSION)
    await kit.make(client, "acme")
    await kit.upgrade(client)
    await _by_hand(client, "acme", change)
    before = await kit.held("acme"), await _config("acme")

    dry = kit.steps(await kit.start(client, dry_run=True))["acme"]
    assert (dry["status"], dry["code"], dry["blocked_by"]) == ("failed", "workflow_edited", [named])
    rollout = await kit.start(client)
    assert await kit.drive(rollout["id"]) == "done"
    step = kit.steps(await kit.read(client, rollout["id"]))["acme"]
    assert (step["status"], step["blocked_by"]) == ("failed", [named])
    assert (await kit.held("acme"), await _config("acme")) == before


async def test_a_new_time_zone_of_the_customer_is_no_edit(desk: Desk) -> None:
    client = await desk(FIRST, SECOND_VERSION)
    await kit.make(client, "acme", time_zone="Europe/Paris")
    await kit.upgrade(client)
    moved = await client.patch(f"{APPS}/acme", json={"time_zone": "Asia/Tokyo"})
    assert moved.status_code == 200, moved.text
    rollout = await kit.start(client)
    assert await kit.drive(rollout["id"]) == "done"
    assert (await _config("acme"))[0]["invoices"]["time_zone"] == "Asia/Tokyo"
    assert kit.steps(await kit.read(client, rollout["id"]))["acme"]["status"] == "done"


async def test_a_customer_made_during_an_update_gets_the_target_s(desk: Desk) -> None:
    client = await desk(FIRST, SECOND_VERSION)
    kit.declare_fleet()
    await kit.make(client, "acme")
    await kit.upgrade(client)
    rollout = await kit.start(client)
    await kit.make(client, "baker")
    schedules, triggers = await _config("baker")
    assert set(schedules) == {"invoices", "digest"} and set(triggers) == {"mail"}
    assert await kit.drive(rollout["id"]) == "done"


async def test_a_template_without_them_is_unchanged(desk: Desk) -> None:
    client = await desk()
    await kit.make(client, "acme")
    config = (await _project("acme")).config
    assert config.get("schedules", []) == [] and config.get("triggers", []) == []
    await kit.upgrade(client)
    rollout = await kit.start(client)
    assert await kit.drive(rollout["id"]) == "done"
    assert (await _project("acme")).config == config


async def test_a_creation_request_that_states_its_own_keeps_them(desk: Desk) -> None:
    client = await desk(FIRST)
    mine = {"name": "mine", "cron": "0 6 * * *", "title": "Mine"}
    created = await client.post(
        f"{ORG}/projects",
        json={
            "slug": "by-hand",
            "name": "By hand",
            "template_ref": "plugin:field-desk/field-desk",
            "config": {"slug": "by-hand", "org": "northwind", "schedules": [mine]},
        },
    )
    assert created.status_code == 201, created.text
    config = created.json()["config"]
    assert [s["name"] for s in config["schedules"]] == ["mine"]
    assert [t["name"] for t in config["triggers"]] == ["mail", "chat"]


@pytest.mark.parametrize(
    "defaults",
    [
        {"schedules": [{**INVOICES, "workflow": "nowhere"}]},
        {"triggers": [{"name": "door", "title": "Door"}]},
    ],
    ids=["a-workflow-not-shipped", "a-public-address"],
)
async def test_an_installation_refuses_what_the_validator_refuses(
    desk: Desk, root: Path, defaults: dict[str, Any]
) -> None:
    """The stored files are what counts: they are read again here, without the validator."""
    from tranibor_api.services import templates

    original = templates.template_manifest

    async def tampered(*args: Any, **kwargs: Any) -> Any:
        manifest, folder = await original(*args, **kwargs)
        return {**manifest, "defaults": {**manifest["defaults"], **defaults}}, folder

    client = await desk()
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(templates, "template_manifest", tampered)
        body = {
            "plugin": "field-desk",
            "app": "field-desk",
            "slug": "acme",
            "customer": "Acme",
            "settings": {"trade_name": "Acme"},
        }
        refused = await client.post(APPS, json=body, headers={"Idempotency-Key": "key-for-acme"})
    assert refused.status_code == 422, refused.text
