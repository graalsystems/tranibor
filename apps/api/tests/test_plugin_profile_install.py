# SPDX-License-Identifier: Apache-2.0
"""The installer re-checks a server against the profile it implements, as installed (ADR 0224 §2, S86-02).

`plugin validate` proved the server against the files it was given; the organisation holds one installed
version of the plugin that declares the profile, and that is what counts at install."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient

from .agent_scopes_kit import add_member, as_user

ORG = "/api/v1/orgs/northwind"
FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "profiles"
SECOND = "second-admin@northwind.dev"


def _edit(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def _copy(root: Path, name: str, version: str) -> Path:
    target = root / name / version
    shutil.copytree(FIXTURES / name, target)
    _edit(target / "plugin.yaml", lambda d: d["metadata"].update(version=version))
    return target


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    _copy(root, "notes", "1.0.0")
    _copy(root, "shelf", "1.0.0")
    # A shelf whose list_notes is a write: it breaks the profile on one rule.
    broken = _copy(root, "shelf", "1.1.0")
    _edit(
        broken / "servers" / "shelf.yaml",
        lambda d: next(op for op in d["operations"] if op["name"] == "list_notes").update(access="write"),
    )
    # A notes whose profile caps `limit` at 100: a server that serves 500 does not keep it.
    stricter = _copy(root, "notes", "1.1.0")
    _edit(
        stricter / "profiles" / "notes.yaml",
        lambda d: d["tools"][1]["input"]["properties"]["limit"].update(maximum=1000),
    )
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


async def _notes(client: AsyncClient, version: str) -> None:
    installed = await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "notes", "version": version}
    )
    assert installed.status_code == 201, installed.text  # a plugin without a server: one administrator


async def _ask_shelf(client: AsyncClient, version: str) -> Any:
    return await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "shelf", "version": version}
    )


async def _rows() -> int:
    from sqlalchemy import func, select
    from tranibor_api.db.models import OrgPlugin
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return int((await session.execute(select(func.count()).select_from(OrgPlugin))).scalar_one())


async def test_a_server_that_keeps_the_installed_profile_is_asked_for_approval(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    await _notes(client, "1.0.0")
    asked = await _ask_shelf(client, "1.0.0")
    assert asked.status_code == 202, asked.text  # it has a server: a second administrator approves
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text


async def test_a_server_that_breaks_a_rule_is_refused_and_nothing_is_written(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    await _notes(client, "1.0.0")
    before = await _rows()
    refused = await _ask_shelf(client, "1.1.0")
    assert refused.status_code == 422, refused.text
    assert "`list_notes` of `notes/notes@1` is a read of the profile, declared `write`" in refused.text
    assert await _rows() == before


async def test_the_check_is_against_the_installed_profile_not_the_files_it_was_validated_with(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    # `shelf` 1.0.0 conforms to notes 1.0.0 (the test above); the organisation has notes 1.1.0, whose profile
    # lets `limit` go to 1000, and a server that stops at 500 does not accept what that profile accepts.
    await _notes(client, "1.1.0")
    refused = await _ask_shelf(client, "1.0.0")
    assert refused.status_code == 422, refused.text
    assert "is 500 for the server but 1000 for the profile" in refused.text


async def test_a_plugin_that_requires_another_must_find_it_installed(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    refused = await _ask_shelf(client, "1.0.0")
    assert refused.status_code == 422, refused.text
    # S102-20: the refusal says it in a code, with what `with_required` would install
    assert refused.json()["code"] == "required_plugins_missing"
    assert "`shelf` requires `notes`, not installed" in refused.json()["detail"]


async def test_a_profile_plugin_outside_the_required_range_is_refused(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    # `shelf` requires `notes >=1.0.0`: a notes 0.9.0 declares profiles it was not written against.
    shutil.copytree(offline / "notes" / "1.0.0", offline / "notes" / "0.9.0")
    _edit(offline / "notes" / "0.9.0" / "plugin.yaml", lambda d: d["metadata"].update(version="0.9.0"))
    await _notes(client, "0.9.0")
    refused = await _ask_shelf(client, "1.0.0")
    assert refused.status_code == 422, refused.text
    assert "`notes` 0.9.0 is installed, outside the range `>=1.0.0`" in refused.text


async def _install_shelf(client: AsyncClient) -> None:
    asked = await _ask_shelf(client, "1.0.0")
    assert asked.status_code == 202, asked.text
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    await as_user(client, "admin@northwind.dev")


async def test_upgrading_the_profile_plugin_is_refused_when_an_installed_server_no_longer_keeps_it(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    # S86-02 checked at install only (#2269): `shelf` 1.0.0 keeps notes 1.0.0, but notes 1.1.0 raises the
    # `limit` maximum to 1000 and the installed server stops at 500. The upgrade names the server and why.
    await _notes(client, "1.0.0")
    await _install_shelf(client)
    refused = await client.post(f"{ORG}/plugins/notes/upgrade", json={"version": "1.1.0"})
    assert refused.status_code == 409, refused.text
    assert "server `shelf/shelf`" in refused.text
    assert "is 500 for the server but 1000 for the profile" in refused.text
    listed = (await client.get(f"{ORG}/plugins")).json()
    rows = listed if isinstance(listed, list) else listed["items"]
    assert [r["version"] for r in rows if r["name"] == "notes"] == ["1.0.0"]  # nothing moved


async def test_upgrading_the_profile_plugin_is_allowed_when_every_installed_server_still_keeps_it(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    _edit(
        offline / "notes" / "1.1.0" / "profiles" / "notes.yaml",
        lambda d: d["tools"][1]["input"]["properties"]["limit"].update(maximum=100),
    )
    await _notes(client, "1.0.0")
    await _install_shelf(client)
    done = await client.post(f"{ORG}/plugins/notes/upgrade", json={"version": "1.1.0"})
    assert done.status_code == 200, done.text


async def test_upgrading_a_profile_plugin_checks_only_its_own_profiles_of_a_server_that_implements_several(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    # A server implementing the profiles of two plugins (BoondManager: time-billing, hr-admin and crm):
    # upgrading one of them was refused because the other plugin is not one it requires (409, 2026-12-19).
    memos = offline / "memos" / "1.0.0"
    shutil.copytree(offline / "notes" / "1.0.0", memos)
    _edit(memos / "plugin.yaml", lambda d: d["metadata"].update(name="memos"))
    _edit(memos / "profiles" / "notes.yaml", lambda d: d.update(name="memos"))
    both = offline / "shelf" / "1.2.0"
    shutil.copytree(offline / "shelf" / "1.0.0", both)
    _edit(
        both / "plugin.yaml",
        lambda d: (
            d["metadata"].update(version="1.2.0"),
            d["requires"]["plugins"].append({"name": "memos", "version": ">=1.0.0"}),
        ),
    )
    _edit(both / "servers" / "shelf.yaml", lambda d: d["implements"].append("memos/memos@1"))
    _edit(
        offline / "notes" / "1.1.0" / "profiles" / "notes.yaml",
        lambda d: d["tools"][1]["input"]["properties"]["limit"].update(maximum=100),
    )
    await _notes(client, "1.0.0")
    installed = await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "memos", "version": "1.0.0"}
    )
    assert installed.status_code == 201, installed.text
    asked = await _ask_shelf(client, "1.2.0")
    assert asked.status_code == 202, asked.text
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    await as_user(client, "admin@northwind.dev")
    done = await client.post(f"{ORG}/plugins/notes/upgrade", json={"version": "1.1.0"})
    assert done.status_code == 200, done.text
