# SPDX-License-Identifier: Apache-2.0
"""Customers move from one version of an app to the next, a few first (S112-43, ADR 0393, ADR 0396)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import delete, select

from .agent_scopes_kit import add_member, as_user
from .kits import app_fleet as kit
from .kits.app_people import Customer, a_person, a_session

ORG, APPS, ROLLOUTS = kit.ORG, kit.APPS, kit.ROLLOUTS


@pytest.fixture
async def desk(client: AsyncClient, admin: str, tmp_path: Path) -> AsyncIterator[AsyncClient]:
    async with kit.fleet(client, tmp_path / "plugins") as signed_in:
        yield signed_in


async def _made(desk: AsyncClient, *slugs: str) -> dict[str, dict[str, Any]]:
    """Customers on 1.0.0, then the organisation takes 1.1.0."""
    answers = {slug: await kit.make(desk, slug) for slug in slugs}
    await kit.upgrade(desk)
    return answers


async def _edit(desk: AsyncClient, project: str, name: str) -> str:
    """A person of the project changes one of its workflows."""
    from tranibor_api.db.models import WorkflowDef
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        source = (
            await session.execute(
                select(WorkflowDef.yaml).where(
                    WorkflowDef.project_id == project,
                    WorkflowDef.name == name,
                    WorkflowDef.is_active.is_(True),
                )
            )
        ).scalar_one()
    document = yaml.safe_load(source)
    first = next(iter(document["states"]))
    document["states"][first]["display"] = "Ours now"
    edited = yaml.safe_dump(document, sort_keys=False)
    saved = await desk.put(f"/api/v1/projects/{project}/workflows/{name}", json={"yaml": edited})
    assert saved.status_code == 200, saved.text
    return edited


async def _instructions(project: str) -> str:
    """What a run of the project loads as `drafter`."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agents import resolve_agent

    async with session_scope(orgs="*") as session:
        found = await session.get(Project, project)
        assert found is not None
        return (await resolve_agent(session, found.org_id, project, "drafter")).spec.instructions


async def _audited(action: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(AuditLog).where(AuditLog.action == action))
        return [{"target": r.target_id, **(r.payload or {})} for r in rows.scalars()]


# ───────────────────────────── one customer ─────────────────────────────


async def test_one_customer_moves_without_the_feature_and_several_do_not(desk: AsyncClient) -> None:
    await _made(desk, "acme", "baker")

    several = await kit.ask(desk)
    assert several.status_code == 409, several.text
    assert several.json()["code"] == "edition_feature" and several.json()["feature"] == "app_fleet"
    assert "one by one" in several.json()["detail"]
    assert (await desk.get(ROLLOUTS)).json()["items"] == []
    dry = await kit.start(desk, dry_run=True)
    assert dry["counts"]["planned"] == 2 and dry["id"] is None

    for version in ("1.1.0", "1.0.0"):
        one = await kit.start(desk, version, installations=["acme"])
        assert one["status"] == "planned" and await kit.drive(one["id"]) == "done"
        assert (await kit.held("acme"))["version"] == version
    assert (await kit.held("baker"))["version"] == "1.0.0"


async def test_a_customer_moves_whole_or_not_at_all(
    desk: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services.apps import rollouts

    made = await _made(desk, "acme")
    before = await kit.held("acme")
    # The organisation has 1.1.0: until the customer moves, its pins keep it on the earlier agent.
    project = made["acme"]["project"]["id"]
    assert (await _instructions(project)).endswith("Draft it.")

    async def fails(*_: Any, **__: Any) -> None:
        raise RuntimeError("after the workflows")

    with monkeypatch.context() as broken:
        broken.setattr(rollouts, "_move_pins", fails)
        rollout = await kit.start(desk, installations=["acme"])
        assert await kit.drive(rollout["id"]) == "done"
    step = kit.steps(await kit.read(desk, rollout["id"]))["acme"]
    assert (step["status"], step["code"]) == ("failed", "error")
    assert await kit.held("acme") == before

    again = await kit.start(desk, installations=["acme"])
    assert await kit.drive(again["id"]) == "done"
    after = await kit.held("acme")
    assert after["version"] == "1.1.0" and after["digest"] != before["digest"]
    assert "t-answer" in after["workflows"]["request"]
    assert after["workflows"]["quote"] == before["workflows"]["quote"]
    assert after["settings"] == {**before["settings"], "sign_off": "Regards"}
    assert after["pins"] != before["pins"] and after["installation_pins"] != before["installation_pins"]
    assert (await _instructions(project)).endswith("Draft it, briefly.")
    moved = kit.steps(await kit.read(desk, again["id"]))["acme"]
    assert moved["status"] == "done" and "app 1.0.0 → 1.1.0" in moved["changes"]
    assert [line["status"] for line in await _audited("app.rollout.customer")] == ["failed", "done"]
    # A move that is asked again does nothing.
    from tranibor_api.services import app_fleet

    assert await app_fleet.next_wave("northwind", again["id"]) == {"status": "done", "steps": []}


async def test_an_edited_workflow_is_never_overwritten(desk: AsyncClient) -> None:
    made = await _made(desk, "acme")
    edited = await _edit(desk, made["acme"]["project"]["id"], "request")
    before = await kit.held("acme")

    dry = kit.steps(await kit.start(desk, dry_run=True))["acme"]
    assert (dry["status"], dry["code"], dry["blocked_by"]) == ("failed", "workflow_edited", ["request"])
    rollout = await kit.start(desk)
    assert await kit.drive(rollout["id"]) == "done"
    step = kit.steps(await kit.read(desk, rollout["id"]))["acme"]
    assert (step["status"], step["code"], step["blocked_by"]) == ("failed", "workflow_edited", ["request"])
    assert await kit.held("acme") == before and before["workflows"]["request"] == edited


async def test_what_the_platform_changes_is_not_an_edit(desk: AsyncClient) -> None:
    await _made(desk, "acme")
    changed = await desk.patch(
        f"{APPS}/acme", json={"time_zone": "Asia/Tokyo", "customer": "Acme again", "reference": "R-9"}
    )
    assert changed.status_code == 200, changed.text

    dry = kit.steps(await kit.start(desk, dry_run=True))["acme"]
    assert (dry["status"], dry["blocked_by"]) == ("planned", [])
    rollout = await kit.start(desk)
    assert await kit.drive(rollout["id"]) == "done"
    assert kit.steps(await kit.read(desk, rollout["id"]))["acme"]["status"] == "done"


async def test_back_to_the_earlier_version(desk: AsyncClient) -> None:
    await _made(desk, "acme")
    before = await kit.held("acme")
    there = await kit.start(desk)
    assert await kit.drive(there["id"]) == "done"
    back = await kit.start(desk, "1.0.0")
    assert await kit.drive(back["id"]) == "done"
    assert await kit.held("acme") == before


async def test_a_dry_run_writes_nothing(desk: AsyncClient) -> None:
    await _made(desk, "acme", "baker")
    before = [await kit.held("acme"), await kit.held("baker")]

    dry = await kit.start(desk, dry_run=True)

    assert dry["dry_run"] is True and dry["status"] == "planned" and dry["started_at"] is None
    assert "app 1.0.0 → 1.1.0" in kit.steps(dry)["acme"]["changes"]
    assert [await kit.held("acme"), await kit.held("baker")] == before
    assert (await desk.get(ROLLOUTS)).json()["items"] == []
    assert await _audited("app.rollout.start") == []


async def test_a_setting_the_new_version_needs_or_refuses(desk: AsyncClient, tmp_path: Path) -> None:
    def needs(app: dict[str, Any]) -> None:
        app["settings"]["properties"]["shop"] = {"type": "string"}
        app["settings"]["required"].append("shop")

    def refuses(app: dict[str, Any]) -> None:
        app["settings"]["properties"]["trade_name"]["maxLength"] = 3

    kit.plugin(tmp_path / "plugins", "1.2.0", refuses)
    kit.plugin(tmp_path / "plugins", "1.3.0", needs)
    await kit.make(desk, "acme")
    before = await kit.held("acme")

    await kit.upgrade(desk, "1.2.0")
    refused = await kit.start(desk, "1.2.0")
    assert await kit.drive(refused["id"]) == "done"
    step = kit.steps(await kit.read(desk, refused["id"]))["acme"]
    assert (step["status"], step["code"]) == ("failed", "setting_invalid"), step
    assert await kit.held("acme") == before

    await kit.upgrade(desk, "1.3.0")
    short = await kit.start(desk, "1.3.0")
    assert await kit.drive(short["id"]) == "done"
    step = kit.steps(await kit.read(desk, short["id"]))["acme"]
    assert step["status"] == "done", step
    assert any("shop" in str(m) for m in step["missing"]), step["missing"]
    assert (await desk.get(f"{APPS}/acme")).json()["status"] == "incomplete"


async def test_a_customer_the_administrator_has_no_role_on_is_updated_too(desk: AsyncClient) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    made = await _made(desk, "acme")
    project = made["acme"]["project"]["id"]
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User.id).where(User.email == kit.ADMIN))).scalar_one()
        await session.execute(
            delete(Membership).where(Membership.user_id == user, Membership.project_id == project)
        )
    assert (await desk.get(f"/api/v1/projects/{project}/workflows")).status_code in {403, 404}

    dry = await kit.start(desk, dry_run=True)
    assert dry["counts"]["planned"] == 1
    rollout = await kit.start(desk)
    assert await kit.drive(rollout["id"]) == "done"
    assert (await kit.held("acme"))["version"] == "1.1.0"


async def test_an_empty_list_of_customers_moves_nobody(desk: AsyncClient) -> None:
    await _made(desk, "acme")

    for dry_run in (True, False):
        nobody = await kit.ask(desk, installations=[], dry_run=dry_run)
        assert nobody.status_code == 422, nobody.text
    assert (await kit.held("acme"))["version"] == "1.0.0"


async def test_only_the_organisations_administrator_moves_customers(desk: AsyncClient) -> None:
    await _made(desk, "acme")
    rollout = await kit.start(desk, installations=["acme"])
    customer = await _customer("acme")
    _, value = await a_session(await a_person("owner@acme.example", customer), customer)
    one = f"{ROLLOUTS}/{rollout['id']}"

    async def all_four(**more: Any) -> list[int]:
        return [
            (await desk.get(ROLLOUTS, **more)).status_code,
            (await desk.get(one, **more)).status_code,
            (await desk.post(ROLLOUTS, json={"app": kit.APP, "version": "1.1.0"}, **more)).status_code,
            (await desk.post(f"{one}/control", json={"action": "stop"}, **more)).status_code,
        ]

    await add_member(desk, "builder@northwind.dev", "viewer")
    await as_user(desk, "builder@northwind.dev")
    assert await all_four() == [403] * 4
    desk.cookies.clear()
    held = {"Authorization": f"Bearer cha_{value}"}
    assert await all_four(headers=held) == [403] * 4
    assert (await desk.get(ROLLOUTS, headers=held)).json()["code"] == "app_session"


async def _customer(slug: str) -> Customer:
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(AppInstallation).where(AppInstallation.slug == slug))
        ).scalar_one()
        return Customer(row.org_id, row.project_id, row.id, slug)


# ───────────────────────────── a pass ─────────────────────────────


async def test_the_pass_waits_after_the_first_ones(desk: AsyncClient) -> None:
    from tranibor_api.services import app_fleet

    kit.declare_fleet()
    await _made(desk, *(f"shop-{n}" for n in range(8)))
    rollout = await kit.start(desk, first=["shop-5", "shop-2"])
    assert [s["installation"] for s in rollout["steps"][:2]] == ["shop-5", "shop-2"]

    assert await kit.drive(rollout["id"]) == "waiting"
    now = await kit.read(desk, rollout["id"])
    assert now["counts"]["done"] == 2 and now["counts"]["planned"] == 6
    busy = await kit.ask(desk, "1.0.0")
    assert busy.status_code == 409 and busy.json()["code"] == "rollout_running", busy.text

    assert (await kit.control(desk, rollout["id"], "continue")).status_code == 202
    wave = await app_fleet.next_wave("northwind", rollout["id"])
    assert wave["status"] == "running" and len(wave["steps"]) == 5
    assert await kit.drive(rollout["id"]) == "done"
    assert (await kit.read(desk, rollout["id"]))["counts"]["done"] == 8
    again = await kit.control(desk, rollout["id"], "continue")
    assert again.status_code == 409 and again.json()["code"] == "rollout_not_waiting"


async def test_without_names_the_three_with_least_open_work_go_first(desk: AsyncClient) -> None:
    kit.declare_fleet()
    made = await _made(desk, "a-busy", "b", "c", "d")
    ticket = await desk.post(
        f"/api/v1/projects/{made['a-busy']['project']['id']}/work-items",
        json={"title": "A call", "workflow": "request", "fields": {"number": "1"}},
    )
    assert ticket.status_code == 201, ticket.text

    rollout = await kit.start(desk)
    assert [s["installation"] for s in rollout["steps"]] == ["b", "c", "d", "a-busy"]
    assert await kit.drive(rollout["id"]) == "waiting"
    assert kit.steps(await kit.read(desk, rollout["id"]))["a-busy"]["status"] == "planned"


async def test_too_many_failures_stop_it(desk: AsyncClient) -> None:
    kit.declare_fleet()
    slugs = [f"shop-{n}" for n in range(8)]
    made = await _made(desk, *slugs)
    for slug in ("shop-0", "shop-1"):
        await _edit(desk, made[slug]["project"]["id"], "request")

    rollout = await kit.start(desk, first=["shop-0", "shop-1"])
    assert await kit.drive(rollout["id"]) == "stopped"

    now = await kit.read(desk, rollout["id"])
    assert now["counts"] == {**now["counts"], "failed": 2, "skipped": 6, "done": 0}
    assert (await kit.held("shop-7"))["version"] == "1.0.0"


async def test_stop_ends_after_the_current_ones(desk: AsyncClient) -> None:
    from tranibor_api.services import app_fleet

    kit.declare_fleet()
    await _made(desk, "a", "b", "c", "d")
    rollout = await kit.start(desk)
    wave = await app_fleet.next_wave("northwind", rollout["id"])
    assert await app_fleet.move_customer("northwind", rollout["id"], wave["steps"][0]) == "done"

    stopped = await kit.control(desk, rollout["id"], "stop")
    assert stopped.status_code == 202 and stopped.json()["status"] == "stopped", stopped.text
    for step in wave["steps"]:  # the wave the workflow held: what is not begun is not moved
        await app_fleet.move_customer("northwind", rollout["id"], step)

    now = await kit.read(desk, rollout["id"])
    assert (now["counts"]["done"], now["counts"]["skipped"]) == (1, 3), now["counts"]
    assert (await kit.held("b"))["version"] == "1.0.0"
    over = await kit.control(desk, rollout["id"], "stop")
    assert over.status_code == 409 and over.json()["code"] == "rollout_over"


async def test_a_pass_ends_when_the_feature_goes(desk: AsyncClient) -> None:
    from tranibor_api import edition

    kit.declare_fleet()
    await _made(desk, "a", "b", "c", "d")
    rollout = await kit.start(desk, first=["a"])
    assert await kit.drive(rollout["id"]) == "waiting"

    edition.reset()
    refused = await kit.control(desk, rollout["id"], "continue")
    assert refused.status_code == 409 and refused.json()["code"] == "edition_feature", refused.text
    assert await kit.drive(rollout["id"]) == "stopped"
    assert (await kit.held("b"))["version"] == "1.0.0"


async def test_a_wave_chosen_before_the_feature_went_begins_nobody(desk: AsyncClient) -> None:
    from tranibor_api import edition
    from tranibor_api.services import app_fleet

    kit.declare_fleet()
    await _made(desk, "a", "b")
    rollout = await kit.start(desk)
    wave = await app_fleet.next_wave("northwind", rollout["id"])

    edition.reset()
    for step in wave["steps"]:
        assert await app_fleet.move_customer("northwind", rollout["id"], step) == "planned"

    assert (await kit.held("a"))["version"] == "1.0.0"
    assert await kit.drive(rollout["id"]) == "stopped"


async def test_a_customer_installed_during_a_pass_is_on_the_target(desk: AsyncClient) -> None:
    kit.declare_fleet()
    await kit.make(desk, "a")
    await kit.make(desk, "b")
    await kit.upgrade(desk)
    rollout = await kit.start(desk, "1.1.0", first=["a"])
    assert await kit.drive(rollout["id"]) == "waiting"

    await kit.make(desk, "late")

    late, moved = await kit.held("late"), await kit.held("a")
    assert (late["version"], late["digest"], late["pins"]) == ("1.1.0", moved["digest"], moved["pins"])


async def test_a_customer_installed_during_a_pass_back_is_on_the_earlier_one(desk: AsyncClient) -> None:
    kit.declare_fleet()
    await kit.make(desk, "a")
    await kit.make(desk, "b")
    before = await kit.held("a")
    await kit.upgrade(desk)
    there = await kit.start(desk, first=["a"])
    assert await kit.drive(there["id"]) == "waiting"
    assert (await kit.control(desk, there["id"], "continue")).status_code == 202
    assert await kit.drive(there["id"]) == "done"
    back = await kit.start(desk, "1.0.0", first=["a"])
    assert await kit.drive(back["id"]) == "waiting"

    await kit.make(desk, "late")

    late = await kit.held("late")
    assert (late["version"], late["digest"], late["pins"]) == ("1.0.0", before["digest"], before["pins"])
    assert late["workflows"] == before["workflows"]


async def test_twenty_customers_move_and_move_back_and_the_edited_one_stays(desk: AsyncClient) -> None:
    kit.declare_fleet()
    slugs = [f"shop-{n:02}" for n in range(20)]
    made = await _made(desk, *slugs)
    await _edit(desk, made["shop-07"]["project"]["id"], "request")
    before = {slug: await kit.held(slug) for slug in slugs}

    for version in ("1.1.0", "1.0.0"):
        rollout = await kit.start(desk, version)
        assert await kit.drive(rollout["id"]) == "waiting"
        assert (await kit.control(desk, rollout["id"], "continue")).status_code == 202
        assert await kit.drive(rollout["id"]) == "done"
        now = await kit.read(desk, rollout["id"])
        if version == "1.1.0":
            assert (now["counts"]["done"], now["counts"]["failed"]) == (19, 1), now["counts"]
            assert kit.steps(now)["shop-07"]["code"] == "workflow_edited"
        else:
            assert (now["counts"]["done"], now["counts"]["failed"]) == (19, 0), now["counts"]
    assert {slug: await kit.held(slug) for slug in slugs} == before


async def test_the_list_and_the_stream_tell_of_it(desk: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import json

    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.activity import ActivityFilters, ActivityReader, activity_messages
    from tranibor_api.services.apps import rollouts

    await _made(desk, "acme")
    # What is handed to `broadcast`: the bus on SQLite, `pg_notify` and the relay on PostgreSQL.
    events: list[Any] = []
    broadcast = rollouts.broadcast

    async def heard(session: Any, event: Any) -> None:
        events.append(event)
        await broadcast(session, event)

    monkeypatch.setattr(rollouts, "broadcast", heard)
    rollout = await kit.start(desk)
    await kit.drive(rollout["id"])
    listed = (await desk.get(ROLLOUTS)).json()
    assert [(r["id"], r["status"]) for r in listed["items"]] == [(rollout["id"], "done")]
    assert listed["items"][0]["steps"][0]["installation"] == "acme"

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()

    async def read_as(role: str, of: str) -> list[dict[str, str]]:
        principal = Principal(user_id="u", email="someone@northwind.dev", org_roles={"northwind": role})
        reader = ActivityReader(principal, of, "northwind", ActivityFilters())
        queue: asyncio.Queue[Any] = asyncio.Queue()
        for event in events:
            queue.put_nowait(event)
        said: list[dict[str, str]] = []
        stream = activity_messages(reader, queue, lambda: session_scope("northwind"))
        try:
            while True:
                said.append(await asyncio.wait_for(anext(stream), 0.3))
        except TimeoutError:
            return said

    said = await read_as("org_admin", org_id)
    assert {m["event"] for m in said} == {"tranibor.app.rollout_updated"}
    assert json.loads(said[-1]["data"]) == {"rollout_id": rollout["id"], "status": "done"}
    assert await read_as("developer", org_id) == []
    assert await read_as("org_admin", "another-organisation") == []
