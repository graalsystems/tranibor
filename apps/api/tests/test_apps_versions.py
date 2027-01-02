"""An installed plugin keeps its apps, and the files of the versions still in use (S112-21, ADR 0393).

The plugin is the fixture `field-desk`, whose app has a custom page, copied at several versions. A customer
is an `app_installations` row, pinned with `versions.pin` as whatever makes one must pin it."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import shutil
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import add_member, as_user, make_project
from .conftest import without_postgres

ORG = "/api/v1/orgs/northwind"
FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "field-desk"
ADMIN, SECOND = "admin@northwind.dev", "second-admin@northwind.dev"
PAGE = "apps/field-desk/new-quote.html"
VERSIONS = ("1.0.0", "1.1.0", "1.2.0", "1.3.0")


def _copy(root: Path, version: str, *, page: bool = True) -> None:
    target = root / "field-desk" / version
    shutil.copytree(FIXTURE, target)
    manifest = target / "plugin.yaml"
    document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    document["metadata"]["version"] = version
    manifest.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    if not page:
        app = target / "apps" / "field-desk.yaml"
        document = yaml.safe_load(app.read_text(encoding="utf-8"))
        for screen in document["screens"]:
            screen.pop("page", None)
        app.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
        (target / PAGE).unlink()


@pytest.fixture
def offline(tmp_path: Path, admin: str) -> Iterator[Path]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    for version in VERSIONS:
        _copy(root, version)
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


@pytest.fixture(autouse=True)
def _the_daily_pass_has_not_run() -> None:
    from tranibor_api.services.apps import versions

    versions._done_at.clear()


async def _approved(client: AsyncClient, asked: Any) -> None:
    assert asked.status_code == 202, asked.text
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    await as_user(client, ADMIN)


async def _install(client: AsyncClient) -> None:
    await as_user(client, ADMIN)
    body = {"source": "offline", "name": "field-desk", "version": "1.0.0"}
    await _approved(client, await client.post(f"{ORG}/plugins/install", json=body))


async def _upgrade(client: AsyncClient, version: str) -> None:
    asked = await client.post(f"{ORG}/plugins/field-desk/upgrade", json={"version": version})
    await _approved(client, asked)


async def _row() -> tuple[str, str]:
    """The organisation and the digest of the installed version."""
    from tranibor_api.db.models import OrgPlugin
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (await session.execute(select(OrgPlugin).where(OrgPlugin.name == "field-desk"))).scalar_one()
        return row.org_id, row.digest


async def _stored() -> set[str]:
    from tranibor_api.db.models import OrgPluginFile
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return set((await session.execute(select(OrgPluginFile.digest).distinct())).scalars())


def _installation(org_id: str, project_id: str, slug: str, digest: str) -> Any:
    from tranibor_api.db.models import AppInstallation

    return AppInstallation(
        org_id=org_id, project_id=project_id, slug=slug, plugin="field-desk", app_name="field-desk",
        plugin_version="1.0.0", plugin_digest=digest, customer=slug,
    )  # fmt: skip


async def _customer(client: AsyncClient, slug: str) -> tuple[str, str]:
    """A customer pinned at the installed version: its id and that digest."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import versions

    org_id, digest = await _row()
    project = await make_project(client, slug)
    async with session_scope() as session:
        await versions.pin(session, org_id, digest)
        row = _installation(org_id, project["id"], slug, digest)
        session.add(row)
        await session.flush()
        return str(row.id), digest


async def _leaves(installation_id: str) -> None:
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        await session.delete(await session.get(AppInstallation, installation_id))


async def _app_at(org_id: str, digest: str, name: str = "field-desk") -> Any:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_files

    async with session_scope() as session:
        return await plugin_files.app_at(session, org_id, digest, name)


async def test_an_install_keeps_the_app_its_page_icon_and_template(
    client: AsyncClient, offline: Path
) -> None:
    from tranibor_api.db.models import OrgPluginFile
    from tranibor_api.db.session import session_scope

    await _install(client)
    async with session_scope() as session:
        paths = set((await session.execute(select(OrgPluginFile.path))).scalars())
    assert {
        "plugin.yaml", "apps/field-desk.yaml", PAGE, "apps/field-desk/icon.png",
        "templates/field-desk/manifest.yaml", "templates/field-desk/workflows/quote.yaml",
    } <= paths  # fmt: skip
    listed = (await client.get(f"{ORG}/plugins")).json()["items"]
    assert listed[0]["contents"]["apps"] == ["field-desk"]


async def test_app_at_reads_the_pinned_version_after_two_upgrades(client: AsyncClient, offline: Path) -> None:
    from tranibor_api.services import plugin_files

    await _install(client)
    org_id, pinned = await _row()
    await _upgrade(client, "1.1.0")
    await _upgrade(client, "1.2.0")
    plugin_files._apps.clear()
    found = await _app_at(org_id, pinned)
    assert found is not None
    assert found.document["metadata"]["name"] == "field-desk"
    assert found.texts["fr"]["Today"] == "Aujourd'hui"
    content = (FIXTURE / PAGE).read_bytes()
    page = found.pages["new-quote"]
    assert page.content == content
    script = content.decode().split("<script>", 1)[1].split("</script>", 1)[0]
    assert base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() in page.inline_scripts
    assert found.icon == (FIXTURE / "apps/field-desk/icon.png").read_bytes()
    assert await _app_at(org_id, pinned) is found  # cached: a digest never changes its content
    assert await _app_at(org_id, pinned, "another") is None
    assert await _app_at(org_id, "sha256:" + "0" * 64) is None
    assert await _app_at("another-organisation", pinned) is None


async def test_an_upgrade_keeps_the_files_an_installation_pins(client: AsyncClient, offline: Path) -> None:
    await _install(client)
    _, pinned = await _customer(client, "acme")
    for version in VERSIONS[1:]:
        await _upgrade(client, version)
    assert pinned in await _stored()


async def test_a_roleanswers_for_of_what_the_pinned_version_says(client: AsyncClient, offline: Path) -> None:
    """What `AppCtx` gives a person of the app (S112-22): the groups of their role, as the manifest writes
    them; none for a role that decides nothing, nor for an app whose files are gone."""
    from tranibor_api.app_sessions import answers_for_of
    from tranibor_api.db.session import session_scope

    await _install(client)
    org_id, digest = await _row()
    async with session_scope() as session:
        here = _installation(org_id, "a-project", "acme", digest)
        assert await answers_for_of(session, here, "owner") == {"owner"}
        assert await answers_for_of(session, here, "office") == set()
        assert await answers_for_of(session, here, "nobody") == set()
        gone = _installation(org_id, "a-project", "acme", "sha256:" + "0" * 64)
        assert await answers_for_of(session, gone, "owner") == set()


async def test_the_files_nobody_pins_are_removed_after_two_versions(
    client: AsyncClient, offline: Path
) -> None:
    await _install(client)
    seen = [(await _row())[1]]
    for version in VERSIONS[1:3]:
        await _upgrade(client, version)
        seen.append((await _row())[1])
    assert await _stored() == set(seen)  # the current one and the two before it
    await _upgrade(client, "1.3.0")
    seen.append((await _row())[1])
    assert await _stored() == set(seen[1:])


async def test_the_daily_pass_removes_what_nobody_names_any_more(client: AsyncClient, offline: Path) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.db.base import utcnow
    from tranibor_api.services.apps import versions

    await _install(client)
    installation, pinned = await _customer(client, "acme")
    for version in VERSIONS[1:]:
        await _upgrade(client, version)
    now = utcnow()
    assert await versions.forget(get_settings(), now=now) == 0
    assert pinned in await _stored()
    await _leaves(installation)
    assert await versions.forget(get_settings(), now=now + timedelta(hours=23)) == 0  # once a day
    assert pinned in await _stored()
    assert await versions.forget(get_settings(), now=now + timedelta(days=1)) == 1
    assert pinned not in await _stored()
    assert len(await _stored()) == 3


async def test_a_rollout_that_runs_keeps_the_files_of_its_target(client: AsyncClient, offline: Path) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.db.base import utcnow
    from tranibor_api.db.models import AppRollout
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import versions

    await _install(client)
    org_id, target = await _row()
    async with session_scope() as session:
        session.add(
            AppRollout(
                org_id=org_id, app="field-desk/field-desk", to_version="1.0.0", to_digest=target,
                status="running", started_at=utcnow(),
            )
        )  # fmt: skip
    for version in VERSIONS[1:]:
        await _upgrade(client, version)
    assert target in await _stored()
    async with session_scope() as session:
        (await session.execute(select(AppRollout))).scalar_one().status = "done"
    assert await versions.forget(get_settings(), now=utcnow()) == 1
    assert target not in await _stored()


async def test_a_version_that_is_gone_cannot_be_pinned(client: AsyncClient, offline: Path) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.apps import versions

    await _install(client)
    org_id, first = await _row()
    for version in VERSIONS[1:]:
        await _upgrade(client, version)
    async with session_scope() as session:
        with pytest.raises(ApiError) as refused:
            await versions.pin(session, org_id, first)
    assert refused.value.status_code == 409
    assert refused.value.extra["code"] == "plugin_version_gone"


async def test_a_plugin_with_a_page_waits_for_a_second_administrator(
    client: AsyncClient, offline: Path
) -> None:
    await as_user(client, ADMIN)
    body = {"source": "offline", "name": "field-desk", "version": "1.0.0"}
    asked = await client.post(f"{ORG}/plugins/install", json=body)
    assert asked.status_code == 202, asked.text
    assert asked.json()["reasons"] == [{"kind": "app_page", "name": "field-desk", "detail": PAGE}]
    assert await _stored() == set()


async def test_one_with_blocks_only_does_not(client: AsyncClient, offline: Path) -> None:
    await as_user(client, ADMIN)
    _copy(offline, "2.0.0", page=False)
    body = {"source": "offline", "name": "field-desk", "version": "2.0.0"}
    installed = await client.post(f"{ORG}/plugins/install", json=body)
    assert installed.status_code == 201, installed.text


async def test_a_plugin_in_use_is_not_uninstalled(client: AsyncClient, offline: Path) -> None:
    await _install(client)
    first, _ = await _customer(client, "bravo")
    second, _ = await _customer(client, "acme")
    before = await _stored()
    refused = await client.delete(f"{ORG}/plugins/field-desk")
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "apps_installed"
    assert "acme, bravo" in refused.json()["detail"]
    assert await _stored() == before
    await _leaves(first)
    await _leaves(second)
    await _upgrade(client, "1.1.0")
    removed = await client.delete(f"{ORG}/plugins/field-desk")
    assert removed.status_code == 200, removed.text
    assert await _stored() == set()  # the versions before the current one go with it


async def test_every_customer_counts_and_a_hidden_one_is_not_named(
    client: AsyncClient, offline: Path
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services import confidential
    from tranibor_api.services.apps import versions

    await _install(client)
    org_id, _ = await _row()
    await _customer(client, "acme")
    await _customer(client, "secret")
    async with session_scope() as session:
        project = (await session.execute(select(Project).where(Project.slug == "secret"))).scalar_one()
        project.confidential = True
        hidden = project.id
    async with session_scope() as session:
        session.info[confidential._HIDDEN] = frozenset({hidden})  # an armed session filters its reads
        with pytest.raises(ApiError) as refused:
            await versions.refuse_if_in_use(session, org_id, "field-desk", frozenset({hidden}))
    assert "acme" in refused.value.detail and "1 other" in refused.value.detail
    assert "secret" not in refused.value.detail
    assert refused.value.extra["errors"] == [{"code": "apps_installed", "msg": "acme"}]


# -- the races, on PostgreSQL: a row lock is what keeps them, and SQLite has none -----------------------

DIGEST = "sha256:" + "d" * 64


async def _kept_digest() -> tuple[str, str]:
    """An organisation, a project of it, and a version nobody names."""
    from tranibor_api.db.models import Organization, OrgPluginFile, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        project = Project(org_id=org.id, slug="acme", name="Acme")
        session.add(project)
        for path in ("apps/x.yaml", "plugin.yaml"):
            session.add(OrgPluginFile(org_id=org.id, digest=DIGEST, path=path, content=b"x"))
        await session.flush()
        return str(org.id), str(project.id)


async def _files() -> int:
    from tranibor_api.db.models import OrgPluginFile
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return len((await session.execute(select(OrgPluginFile.path))).all())


@without_postgres
async def test_a_pass_waits_for_an_install_that_is_pinning_the_version(pg_app: Any) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import versions

    org_id, project_id = await _kept_digest()

    async def drop() -> int:
        async with session_scope(orgs="*") as session:
            return await versions.drop_unnamed(session, org_id, [DIGEST])

    async with session_scope(orgs="*") as session:
        await versions.pin(session, org_id, DIGEST)
        session.add(_installation(org_id, project_id, "acme", DIGEST))
        await session.flush()
        dropping = asyncio.create_task(drop())
        done, _ = await asyncio.wait({dropping}, timeout=1)
        assert not done  # the row lock holds it until the install commits
    assert await dropping == 0
    assert await _files() == 2


@without_postgres
async def test_an_install_that_meets_a_pass_is_refused(pg_app: Any) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.apps import versions

    org_id, _ = await _kept_digest()

    async def pin() -> None:
        async with session_scope(orgs="*") as session:
            await versions.pin(session, org_id, DIGEST)

    async with session_scope(orgs="*") as session:
        assert await versions.drop_unnamed(session, org_id, [DIGEST]) == 1
        pinning = asyncio.create_task(pin())
        done, _ = await asyncio.wait({pinning}, timeout=1)
        assert not done
    with pytest.raises(ApiError):
        await pinning
    assert await _files() == 0


@without_postgres
async def test_an_upgrade_back_to_a_version_being_dropped_keeps_its_files(pg_app: Any) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_installer
    from tranibor_api.services.apps import versions

    org_id, _ = await _kept_digest()

    async def store() -> None:
        async with session_scope(orgs="*") as session:
            files = {"apps/x.yaml": b"x", "plugin.yaml": b"x"}
            await plugin_installer._store_files(session, org_id, DIGEST, files)

    async with session_scope(orgs="*") as session:
        assert await versions.drop_unnamed(session, org_id, [DIGEST]) == 1
        storing = asyncio.create_task(store())
        done, _ = await asyncio.wait({storing}, timeout=1)
        assert not done
    await storing
    assert await _files() == 2
