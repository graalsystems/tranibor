# SPDX-License-Identifier: Apache-2.0
"""A plugin's missing required plugins install in the same gesture (S102-20).

`shelf` brings a server and requires `notes`; `reader` brings none, and its later versions require `notes`,
`shelf`, or a `notes` no source offers. Without `with_required`, a gesture whose plugin requires a plugin the
organisation lacks is a 422 naming what would be installed; with it, the required plugins are installed
first, each through its own gate, and a required plugin that needs a second approval stops everything."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.config import Settings, get_settings
from tranibor_core.publishing import PUBLISHING

ORG = "/api/v1/orgs/northwind"
FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "profiles"
SHELF_IMAGE = PUBLISHING.image(
    "tranibor-agents/shelf-mcp@sha256:3f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0"
)


def _edit(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    import yaml

    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def _copy(
    root: Path, fixture: str, name: str, version: str, requires: list[dict[str, str]] | None = None
) -> None:
    target = root / name / version
    shutil.copytree(FIXTURES / fixture, target)

    def change(document: dict[str, Any]) -> None:
        document["metadata"].update(name=name, version=version)
        if requires is not None:
            document["requires"]["plugins"] = requires

    _edit(target / "plugin.yaml", change)


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    for version in ("1.0.0", "1.0.1", "2.0.0"):
        _copy(root, "notes", "notes", version)
    # `shelf` takes notes 1.x: 1.0.1 is the newest inside its range, 2.0.0 the newest of the source.
    _copy(root, "shelf", "shelf", "1.0.0", [{"name": "notes", "version": ">=1.0.0,<2"}])
    _copy(root, "notes", "reader", "1.0.0")
    _copy(root, "notes", "reader", "1.1.0", [{"name": "notes", "version": "^1.0"}])
    _copy(root, "notes", "reader", "1.2.0", [{"name": "shelf", "version": "^1.0"}])
    _copy(root, "notes", "reader", "1.3.0", [{"name": "notes", "version": ">=5.0.0"}])
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


@pytest.fixture
def second_approval(app: Any) -> Iterator[Callable[[bool], None]]:
    def set_to(value: bool) -> None:
        app.dependency_overrides[get_settings] = lambda: Settings(plugin_second_approval=value)

    yield set_to
    app.dependency_overrides.pop(get_settings, None)


async def _installed() -> dict[str, str]:
    from tranibor_api.db.models import OrgPlugin
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return {r.name: r.version for r in (await session.execute(select(OrgPlugin))).scalars()}


async def _actions() -> list[tuple[str, dict[str, Any]]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog).order_by(AuditLog.id))).scalars()
        return [(r.action, dict(r.payload)) for r in rows if r.action.startswith("plugin.")]


async def _install(client: AsyncClient, name: str, version: str, **more: Any) -> Any:
    return await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": name, "version": version, **more}
    )


async def _reader_at(client: AsyncClient, version: str, **more: Any) -> Any:
    installed = await _install(client, "reader", "1.0.0")
    assert installed.status_code == 201, installed.text
    return await client.post(f"{ORG}/plugins/reader/upgrade", json={"version": version, **more})


async def test_without_with_required_the_refusal_names_what_would_be_installed(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    refused = await _install(client, "shelf", "1.0.0")
    assert refused.status_code == 422, refused.text
    problem = refused.json()
    assert problem["code"] == "required_plugins_missing"
    # the newest version inside the range, not the newest of the source (2.0.0)
    assert problem["required_plugins"] == [
        {
            "name": "notes",
            "range": ">=1.0.0,<2",
            "version": "1.0.1",
            "required_by": "shelf",
            "needs_approval": False,
        }
    ]
    assert problem["errors"][0]["code"] == "required_plugins_missing"
    assert await _installed() == {}


async def test_a_range_the_source_does_not_offer_is_refused_with_its_own_code(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    refused = await _reader_at(client, "1.3.0", with_required=True)
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "required_plugin_unavailable"
    assert refused.json()["required_plugins"][0] == {
        "name": "notes", "range": ">=5.0.0", "version": None, "required_by": "reader", "needs_approval": False
    }  # fmt: skip
    assert await _installed() == {"reader": "1.0.0"}


async def test_with_required_installs_the_required_plugin_then_upgrades(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    refused = await _reader_at(client, "1.1.0")
    assert refused.status_code == 422 and refused.json()["code"] == "required_plugins_missing"
    upgraded = await client.post(
        f"{ORG}/plugins/reader/upgrade", json={"version": "1.1.0", "with_required": True}
    )
    assert upgraded.status_code == 200, upgraded.text
    assert upgraded.json()["plugin"]["version"] == "1.1.0"
    assert upgraded.json()["also_installed"] == [{"name": "notes", "version": "1.0.1"}]
    assert await _installed() == {"notes": "1.0.1", "reader": "1.1.0"}
    actions = [(a, p.get("version")) for a, p in await _actions()]
    assert actions.index(("plugin.install", "1.0.1")) < actions.index(("plugin.upgrade", "1.1.0"))


async def test_a_gated_plugin_waits_after_its_required_plugin_is_installed(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    pending = await _install(client, "shelf", "1.0.0", with_required=True)
    assert pending.status_code == 202, pending.text
    body = pending.json()
    assert body["also_installed"] == [{"name": "notes", "version": "1.0.1"}]
    assert await _installed() == {"notes": "1.0.1"}
    # The reason, structured beside the English sentence the CLI reads.
    assert body["reasons"] == [{"kind": "server", "name": "shelf", "detail": SHELF_IMAGE}]
    assert body["reason"] == f"it brings the server `shelf` ({SHELF_IMAGE})"

    # Replayed: nothing is installed twice, the same request answers.
    again = await _install(client, "shelf", "1.0.0", with_required=True)
    assert again.status_code == 202, again.text
    assert again.json()["approval_id"] == body["approval_id"]
    assert "also_installed" not in again.json()
    assert [a for a, p in await _actions() if a == "plugin.install"] == ["plugin.install"]

    # Read later, the request keeps its reasons.
    listed = (await client.get(f"{ORG}/plugin-approvals")).json()["items"]
    assert [r["reasons"] for r in listed] == [[{"kind": "server", "name": "shelf", "detail": SHELF_IMAGE}]]


async def test_a_required_plugin_that_needs_a_second_approval_stops_the_gesture(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    refused = await _reader_at(client, "1.2.0", with_required=True)
    assert refused.status_code == 422, refused.text
    problem = refused.json()
    assert problem["code"] == "required_plugin_needs_approval"
    # shelf's own requirement first, then shelf, which its gate holds
    assert [(r["name"], r["version"], r["needs_approval"]) for r in problem["required_plugins"]] == [
        ("notes", "1.0.1", False),
        ("shelf", "1.0.0", True),
    ]
    assert [e["loc"][-1] for e in problem["errors"]] == ["shelf"]
    assert await _installed() == {"reader": "1.0.0"}
    assert (await client.get(f"{ORG}/plugin-approvals")).json()["items"] == []


async def test_the_chain_of_requirements_installs_dependencies_first_under_their_own_gate(
    client: AsyncClient, admin: str, offline: Path, second_approval: Callable[[bool], None]
) -> None:
    second_approval(False)  # the deployment waives the second approval: shelf installs on one word
    upgraded = await _reader_at(client, "1.2.0", with_required=True)
    assert upgraded.status_code == 200, upgraded.text
    assert upgraded.json()["also_installed"] == [
        {"name": "notes", "version": "1.0.1"},
        {"name": "shelf", "version": "1.0.0"},
    ]
    assert await _installed() == {"notes": "1.0.1", "reader": "1.2.0", "shelf": "1.0.0"}
    actions = await _actions()
    waived = [p for a, p in actions if a == "plugin.approval.waived"]
    assert [p["approval"] for p in waived] == ["deployment"]  # shelf's, journaled as an install's
    installs = [p for a, p in actions if a == "plugin.install"]
    assert [p["approval"] for p in installs if "approval" in p] == ["deployment"]


async def test_an_install_without_missing_requirements_answers_as_before(
    client: AsyncClient, admin: str, offline: Path
) -> None:
    done = await _install(client, "notes", "1.0.0", with_required=True)
    assert done.status_code == 201, done.text
    assert "also_installed" not in done.json()
