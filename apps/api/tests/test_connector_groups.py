# SPDX-License-Identifier: Apache-2.0
"""A connector is managed and used by the groups the organisation names (ADR 0279).

Found with `dns-ovh`: only an organisation administrator could configure a connector, and nobody could say
that one connector's tools are for the infrastructure team alone. Each test names the link it holds and fails
without it:

- the manager groups: a member of one configures THAT connector (settings, secrets, description, discovery)
  and nothing that decides who reaches it (availability, the two group lists, the egress it opens, deleting
  it, its operations' policies); a person in none of them is refused;
- the lists: a slug, audited as `org.connector.groups`;
- the user groups: the broker offers a restricted connector's tools to a run acting for a member only, through
  a named connector and a profile entry alike, and to a run with nobody behind it not at all; an empty list
  is everyone, as before.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import base64
import os
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.broker_profile import PROFILE, _install_notes, _instance, notes_installed, server  # noqa: F401
from .kits.human_actor import _member, _session

ORG = "/api/v1/orgs/northwind"
CONNECTORS = f"{ORG}/connectors"
GROUPS = f"{ORG}/groups"
SLUG = "infrastructure-admins"
INSIDE, OUTSIDE = "hany@northwind.dev", "dev@northwind.dev"


@pytest.fixture(autouse=True)
def sealed_key(monkeypatch: pytest.MonkeyPatch) -> str:
    from tranibor_core.redaction import forget_secrets

    key = base64.b64encode(os.urandom(32)).decode()
    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", f"k1:{key}")
    forget_secrets()
    return key


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    tools = [
        {"name": "lookup", "description": "read", "annotations": {"readOnlyHint": True},
         "inputSchema": {"type": "object"}},
    ]  # fmt: skip
    fake = FakeMcpServer(tools=tools, token="vendor-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", fake)
    monkeypatch.setenv("CONNECTOR_GROUPS_TEST", "vendor-key")
    yield fake


async def _declare(client: AsyncClient, name: str = "vendor", *, sealed: bool = True) -> None:
    """An MCP connector; its key typed in the console (sealed), or read from the deployment (`env:`)."""
    key: dict[str, Any] = (
        {"secret_values": {"token": "vendor-key"}}
        if sealed
        else {"secret_refs": {"token": "env:CONNECTOR_GROUPS_TEST"}}
    )
    body = {"name": name, "type": "mcp", "config": {"url": "https://vendor.test/mcp"}, **key}
    assert (await client.post(CONNECTORS, json=body)).status_code == 201


async def _group_with(client: AsyncClient, *emails: str) -> None:
    created = await client.post(GROUPS, json={"slug": SLUG, "name": "Infrastructure admins"})
    assert created.status_code == 201, created.text
    for email in emails:
        added = await client.post(f"{GROUPS}/{SLUG}/members", json={"email": email})
        assert added.status_code == 201, added.text


async def _people(client: AsyncClient, app: Any) -> tuple[AsyncClient, AsyncClient]:
    """Two organisation members who are not administrators: the first is in the group, the second is not."""
    await _member(client, INSIDE, "contributor", [])
    await _member(client, OUTSIDE, "contributor", [])
    await _group_with(client, INSIDE)
    return await _session(app, INSIDE), await _session(app, OUTSIDE)


async def _audited(action: str) -> list[dict[str, Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars().all()
        return [dict(row.payload or {}) for row in rows]


async def _name(client: AsyncClient, groups: dict[str, Any]) -> None:
    named = await client.patch(f"{CONNECTORS}/vendor", json=groups)
    assert named.status_code == 200, named.text


# ───────────────────────────── who configures ─────────────────────────────


async def test_a_member_of_a_manager_group_configures_that_connector_and_types_its_secrets(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    await _declare(client)
    manager, _ = await _people(client, app)
    try:
        await _name(client, {"manager_groups": [SLUG]})
        described = await manager.patch(f"{CONNECTORS}/vendor", json={"description": "Hany's words"})
        assert described.status_code == 200, described.text
        assert described.json()["description"] == "Hany's words"
        config = await manager.patch(
            f"{CONNECTORS}/vendor", json={"config": {"url": "https://vendor.test/mcp"}}
        )
        assert config.status_code == 200, config.text
        discovered = await manager.post(f"{CONNECTORS}/vendor/discover")
        assert discovered.status_code == 200, discovered.text
        assert (await manager.get(f"{CONNECTORS}/vendor")).json()["manager_groups"] == [SLUG]
    finally:
        await manager.aclose()


async def test_a_manager_does_not_move_a_key_the_deployment_holds(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    """The `env:` reference stays the platform administrator's: ADR 0279 widens who configures, not what."""
    await _declare(client, sealed=False)
    manager, _ = await _people(client, app)
    try:
        await _name(client, {"manager_groups": [SLUG]})
        config = await manager.patch(
            f"{CONNECTORS}/vendor", json={"config": {"url": "https://vendor.test/mcp"}}
        )
        assert config.status_code == 422 and "deployment holds" in config.text, config.text
    finally:
        await manager.aclose()


async def test_a_manager_sets_a_secret_the_connector_declares_and_clears_it(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    await _declare(client)
    manager, _ = await _people(client, app)
    try:
        await _name(client, {"manager_groups": [SLUG]})
        typed = await manager.put(f"{CONNECTORS}/vendor/secrets/token", json={"value": "vendor-key"})
        assert typed.status_code == 200, typed.text
        assert any(s["field"] == "token" for s in typed.json()["secrets"]), typed.json()
        cleared = await manager.delete(f"{CONNECTORS}/vendor/secrets/token")
        assert cleared.status_code == 200, cleared.text
    finally:
        await manager.aclose()


async def test_a_manager_decides_nothing_about_who_reaches_the_connector(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    await _declare(client)
    assert (await client.post(f"{CONNECTORS}/vendor/discover")).status_code == 200
    manager, _ = await _people(client, app)
    try:
        await _name(client, {"manager_groups": [SLUG]})
        refused = [
            await manager.patch(f"{CONNECTORS}/vendor", json={"availability": "selected_projects"}),
            await manager.patch(f"{CONNECTORS}/vendor", json={"manager_groups": []}),
            await manager.patch(f"{CONNECTORS}/vendor", json={"user_groups": [SLUG]}),
            await manager.patch(f"{CONNECTORS}/vendor", json={"allow_egress": True}),
            await manager.delete(f"{CONNECTORS}/vendor"),
            await manager.patch(f"{CONNECTORS}/vendor/operations/lookup", json={"policy": "allowed"}),
        ]
        assert [r.status_code for r in refused] == [403] * 6, [r.text for r in refused]
        after = (await client.get(f"{CONNECTORS}/vendor")).json()
        assert after["availability"] == "all_projects"
        assert after["manager_groups"] == [SLUG] and after["user_groups"] == []
    finally:
        await manager.aclose()


async def test_someone_in_none_of_the_manager_groups_configures_nothing(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    await _declare(client)
    _, outsider = await _people(client, app)
    try:
        for groups in ({}, {"manager_groups": [SLUG]}):
            if groups:
                await _name(client, groups)
            refused = [
                await outsider.patch(f"{CONNECTORS}/vendor", json={"description": "mine"}),
                await outsider.put(f"{CONNECTORS}/vendor/secrets/token", json={"value": "x"}),
                await outsider.delete(f"{CONNECTORS}/vendor/secrets/token"),
                await outsider.post(f"{CONNECTORS}/vendor/discover"),
            ]
            assert [r.status_code for r in refused] == [403] * 4, [r.text for r in refused]
    finally:
        await outsider.aclose()


async def test_the_administrator_still_configures_a_connector_that_names_manager_groups(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    await _group_with(client)
    await _name(client, {"manager_groups": [SLUG]})
    again = await client.patch(f"{CONNECTORS}/vendor", json={"description": "the administrator's"})
    assert again.status_code == 200 and again.json()["description"] == "the administrator's"


# ───────────────────────────── the lists ─────────────────────────────


async def test_the_lists_are_a_slug_each_once_and_audited(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    for bad in ("Not A Slug", "x", "a_b"):
        refused = await client.patch(f"{CONNECTORS}/vendor", json={"user_groups": [bad]})
        assert refused.status_code == 422, (bad, refused.text)
        assert (await client.patch(f"{CONNECTORS}/vendor", json={"manager_groups": [bad]})).status_code == 422
    done = await client.patch(
        f"{CONNECTORS}/vendor", json={"manager_groups": [SLUG, SLUG], "user_groups": [SLUG, "billing"]}
    )
    assert done.status_code == 200, done.text
    assert done.json()["manager_groups"] == [SLUG] and done.json()["user_groups"] == [SLUG, "billing"]

    # saying the same thing again records nothing; changing one list does
    assert (
        await client.patch(f"{CONNECTORS}/vendor", json={"user_groups": [SLUG, "billing"]})
    ).status_code == 200
    assert (await client.patch(f"{CONNECTORS}/vendor", json={"user_groups": []})).status_code == 200
    audited = await _audited("org.connector.groups")
    assert [(p["manager_groups"], p["user_groups"]) for p in audited] == [
        ([SLUG], [SLUG, "billing"]),
        ([SLUG], []),
    ]
    assert audited[0]["previous"] == {"manager_groups": [], "user_groups": []}
    assert audited[0]["name"] == "vendor"


# ───────────────────────────── who uses ─────────────────────────────


async def _run_for(
    client: AsyncClient, project: dict[str, Any], email: str | None, *, profile: bool = False
) -> Any:
    """A run of an agent that selects `vendor`, whose work item the person `email` initiated (or nobody)."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    entry = {"profile": PROFILE, "tools": ["*"]} if profile else {"connector": "vendor", "tools": ["*"]}
    slug = "caller-profile" if profile else "caller"
    created = await client.post(
        f"{ORG}/agents", json={"slug": slug, "display_name": slug, "spec": {"mcp_servers": [entry]}}
    )
    assert created.status_code in {201, 409}, created.text
    who = (email or "nobody").split("@")[0]
    async with session_scope() as session:
        item = WorkItem(
            project_id=project["id"],
            tracker_key=f"northwind/x#{slug}-{who}",
            title="T",
            state="ready",
            initiated_by=f"person:{email}" if email else None,
        )
        session.add(item)
        await session.flush()
        run = Run(
            id=f"run-groups-{slug}-{who}",
            work_item_id=item.id,
            project_id=project["id"],
            stage_role="plan",
            transition_id="t-plan",
            status="running",
            agent_slug=slug,
            agent_version=1,
        )
        session.add(run)
        await session.flush()
        return run.id


async def _reached(run_id: str, project: dict[str, Any]) -> set[str]:
    from tranibor_api.db.models import Project, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import broker_tools

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        row = await session.get(Project, project["id"])
        assert run is not None and row is not None
        return set(await broker_tools(session, run, row))


async def _opened_vendor(client: AsyncClient) -> None:
    await _declare(client)
    assert (await client.post(f"{CONNECTORS}/vendor/discover")).status_code == 200
    opened = await client.patch(f"{CONNECTORS}/vendor/operations/lookup", json={"policy": "allowed"})
    assert opened.status_code == 200, opened.text


async def test_a_restricted_connectors_tools_reach_a_run_acting_for_a_member_only(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    await _opened_vendor(client)
    inside, outside = await _people(client, app)
    await inside.aclose()
    await outside.aclose()
    for_member = await _run_for(client, project, INSIDE)
    for_outsider = await _run_for(client, project, OUTSIDE)
    for_nobody = await _run_for(client, project, None)
    everyone = {"vendor__lookup"}
    assert [await _reached(r, project) for r in (for_member, for_outsider, for_nobody)] == [everyone] * 3, (
        "an empty list is everyone, as before: even a run with nobody behind it"
    )

    await _name(client, {"user_groups": [SLUG]})
    assert await _reached(for_member, project) == everyone
    assert await _reached(for_outsider, project) == set(), "a person outside the groups"
    assert await _reached(for_nobody, project) == set(), "nobody behind the run: it fails closed"

    await _name(client, {"user_groups": []})
    assert await _reached(for_outsider, project) == everyone, "the list emptied: everyone again"


async def test_a_deleted_group_closes_the_connector_rather_than_opening_it(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    await _opened_vendor(client)
    inside, outside = await _people(client, app)
    await inside.aclose()
    await outside.aclose()
    await _name(client, {"user_groups": [SLUG]})
    for_member = await _run_for(client, project, INSIDE)
    assert await _reached(for_member, project) == {"vendor__lookup"}
    assert (await client.delete(f"{GROUPS}/{SLUG}")).status_code == 204
    assert await _reached(for_member, project) == set()


async def test_a_profile_entry_reaches_a_restricted_instance_for_a_member_only(
    client: AsyncClient, project: dict[str, Any], app: Any, notes_installed: None, server: Any
) -> None:
    await _install_notes(client)
    await _instance(client, "vendor")
    inside, outside = await _people(client, app)
    await inside.aclose()
    await outside.aclose()
    for_member = await _run_for(client, project, INSIDE, profile=True)
    for_outsider = await _run_for(client, project, OUTSIDE, profile=True)
    assert "vendor__get_provider" in await _reached(for_member, project)
    assert "vendor__get_provider" in await _reached(for_outsider, project), "no list: everyone"

    await _name(client, {"user_groups": [SLUG]})
    assert "vendor__get_provider" in await _reached(for_member, project)
    assert await _reached(for_outsider, project) == set()

    # the run page's journal tells the profile as unbound to the person outside the groups only
    from tranibor_api.db.models import Project, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import ProfileEntry, ProfileReport, profiles_of_run

    for run_id, unbound in ((for_member, False), (for_outsider, True)):
        async with session_scope() as session:
            row = await session.get(Project, project["id"])
            assert row is not None and await session.get(Run, run_id) is not None
            note = ProfileReport()
            await profiles_of_run(session, run_id, row, [ProfileEntry(PROFILE, ("*",))], note)
        assert (PROFILE in note.unbound) is unbound, (run_id, note.unbound)
