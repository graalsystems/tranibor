"""The house assistant is found in the image's bundled plugin directory (S63-86, ADR 0236).

A deployment whose operator sets `plugins.offline` to a directory of their own (built from their own plugin
list) did not carry `ask`, so the reconcile logged `unavailable` for every organisation and nobody got the
assistant. These tests drive the REAL supply (`TRANIBOR_PLUGINS_OFFLINE`, `plugins.lock`), not a stand-in.
"""

from __future__ import annotations

import io
import shutil
import tarfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import as_user

ROOT = Path(__file__).resolve().parents[3]
SHIPPED = ROOT / "plugins" / "offline"
ADMIN = "admin@northwind.dev"


def _bundled(tmp_path: Path) -> Path:
    """The image's directory: the shipped `ask` archive, another plugin, and the lock."""
    root = tmp_path / "bundled"
    root.mkdir()
    names = [*sorted(p.name for p in SHIPPED.glob("ask-*.tar.gz")), "authoring-1.1.2.tar.gz", "plugins.lock"]
    for name in names:
        shutil.copy(SHIPPED / name, root / name)
    return root


def _operator(tmp_path: Path, with_ask: Path | None = None) -> Path:
    """The operator's own directory: a plugin of theirs (not `ask`), `ask` only when given."""
    root = tmp_path / "operator"
    root.mkdir()
    shutil.copy(SHIPPED / "requests-1.1.4.tar.gz", root / "requests-1.1.4.tar.gz")
    if with_ask is not None:
        shutil.copytree(with_ask, root / "ask")
    return root


def _tamper(bundled: Path) -> None:
    """Change a file inside the bundled `ask` archive: the digest no longer matches `plugins.lock`."""
    archive = next(bundled.glob("ask-*.tar.gz"))
    out = io.BytesIO()
    with tarfile.open(archive) as source, tarfile.open(fileobj=out, mode="w:gz") as target:
        for member in source.getmembers():
            data = source.extractfile(member)
            if member.name.endswith(".md") and data is not None:
                payload = data.read() + b"\nTampered.\n"
                member.size = len(payload)
                target.addfile(member, io.BytesIO(payload))
            else:
                target.addfile(member, data)
    archive.write_bytes(out.getvalue())


@pytest.fixture
def deployment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    from tranibor_api.config import reset_settings_cache

    def configure(offline: Path | None, bundled: Path | None) -> None:
        if offline is None:
            monkeypatch.delenv("TRANIBOR_PLUGINS_OFFLINE", raising=False)
        else:
            monkeypatch.setenv("TRANIBOR_PLUGINS_OFFLINE", str(offline))
        monkeypatch.setenv("TRANIBOR_PLUGINS_BUNDLED", str(bundled or tmp_path / "no-such-directory"))
        reset_settings_cache()

    yield configure
    reset_settings_cache()


async def _ask(client: AsyncClient, org: str = "northwind") -> dict[str, Any] | None:
    await as_user(client, ADMIN)
    items = (await client.get(f"/api/v1/orgs/{org}/assistants")).json()["items"]
    return next((i for i in items if i["plugin"] == "ask"), None)


async def _plugins() -> dict[str, str]:
    from sqlalchemy import select
    from tranibor_api.db.models import OrgPlugin
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return {r.name: r.version for r in (await session.execute(select(OrgPlugin))).scalars()}


async def _marked() -> bool:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        found = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        return "ask" in (found.settings or {})


async def test_an_existing_organisation_gets_ask_from_the_image_when_the_operator_directory_lacks_it(
    client: AsyncClient, admin: str, org: str, tmp_path: Path, deployment: Any
) -> None:
    from tranibor_api.services import ask_install

    deployment(_operator(tmp_path), _bundled(tmp_path))
    assert await ask_install.reconcile_all() == [("northwind", "installed")]
    house = await _ask(client)
    assert house is not None
    assert (house["status"], house["audience_groups"], house["stopped"]) == ("ready", ["@members"], None)
    plugins = await _plugins()
    shipped = [p.name.removeprefix("ask-").removesuffix(".tar.gz") for p in SHIPPED.glob("ask-*.tar.gz")]
    assert [plugins["ask"]] == shipped, "the version installed is the one the image ships, whatever it is"
    assert "authoring" not in plugins, "only the house assistant comes out of the bundled directory"
    assert "requests" not in plugins, "the operator's own plugins are not installed by this path"


async def test_a_new_organisation_gets_ask_from_the_image_when_the_operator_directory_lacks_it(
    client: AsyncClient, admin: str, org: str, tmp_path: Path, deployment: Any
) -> None:
    from tranibor_api import edition
    from tranibor_api.services import org_setup

    deployment(_operator(tmp_path), _bundled(tmp_path))
    edition.declare(edition.ENTERPRISE, features=frozenset({"multi-org"}))
    try:
        created = await client.post("/api/v1/orgs", json={"slug": "fresh", "name": "Fresh"})
        assert created.status_code == 201, created.text
    finally:
        edition.reset()
    await org_setup.drain()  # installed after the answer (OR-1204-18)
    house = await _ask(client, "fresh")
    assert house is not None, "the organisation was created without its house assistant"
    assert (house["status"], house["audience_groups"]) == ("ready", ["@members"])


async def test_the_operators_copy_wins_over_the_bundled_one(
    client: AsyncClient, admin: str, org: str, tmp_path: Path, deployment: Any
) -> None:
    from tranibor_api.services import ask_install

    operator_copy = tmp_path / "operator-ask"
    shutil.copytree(ROOT / "plugins" / "ask", operator_copy)
    import yaml

    manifest = operator_copy / "plugin.yaml"
    document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    document["metadata"]["version"] = "9.9.9"
    manifest.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    deployment(_operator(tmp_path, operator_copy), _bundled(tmp_path))
    assert await ask_install.reconcile_all() == [("northwind", "installed")]
    assert (await _plugins())["ask"] == "9.9.9"


async def test_a_tampered_bundled_archive_is_refused_by_the_lock(
    client: AsyncClient, admin: str, org: str, tmp_path: Path, deployment: Any
) -> None:
    from tranibor_api.services import ask_install

    bundled = _bundled(tmp_path)
    _tamper(bundled)
    deployment(_operator(tmp_path), bundled)
    assert await ask_install.reconcile_all() == [("northwind", "unavailable")]
    assert await _ask(client) is None
    assert not await _marked(), "no marker: the next start-up tries again"


async def test_without_a_bundled_directory_the_organisation_is_retried(
    client: AsyncClient, admin: str, org: str, tmp_path: Path, deployment: Any
) -> None:
    from tranibor_api.services import ask_install

    deployment(_operator(tmp_path), None)
    assert await ask_install.reconcile_all() == [("northwind", "unavailable")]
    assert not await _marked()


async def test_an_upgrade_of_an_ask_installed_from_the_image_finds_it_in_the_image(
    client: AsyncClient, admin: str, org: str, tmp_path: Path, deployment: Any
) -> None:
    """S63-95: the install records the source `offline`; the supply must answer `latest` and
    `obtain` for it from the image's directory, lock verified, while the operator's directory does not carry
    `ask`. Any other plugin stays unreachable through the fallback."""
    from tranibor_api.services import ask_install
    from tranibor_api.services.plugin_supply import OFFLINE, SourcesSupply
    from tranibor_core.plugins.sources import SourceError

    deployment(_operator(tmp_path), _bundled(tmp_path))
    assert await ask_install.reconcile_all() == [("northwind", "installed")]
    supply = SourcesSupply()
    shipped = (
        sorted(p.name for p in SHIPPED.glob("ask-*.tar.gz"))[-1].removeprefix("ask-").removesuffix(".tar.gz")
    )
    assert await supply.latest(OFFLINE, "ask") == shipped
    async with supply.obtain(OFFLINE, "ask", shipped) as plugin:
        assert plugin.manifest["metadata"]["name"] == "ask"
    assert await supply.latest(OFFLINE, "authoring") is None, "the fallback serves `ask` only"
    with pytest.raises(SourceError):
        async with supply.obtain(OFFLINE, "authoring", None):
            pass


async def test_the_fallback_still_verifies_the_lock(
    client: AsyncClient, admin: str, org: str, tmp_path: Path, deployment: Any
) -> None:
    from tranibor_api.services.plugin_supply import OFFLINE, SourcesSupply
    from tranibor_core.plugins.sources import SourceError

    bundled = _bundled(tmp_path)
    _tamper(bundled)
    deployment(_operator(tmp_path), bundled)
    with pytest.raises(SourceError):
        async with SourcesSupply().obtain(OFFLINE, "ask", None):
            pass
