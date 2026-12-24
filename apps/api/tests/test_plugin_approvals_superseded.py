# SPDX-License-Identifier: Apache-2.0
"""A plugin request waiting for a second administrator is superseded once it no longer moves anything, and
the deployment that turned the second approval off lets the requester approve their own (ADR 0322).

Seen in production on 2026-12-22: `boondmanager` 0.9.0 was installed, and the console still offered to
approve its install at 0.3.1 and its upgrade to 0.7.1, refusing both to the one who had asked although the
deployment had turned the second approval off."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from tranibor_api.config import Settings, get_settings

from .agent_scopes_kit import add_member, as_user
from .test_plugin_installer import INSTALL, ORG, _version

ADMIN = "admin@northwind.dev"
SECOND = "second-admin@northwind.dev"


@pytest.fixture
def versions(tmp_path: Path) -> Iterator[Path]:
    """`hello` 1.0.0, 1.1.0 and 1.2.0, each bringing its server: each waits for a second administrator."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        _version(root, version)
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


@pytest.fixture
def switch(app: Any) -> Iterator[Any]:
    def set_to(value: bool) -> None:
        app.dependency_overrides[get_settings] = lambda: Settings(plugin_second_approval=value)

    yield set_to
    app.dependency_overrides.pop(get_settings, None)


async def _pending(client: AsyncClient) -> list[tuple[str, str]]:
    items = (await client.get(f"{ORG}/plugin-approvals")).json()["items"]
    return [(i["action"], i["version"]) for i in items if i["status"] == "pending"]


async def _statuses() -> dict[str, str]:
    from tranibor_api.db.models import OrgPluginApproval
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(OrgPluginApproval))).scalars()
        return {f"{r.action} {r.version}": r.status for r in rows}


async def _reopen_all() -> None:
    """A request recorded before requests were superseded on write: still `pending` in the table."""
    from tranibor_api.db.models import OrgPluginApproval
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        await session.execute(update(OrgPluginApproval).values(status="pending", decided_at=None))


async def _actions() -> list[tuple[str, dict[str, Any]]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog).order_by(AuditLog.id))).scalars()
        return [(r.action, dict(r.payload)) for r in rows if r.action.startswith("plugin.")]


async def test_a_later_upgrade_request_supersedes_the_one_waiting(
    client: AsyncClient, admin: str, versions: Path, switch: Any
) -> None:
    switch(False)
    assert (await client.post(f"{ORG}/plugins/install", json=INSTALL)).status_code == 201
    switch(True)
    for version in ("1.1.0", "1.2.0"):
        asked = await client.post(f"{ORG}/plugins/hello/upgrade", json={"version": version})
        assert asked.status_code == 202, asked.text
    # One gesture shown: the last.
    assert await _pending(client) == [("upgrade", "1.2.0")]
    assert (await _statuses())["upgrade 1.1.0"] == "superseded"
    superseded = dict(await _actions())["plugin.approval.superseded"]
    assert superseded["version"] == "1.1.0" and superseded["by"] == "1.2.0"


async def test_what_is_installed_supersedes_the_install_and_the_older_upgrades_waiting(
    client: AsyncClient, admin: str, versions: Path, switch: Any
) -> None:
    switch(True)
    asked_install = await client.post(f"{ORG}/plugins/install", json=INSTALL)
    assert asked_install.status_code == 202, asked_install.text
    # The deployment turns the second approval off; the plugin is installed then upgraded past the request.
    switch(False)
    assert (await client.post(f"{ORG}/plugins/install", json=INSTALL)).status_code == 201
    switch(True)
    asked_upgrade = await client.post(f"{ORG}/plugins/hello/upgrade", json={"version": "1.1.0"})
    assert asked_upgrade.status_code == 202, asked_upgrade.text
    switch(False)
    done = await client.post(f"{ORG}/plugins/hello/upgrade", json={"version": "1.2.0"})
    assert done.status_code == 200, done.text
    assert await _pending(client) == []
    assert await _statuses() == {"install 1.0.0": "superseded", "upgrade 1.1.0": "superseded"}

    # Requests recorded before this change stayed `pending`: the console does not show them, and approving
    # one installs nothing.
    await _reopen_all()
    assert await _pending(client) == []
    refused = await client.post(f"{ORG}/plugin-approvals/{asked_upgrade.json()['approval_id']}/approve")
    assert refused.status_code == 409, refused.text
    assert "superseded: 1.2.0 is installed" in refused.text
    listed = (await client.get(f"{ORG}/plugins")).json()["items"]
    assert [(p["name"], p["version"]) for p in listed] == [("hello", "1.2.0")]


async def test_second_approval_on_the_requester_still_cannot_approve(
    client: AsyncClient, admin: str, versions: Path, switch: Any
) -> None:
    switch(True)
    await add_member(client, SECOND, "org_admin")
    await as_user(client, ADMIN)
    asked = await client.post(f"{ORG}/plugins/install", json=INSTALL)
    assert (await client.get(f"{ORG}/plugin-approvals")).json()["approve_own"] is None
    refused = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert refused.status_code == 403, refused.text
    assert "a second administrator approves" in refused.text


async def test_second_approval_off_the_requester_approves_a_request_recorded_while_it_was_on(
    client: AsyncClient, admin: str, versions: Path, switch: Any
) -> None:
    switch(True)
    await add_member(client, SECOND, "org_admin")
    await as_user(client, ADMIN)
    asked = await client.post(f"{ORG}/plugins/install", json=INSTALL)
    assert asked.status_code == 202, asked.text
    switch(False)
    # The console words its note under the requester's own request from what the list says (ADR 0322).
    assert (await client.get(f"{ORG}/plugin-approvals")).json()["approve_own"] == "deployment"
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved" and approved.json()["decided_by"] == ADMIN
    approve = dict(await _actions())["plugin.approve"]
    assert approve["approval"] == "deployment" and "sole_admin" not in approve
    assert await _pending(client) == []


async def test_the_only_administrator_is_told_they_approve_their_own_request(
    client: AsyncClient, admin: str, versions: Path, switch: Any
) -> None:
    switch(True)
    await as_user(client, ADMIN)
    asked = await client.post(f"{ORG}/plugins/install", json=INSTALL)
    assert asked.status_code == 202, asked.text
    assert (await client.get(f"{ORG}/plugin-approvals")).json()["approve_own"] == "sole_admin"
