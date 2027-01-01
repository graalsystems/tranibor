# SPDX-License-Identifier: Apache-2.0
"""A customer of an app sees who reads their data, and can leave with it (S112-45)."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import tracemalloc
import zipfile
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from tranibor_adapters.fakes.storage import FakeObjectStore
from tranibor_adapters.storage import ObjectNotFoundError, ObjectStoreError
from tranibor_contracts import artifact_digest
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits.app_scenes import Scene, _add, _ask, _item, _output, _scene, _set
from .kits.every_table import seed
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture

APPS = "/api/v1/orgs/northwind/apps"
ADMIN = "admin@northwind.dev"


@pytest.fixture
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api import object_store as module

    before = module._store
    fake = FakeObjectStore()
    module._store = fake
    yield fake
    module._store = before


# ───────────────────────────── helpers ─────────────────────────────


async def _run() -> int:
    from tranibor_api.config import get_settings
    from tranibor_api.services.apps import exports

    return await exports.run(get_settings(), now=utcnow())


async def _export(client: AsyncClient, app: str = "acme") -> dict[str, Any]:
    asked = await client.post(f"{APPS}/{app}/exports")
    assert asked.status_code == 202, asked.text
    return dict(asked.json())


async def _taken_away(client: AsyncClient, app: str = "acme") -> zipfile.ZipFile:
    asked = await _export(client, app)
    assert await _run() == 1
    got = await client.get(f"{APPS}/{app}/exports/{asked['id']}/file")
    assert got.status_code == 200, got.text
    assert got.headers["content-disposition"] == f'attachment; filename="{app}-export.zip"'
    assert got.headers["cache-control"] == "private, no-store"
    assert int(got.headers["content-length"]) == len(got.content)
    archive = zipfile.ZipFile(io.BytesIO(got.content))
    assert archive.testzip() is None
    return archive


def _text(archive: zipfile.ZipFile) -> str:
    return "\n".join(
        f"{name}\n{archive.read(name).decode('utf-8', 'replace')}" for name in archive.namelist()
    )


def _lines(archive: zipfile.ZipFile, name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in archive.read(name).decode().splitlines()]


async def _customer_work(scene: Scene, store: FakeObjectStore, mark: str) -> dict[str, str]:
    """One row of each exported table for this customer, each holding a word of its own."""
    from tranibor_api.db.models import (
        Action,
        ActionEffect,
        AgentSessionRecord,
        AppInvitation,
        AppPhoneMessage,
        ArtifactRecord,
        KnowledgeBase,
        KnowledgeDocument,
        MemoryFact,
        Project,
        WorkItemMessage,
    )
    from tranibor_api.db.session import session_scope

    words = {
        table: f"{mark}-{table}"
        for table in (
            "work_items",
            "human_requests",
            "work_item_messages",
            "app_phone_messages",
            "actions",
            "action_effects",
            "artifacts",
            "knowledge_bases",
            "knowledge_documents",
            "memory_facts",
            "agent_sessions",
            "app_installations",
            "app_grants",
            "app_invitations",
        )
    }
    item = await _item(scene, fields={"note": words["work_items"]})
    await _ask(
        scene,
        item,
        "t-approve",
        decided_at=utcnow(),
        decided_by=ADMIN,
        decision={"approved": True, "answer": words["human_requests"]},
    )
    await _add(
        WorkItemMessage(
            org_id=scene.org_id,
            project_id=scene.project_id,
            work_item_id=item,
            via="mail",
            source_id=f"{mark}-1",
            sender="camille@example.net",
            text=words["work_item_messages"],
            at=utcnow(),
        )
    )
    action = await _add(
        Action(
            org_id=scene.org_id,
            project_id=scene.project_id,
            work_item_id=item,
            origin="workflow",
            kind="send",
            title=words["actions"],
            status="done",
        )
    )
    await _add(
        ActionEffect(
            org_id=scene.org_id,
            action_id=action,
            position=0,
            key=f"{mark}-effect",
            effect="mail.send",
            params={"text": words["action_effects"], "api_key": f"{mark}-SECRET-ARG"},
            status="done",
        )
    )
    await _add(
        AppPhoneMessage(
            org_id=scene.org_id,
            project_id=scene.project_id,
            installation_id=scene.installation_id,
            action_id=action,
            position=0,
            effect_key=f"{mark}-phone",
            to="+33600000000",
            text=words["app_phone_messages"],
            status="sent",
            expires_at=utcnow() + timedelta(days=1),
        )
    )
    await _output(scene, item, "letter", words["artifacts"])
    data = b"%PDF handed " + mark.encode()
    key = f"orgs/{scene.org_id}/work-items/{item}/artifacts/{mark}/0"
    await store.put(key, data, "application/pdf")
    await _add(
        ArtifactRecord(
            org_id=scene.org_id,
            work_item_id=item,
            name="../../etc/passwd",
            version=1,
            type="file",
            kind="file",
            media_type="application/pdf",
            digest=artifact_digest(data),
            size=len(data),
            storage_key=key,
            run_id="run-1",
        )
    )
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, scene.project_id)
        assert project is not None
        slug = project.slug
    base = await _add(
        KnowledgeBase(
            org_id=scene.org_id,
            slug=f"kb-{mark}",
            name=words["knowledge_bases"],
            scope="projects",
            projects=[slug],
            owner_project=slug,
        )
    )
    await _add(
        KnowledgeDocument(
            org_id=scene.org_id,
            knowledge_base_id=base,
            filename="price list.txt",
            title="Prices",
            mime="text/plain",
            size_bytes=len(words["knowledge_documents"]),
            digest="sha256:0",
            content=words["knowledge_documents"].encode(),
            status="ready",
        )
    )
    await _add(
        MemoryFact(
            org_id=scene.org_id,
            project_id=scene.project_id,
            kind="fact",
            subject="customer",
            content=words["memory_facts"],
        )
    )
    await _add(
        AgentSessionRecord(
            org_id=scene.org_id,
            project_id=scene.project_id,
            app_installation_id=scene.installation_id,
            agent_slug="helper",
            agent_version=1,
            user_id=f"{scene.app}@example.org",
            expires_at=utcnow() + timedelta(days=1),
            messages=[
                {"role": "system", "content": f"{mark}-SECRET-PROMPT"},
                {"role": "user", "content": words["agent_sessions"]},
            ],
        )
    )
    await _add(
        AppInvitation(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            email=f"invited-{mark}@example.org",
            display_name=f"=HYPERLINK() {words['app_invitations']}",
            role="member",
            token_sha256=f"{mark}-SECRET-DIGEST",
            expires_at=utcnow() + timedelta(days=1),
        )
    )
    # Two tables whose content is not a word the test chose.
    words["app_grants"] = f"{scene.app}@example.org"
    words["knowledge_bases"] = f"kb-{mark}"
    return words


async def _on_the_project(scene: Scene) -> None:
    """A confidential project is archived and erased by somebody who is on it."""
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        admin = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        session.add(
            Membership(user_id=admin.id, org_id=scene.org_id, project_id=scene.project_id, role="org_admin")
        )


async def _with_settings(scene: Scene, mark: str) -> None:
    """A setting the app marks as never read back, beside one that is the customer's."""
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.services import plugin_files

    files = plugin_files._apps[(scene.org_id, scene.digest, "field-desk")]
    files.document["settings"] = {
        "type": "object",
        "properties": {
            "trade_name": {"type": "string"},
            "shop_key": {"type": "string", "writeOnly": True},
            "box": {"type": "object", "properties": {"word": {"type": "string", "format": "password"}}},
        },
    }
    await _set(
        AppInstallation,
        scene.installation_id,
        settings={
            "trade_name": f"{mark}-app_installations",
            "shop_key": f"{mark}-SECRET-SETTING",
            "box": {"word": f"{mark}-SECRET-PASSWORD"},
        },
    )


# ───────────────────────────── the export ─────────────────────────────


def _walled(walls: Any) -> set[str]:
    """The tables that hold a customer's rows. `read` is the organisation's own, which a walled session reads
    and never writes, and the head of its journal moves by a trigger: both stay when a customer goes."""
    return {
        name
        for name, wall in walls.items()
        if wall.verdict not in ("none", "read") and name != "audit_chain_heads"
    }


def _of_a_customer() -> set[str]:
    """Every table that can hold something of a project or of an installation, from the models."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.project_wall import WALLS

    tables = Base.metadata.tables
    found = {
        name for name, table in tables.items() if {"project_id", "installation_id"} & set(table.c.keys())
    }
    found |= _walled(WALLS)
    reached = {"projects", "app_installations"}
    while True:
        more = {
            name
            for name, table in tables.items()
            if name not in reached and {k.column.table.name for k in table.foreign_keys} & reached
        }
        if not more:
            break
        reached |= more
    return (found | reached) - {"projects"}


async def test_the_export_holds_every_table_with_a_project(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.base import Base
    from tranibor_api.services.apps import exports

    undecided = _of_a_customer() - set(exports.EXPORTED) - set(exports.NOT_EXPORTED)
    assert not undecided, f"say in exports.py whether these leave with the customer: {sorted(undecided)}"
    assert not set(exports.EXPORTED) & set(exports.NOT_EXPORTED)
    unknown = (set(exports.EXPORTED) | set(exports.NOT_EXPORTED)) - set(Base.metadata.tables)
    assert not unknown

    mine, other = await _scene("acme"), await _scene("other")
    await _with_settings(mine, "mine")
    words = await _customer_work(mine, store, "mine")
    await _customer_work(other, store, "their")
    assert set(words) == set(exports.EXPORTED), "a table said to be exported is filled and looked for here"

    archive = await _taken_away(client)
    whole = _text(archive)

    missing = {table for table, word in words.items() if word not in whole}
    assert not missing, f"said to be exported and not in the archive: {sorted(missing)}\n{whole[:4000]}"
    assert "their-" not in whole and "other@example.org" not in whole, "another customer's"
    for secret in ("SECRET-ARG", "SECRET-SETTING", "SECRET-PASSWORD", "SECRET-PROMPT", "SECRET-DIGEST"):
        assert f"mine-{secret}" not in whole, secret
    assert ADMIN not in whole, "who decided is named, never their address"
    assert "shop_key" in archive.read("README.txt").decode()
    # A name from a stranger is one plain name under the folder of its work item.
    for name in archive.namelist():
        assert not name.startswith(("/", "\\")) and ".." not in name.split("/"), name
        assert name.count("/") <= 2, name
    assert len({n.casefold() for n in archive.namelist()}) == len(archive.namelist())
    people = list(csv.reader(io.StringIO(archive.read("people.csv").decode())))
    assert all(not value.startswith(("=", "+", "-", "@")) for row in people for value in row), people
    assert any(value.startswith("'=HYPERLINK") for row in people for value in row)


async def test_what_a_restricted_base_marked_stays(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import WorkItem

    scene = await _scene("acme")
    item = await _item(scene, fields={"note": "KEPT-FIELD"})
    await _output(scene, item, "letter", "KEPT-OUTPUT")
    await _set(WorkItem, item, restricted_knowledge=True)
    archive = await _taken_away(client)
    whole = _text(archive)
    assert "KEPT-FIELD" not in whole and "KEPT-OUTPUT" not in whole and "Title acme-" not in whole
    assert _lines(archive, "work-items.jsonl")[0]["content_withheld"] is True
    assert "restricted knowledge" in archive.read("README.txt").decode()


async def test_work_marked_while_the_export_is_made_keeps_its_content(
    client: AsyncClient, admin: str, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The archive of a large customer takes minutes, and runs go on."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.services.apps import exports

    scene = await _scene("acme")
    item = await _item(scene, fields={"note": "KEPT-FIELD"})
    await _output(scene, item, "letter", "KEPT-OUTPUT")
    begun = exports._customer

    async def marked_just_after(*args: Any) -> Any:
        customer = await begun(*args)
        assert not customer.marked
        await _set(WorkItem, item, restricted_knowledge=True)
        return customer

    monkeypatch.setattr(exports, "_customer", marked_just_after)
    archive = await _taken_away(client)
    whole = _text(archive)
    assert "KEPT-FIELD" not in whole and "KEPT-OUTPUT" not in whole and "Title acme-" not in whole
    assert "restricted knowledge" in archive.read("README.txt").decode()


async def test_one_export_at_a_time_kept_seven_days(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.services.apps import exports

    await _scene("acme")
    asked = await _export(client)
    again = await client.post(f"{APPS}/acme/exports")
    assert again.status_code == 409 and again.json()["code"] == "export_running", again.text
    early = await client.get(f"{APPS}/acme/exports/{asked['id']}/file")
    assert early.status_code == 404
    assert await _run() == 1
    ready = (await client.get(f"{APPS}/acme/exports/{asked['id']}")).json()
    assert ready["status"] == "ready" and ready["bytes"] > 0
    assert (await client.get(f"{APPS}/acme")).json()["latest_export"]["id"] == asked["id"]
    assert len(store.objects) == 1

    assert await exports.run(get_settings(), now=utcnow() + timedelta(days=7, hours=1)) == 0
    assert not store.objects, "the bytes go after seven days"
    gone = (await client.get(f"{APPS}/acme/exports/{asked['id']}")).json()
    assert gone["status"] == "expired"
    assert (await client.get(f"{APPS}/acme/exports/{asked['id']}/file")).status_code == 404


async def test_a_token_takes_no_customer_s_data_away(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    await _scene("acme")
    asked = await _export(client)
    assert await _run() == 1
    token = (await client.post("/api/v1/me/tokens", json={"name": "t", "scopes": ["*"]})).json()["token"]
    client.cookies.clear()
    for path in (f"{APPS}/acme/exports/{asked['id']}", f"{APPS}/acme/exports/{asked['id']}/file"):
        refused = await client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert refused.status_code == 403, refused.text


async def test_a_worker_that_lost_its_lease_does_not_finish_over_another(
    client: AsyncClient, admin: str, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import AppExport
    from tranibor_api.db.session import session_scope

    scene = await _scene("acme")
    await _item(scene)
    asked = await _export(client)
    theirs = utcnow() + timedelta(hours=1)

    original = store.put_stream

    async def taken_over(key: str, chunks: AsyncIterator[bytes], media_type: str) -> str:
        written = await original(key, chunks, media_type)
        # Another worker holds it now: this one stalled past its lease.
        await _set(AppExport, asked["id"], lease_until=theirs, storage_key="orgs/x/app-exports/theirs.zip")
        return written

    monkeypatch.setattr(store, "put_stream", taken_over)
    assert await _run() == 0
    assert not store.objects, "what the late worker wrote is removed"
    async with session_scope(orgs="*") as session:
        row = await session.get(AppExport, asked["id"])
        assert row is not None
        assert (row.status, row.storage_key) == ("preparing", "orgs/x/app-exports/theirs.zip")


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_replicas_make_one_zip(client: AsyncClient, admin: str, store: FakeObjectStore) -> None:
    scene = await _scene("acme")
    for _ in range(150):
        await _item(scene)
    await _export(client)
    written = await asyncio.gather(_run(), _run(), _run())
    assert sorted(written) == [0, 0, 1], written
    assert store.puts == 1 and len(store.objects) == 1


class _FileStore(FakeObjectStore):
    """Objects on disk, written and read piece by piece: what is held in memory is the producer's."""

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root

    def _path(self, key: str) -> Path:
        return self.root / key.replace("/", "_")

    async def put(self, key: str, data: bytes, media_type: str) -> str:
        self._path(key).write_bytes(data)
        return self.url_of(key)

    async def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            raise ObjectNotFoundError(key) from None

    async def put_stream(self, key: str, chunks: AsyncIterator[bytes], media_type: str) -> str:
        with self._path(key).open("wb") as out:
            async for chunk in chunks:
                out.write(chunk)
        return self.url_of(key)


async def test_a_large_export_does_not_fill_the_memory(
    client: AsyncClient, admin: str, tmp_path: Path
) -> None:
    from tranibor_api import object_store as module
    from tranibor_api.db.models import ArtifactRecord, WorkItem
    from tranibor_api.db.session import session_scope

    disk = _FileStore(tmp_path)
    before = module._store
    module._store = disk
    try:
        scene = await _scene("acme")
        size = 300 * 1024
        async with session_scope(orgs="*") as session:
            items = [
                WorkItem(
                    project_id=scene.project_id,
                    tracker_key=f"big-{n}",
                    title="t",
                    state="open",
                    fields={"note": "n" * 500},
                )
                for n in range(2000)
            ]
            session.add_all(items)
            await session.flush()
            for n, item in enumerate(items[:200]):
                data = os.urandom(size)  # does not compress: the archive is as large as the files
                key = f"big/{n}"
                await disk.put(key, data, "application/octet-stream")
                session.add(
                    ArtifactRecord(
                        org_id=scene.org_id,
                        work_item_id=item.id,
                        name="photo",
                        version=1,
                        type="file",
                        kind="file",
                        media_type="application/octet-stream",
                        digest=artifact_digest(data),
                        size=size,
                        storage_key=key,
                        run_id="r",
                    )
                )
        await _export(client)
        tracemalloc.start()
        try:
            assert await _run() == 1
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        archive_path = next(tmp_path.glob("orgs_*"))
        assert archive_path.stat().st_size > 200 * size
        assert peak < 30 * 1024 * 1024, f"{peak / 1024 / 1024:.0f} MiB held for a 60 MiB archive"
        with zipfile.ZipFile(archive_path) as archive:
            assert len([n for n in archive.namelist() if n.startswith("documents/")]) == 200
            assert len(archive.read("work-items.jsonl").splitlines()) == 2000
    finally:
        module._store = before


# ───────────────────────────── who reads ─────────────────────────────


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_a_customer_does_not_see_the_addresses_of_the_partner_s_people(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import AppGrant, AppInvitation, Membership, Organization, User
    from tranibor_api.db.session import session_scope

    scene = await _scene("acme")
    elsewhere = await _scene("other")
    async with session_scope(orgs="*") as session:
        admin_row = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        admin_row.display_name = "Ada Admin"
        worker = User(email="worker@partner.example", display_name="Wes Worker")
        nameless = User(email="nameless@partner.example", display_name="nameless@partner.example")
        stranger = User(email="stranger@partner.example", display_name="Sam Stranger")
        # An address an administrator with no role invited for themselves, then removed.
        second = User(email="second-self@partner.example", display_name="Their Other Name")
        session.add_all([worker, nameless, stranger, second])
        await session.flush()
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        for person, project in (
            (worker, scene.project_id),
            (nameless, scene.project_id),
            (stranger, elsewhere.project_id),
        ):
            session.add(Membership(user_id=person.id, org_id=org_id, project_id=project, role="developer"))
        session.add(
            AppGrant(
                org_id=org_id,
                installation_id=scene.installation_id,
                user_id=second.id,
                role="member",
                ended_at=utcnow(),
            )
        )
        # Named as the invitation they accepted here named them; one who accepted none has no name here,
        # since the account's own name may be the one another organisation knows them by.
        unnamed = User(email="unnamed@partner.example", display_name="Known Elsewhere")
        session.add(unnamed)
        await session.flush()
        session.add(
            AppGrant(org_id=org_id, installation_id=scene.installation_id, user_id=unnamed.id, role="viewer")
        )
        session.add(
            AppInvitation(
                org_id=org_id,
                installation_id=scene.installation_id,
                email=second.email,
                display_name="Second Self",
                role="member",
                token_sha256="second-self",
                expires_at=utcnow(),
                accepted_at=utcnow(),
                accepted_by=second.id,
            )
        )

    client.cookies.clear()
    got = await client.get(scene.url("/account"), headers=scene.headers)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["email"] == "acme@example.org"
    assert body["partner"]["name"] == "Northwind"
    assert body["partner"]["people"] == ["", "Ada Admin", "Wes Worker"]
    second_self, stays = sorted(body["others"], key=lambda o: o["until"] is None)
    assert (second_self["name"], second_self["role"]) == ("Second Self", "member")
    assert second_self["since"] and second_self["until"]
    assert (stays["name"], stays["role"], stays["until"]) == ("", "viewer", None)
    assert "Known Elsewhere" not in got.text and "Their Other Name" not in got.text
    assert got.text.count("@") == 1, f"only their own address: {got.text}"
    assert "Stranger" not in got.text and "other@" not in got.text
    assert len(body["sessions"]) == 1 and body["sessions"][0]["current"] is True


async def test_the_customer_reads_who_took_a_copy_of_their_data(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import AppExport, Organization, User
    from tranibor_api.db.session import session_scope

    scene, elsewhere = await _scene("acme"), await _scene("other")
    async with session_scope(orgs="*") as session:
        asker = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        asker.display_name = "Ada Admin"
        org_id = await session.scalar(select(Organization.id).where(Organization.slug == "northwind"))
        now = utcnow()
        for place, status, by, days in (
            (scene, "expired", asker.id, 30),
            (scene, "ready", None, 1),
            (scene, "failed", asker.id, 0),  # nothing was taken
            (elsewhere, "ready", asker.id, 0),
        ):
            session.add(
                AppExport(
                    org_id=org_id,
                    installation_id=place.installation_id,
                    status=status,
                    asked_by=by,
                    asked_at=now - timedelta(days=days),
                )
            )

    client.cookies.clear()
    got = await client.get(scene.url("/account"), headers=scene.headers)

    assert got.status_code == 200, got.text
    assert [copy["name"] for copy in got.json()["copies"]] == ["", "Ada Admin"]
    assert got.text.count("@") == 1, f"only their own address: {got.text}"


# ───────────────────────────── nothing stays ─────────────────────────────


async def _traces(needles: set[str]) -> dict[str, set[str]]:
    """Table by table, which of `needles` some row still says."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.session import session_scope

    found: dict[str, set[str]] = {}
    async with session_scope(orgs="*") as session:
        for table in Base.metadata.sorted_tables:
            rows = (await session.execute(select(table))).all()
            said = " ".join(repr(tuple(row)) for row in rows)
            hit = {needle for needle in needles if needle in said}
            if hit:
                found[table.name] = hit
    return found


#: What keeps a trace after an erasure, and why it is not the customer's data.
_KEEPS = {
    "users": "a member's rows name this account: only one nothing names is taken",
    "audit_log": "sealed, entry to entry: not rewritten",
    "erased_projects": "the slug that is never given again",
}


@pytest.mark.parametrize("removed_first", [False, True], ids=["installed", "removed before"])
async def test_nothing_of_the_customer_is_left(
    client: AsyncClient, admin: str, store: FakeObjectStore, removed_first: bool
) -> None:
    from tranibor_api.db.models import (
        AppDevice,
        AppRequest,
        AppSignInCode,
        AppUpload,
        AuditLog,
        MailCursor,
        OrgConnector,
        PushSubscription,
        User,
        UserSession,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope

    scene, other = await _scene("acme"), await _scene("other")
    await _with_settings(scene, "mine")
    words = await _customer_work(scene, store, "mine")
    await _customer_work(other, store, "their")
    person = scene.user_id
    async with session_scope(orgs="*") as session:
        user_session = (
            await session.execute(select(UserSession).where(UserSession.user_id == person))
        ).scalar_one()
        session_id = user_session.id
        item_id = (
            await session.execute(select(WorkItem.id).where(WorkItem.project_id == scene.project_id))
        ).scalar_one()
    await _add(
        AppDevice(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            user_id=person,
            session_id=session_id,
            name="mine-phone",
        )
    )
    await _add(
        PushSubscription(
            user_id=person,
            session_id=session_id,
            installation_id=scene.installation_id,
            endpoint="https://push.example.net/mine-endpoint",
            endpoint_hash="mine-endpoint",
            host="push.example.net",
            p256dh="k",
            auth="a",
            device_name="mine-browser",
            kinds=[],
            confirmed_at=utcnow(),
        )
    )
    await _add(
        AppSignInCode(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            user_id=person,
            code_sha256="mine-code",
            expires_at=utcnow(),
        )
    )
    await _add(
        AppRequest(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            user_id=person,
            key="k1",
            digest="mine-request",
            answer={"title": "mine-card"},
        )
    )
    upload = f"orgs/{scene.org_id}/app-uploads/mine-upload"
    await store.put(upload, b"photo", "image/jpeg")
    await _add(
        AppUpload(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            user_id=person,
            name="mine-photo.jpg",
            type="image/jpeg",
            digest="sha256:0",
            bytes=5,
            storage_key=upload,
            expires_at=utcnow() + timedelta(days=1),
        )
    )
    mailbox = await _add(
        OrgConnector(org_id=scene.org_id, name="mine-mailbox", kind="mail", type="imap", config={})
    )
    await _add(
        MailCursor(
            org_id=scene.org_id, project_id=scene.project_id, trigger="mine-trigger", connector_id=mailbox
        )
    )
    asked = await _export(client)
    assert await _run() == 1
    theirs_asked = await _export(client, "other")
    assert await _run() == 1
    mine_keys = {k for k in store.objects if "mine" in k or asked["id"] in k or item_id in k}
    assert len(mine_keys) == 3, sorted(store.objects)
    # The journal names the installation and who joined it: what finds them once it is removed. These are
    # the two rows `installApp` and `joinApp` write.
    for actor, action, said in (
        (None, "app.install", {"project": "c-acme", "project_id": scene.project_id}),
        (person, "app.join", {"email": "acme@example.org", "role": "owner"}),
    ):
        await _add(
            AuditLog(
                actor_id=actor,
                org_id=scene.org_id,
                ts=utcnow(),
                action=action,
                target_type="app_installation",
                target_id=scene.installation_id,
                payload=said,
            )
        )

    if removed_first:
        removed = await client.delete(f"{APPS}/acme")
        assert removed.status_code == 204, removed.text
        left = {k for k in store.objects if k == upload or asked["id"] in k}
        assert not left, "removing the installation deletes its uploads and exports"
    await _on_the_project(scene)
    archived = await client.delete(f"/api/v1/projects/{scene.project_id}")
    assert archived.status_code == 204, archived.text
    erased = await client.post(f"/api/v1/projects/{scene.project_id}/erase", json={"confirm": "c-acme"})
    assert erased.status_code == 200, erased.text

    needles = set(words.values()) | {
        "mine-phone",
        "mine-endpoint",
        "mine-code",
        "mine-card",
        "mine-photo",
        "mine-trigger",
        "invited-mine",
        "acme@example.org",
        scene.installation_id,
        scene.project_id,
        person,
    }
    traces = {t: found for t, found in (await _traces(needles)).items() if t not in _KEEPS}
    assert not traces, traces
    assert not mine_keys & set(store.objects), sorted(store.objects)
    async with session_scope(orgs="*") as session:
        assert await session.get(User, person) is None
        assert await session.get(User, other.user_id) is not None
    kept = await _traces({"their-work_items", other.installation_id, "other@example.org"})
    assert {"work_items", "app_installations", "users"} <= set(kept)
    assert any(theirs_asked["id"] in k for k in store.objects)


async def test_a_person_who_is_somebody_else_here_keeps_their_account(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import AppGrant, User
    from tranibor_api.db.session import session_scope

    scene, other = await _scene("acme"), await _scene("other")
    async with session_scope(orgs="*") as session:
        session.add(
            AppGrant(
                org_id=scene.org_id,
                installation_id=other.installation_id,
                user_id=scene.user_id,
                role="member",
            )
        )
    await _on_the_project(scene)
    assert (await client.delete(f"/api/v1/projects/{scene.project_id}")).status_code == 204
    erased = await client.post(f"/api/v1/projects/{scene.project_id}/erase", json={"confirm": "c-acme"})
    assert erased.status_code == 200, erased.text
    async with session_scope(orgs="*") as session:
        assert await session.get(User, scene.user_id) is not None


#: Tables where a row seeded on the erased customer's side stays after the erasure, and why. A table added
#: tomorrow is not here: its row has to go, or somebody writes why it stays.
_OF_THE_ORGANISATION: dict[str, str] = {
    **dict.fromkeys(
        (
            "app_rollouts",
            "assistant_installations",
            "assistant_knowledge_bindings",
            "device_authorizations",
            "event_rules",
            "github_installations",
            "mcp_server_requests",
            "model_catalogue",
            "object_deletions",
            "org_egress_rules",
            "org_workflows",
            "outpost_enrolments",
            "outpost_instances",
            "outposts",
            "remote_credentials",
        ),
        "the organisation's own settings and machinery",
    ),
    **dict.fromkeys(
        (
            "assistant_reads",
            "chat_events",
            "connected_accounts",
            "delegations",
            "lent_accounts",
            "linked_accounts",
            "notice_channels",
            "passkey_challenges",
            "passkeys",
            "personal_notices",
            "task_events",
            "task_subscriptions",
            "usage_activity",
            "user_avatars",
        ),
        "a member's own",
    ),
    **dict.fromkeys(
        (
            "knowledge_bases",
            "knowledge_chunks",
            "knowledge_conflicts",
            "knowledge_distillation_parts",
            "knowledge_documents",
            "knowledge_grants",
            "knowledge_ocr_pages",
            "knowledge_seed_tombstones",
            "knowledge_sources",
            "knowledge_update_proposals",
        ),
        "the organisation's knowledge: the base seeded here is not the project's alone; one that is goes "
        "in test_nothing_of_the_customer_is_left",
    ),
    **dict.fromkeys(("artifact_heads", "tool_offers"), "a member's copy of their own discussion"),
    "users": "a member's rows name this account: only one nothing names is taken",
    "audit_log": "sealed, entry to entry: not rewritten",
    "cost_ledger": "the spend stays the organisation's (ADR 0313), without the project",
    "erased_projects": "the slug that is never given again",
    "org_secrets": "sealed values live in the secret store, a fake here: these rows were never its own",
    "webhook_deliveries": "a digest and a date, against a replay",
}


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_an_erasure_leaves_no_row_of_any_walled_table(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    """Seeded from the models: a table added tomorrow is seeded here and fails until somebody decides."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.models import Membership, Project, User
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import name_the_outpost, session_scope

    async with session_scope(orgs="*") as session:
        world = await seed(session, _walled(WALLS))
        project = await session.get(Project, world.project["mine"])
        assert project is not None
        project.status = "archived"
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        session.add(Membership(user_id=user.id, org_id=world.org, role="org_admin"))

    # Its `installation_id` is an assistant's installation, of the organisation, not a customer's.
    unseeded = _of_a_customer() - {table for table, _ in world.rows} - {"assistant_tool_bindings"}
    assert not unseeded, f"holds something of a project and is not tried here: {sorted(unseeded)}"

    erased = await client.post(
        f"/api/v1/projects/{world.project['mine']}/erase", json={"confirm": "customer-mine"}
    )
    assert erased.status_code == 200, erased.text

    async def count(session: Any, name: str, side: str) -> int:
        table = Base.metadata.tables[name]
        columns = list(table.primary_key.columns)
        found = 0
        for row in world.rows[name, side]:
            # An outpost's own rows are seen only by a session that names it.
            await name_the_outpost(session, row.get("outpost_id"))
            query = select(func.count()).select_from(table)
            found += int(await session.scalar(query.where(*(c == row[c.name] for c in columns))))
        return found

    left, lost = {}, {}
    async with session_scope(orgs="*") as session:
        for name, side in world.rows:
            found = await count(session, name, side)
            if side == "mine" and found and name not in _OF_THE_ORGANISATION:
                left[name] = found
            if side == "theirs" and found != len(world.rows[name, side]):
                lost[name] = found
    assert not lost, f"the other customer lost rows: {lost}"
    assert not left, f"rows of the erased customer stay: {left}"


async def test_a_discussion_that_read_restricted_knowledge_keeps_its_words(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_web import RESTRICTED_READ

    scene = await _scene("acme")
    await _add(
        AgentSessionRecord(
            org_id=scene.org_id,
            project_id=scene.project_id,
            app_installation_id=scene.installation_id,
            agent_slug="helper",
            agent_version=1,
            user_id="acme@example.org",
            expires_at=utcnow() + timedelta(days=1),
            context={RESTRICTED_READ: True},
            messages=[{"role": "assistant", "content": "KEPT-ANSWER"}],
        )
    )
    archive = await _taken_away(client)
    [talk] = _lines(archive, "conversations.jsonl")
    assert talk["content_withheld"] is True and "KEPT-ANSWER" not in _text(archive)


class _Keeps(FakeObjectStore):
    """Refuses every delete while `refusing`."""

    refusing = True

    async def delete(self, key: str) -> None:
        if self.refusing:
            raise ObjectStoreError("refused")
        await super().delete(key)


@pytest.mark.parametrize("gesture", ["remove", "erase"])
async def test_a_file_the_store_keeps_is_said_and_the_gesture_runs_again(
    client: AsyncClient, admin: str, store: FakeObjectStore, gesture: str
) -> None:
    from tranibor_api import object_store as module
    from tranibor_api.db.models import AppInstallation, AppUpload, Project
    from tranibor_api.db.session import session_scope

    keeping = module._store = _Keeps()
    scene = await _scene("acme")
    upload = f"orgs/{scene.org_id}/app-uploads/u"
    await keeping.put(upload, b"photo", "image/jpeg")
    await _add(
        AppUpload(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            user_id=scene.user_id,
            name="p.jpg",
            type="jpeg",
            digest="sha256:0",
            bytes=5,
            storage_key=upload,
            expires_at=utcnow() + timedelta(days=1),
        )
    )
    if gesture == "erase":
        await _on_the_project(scene)
        assert (await client.delete(f"/api/v1/projects/{scene.project_id}")).status_code == 204

    async def go() -> Any:
        if gesture == "remove":
            return await client.delete(f"{APPS}/acme")
        return await client.post(f"/api/v1/projects/{scene.project_id}/erase", json={"confirm": "c-acme"})

    refused = await go()
    assert refused.status_code == 502, refused.text
    assert "could not be deleted" in refused.json()["detail"]
    async with session_scope(orgs="*") as session:
        assert await session.get(AppInstallation, scene.installation_id) is not None
        assert await session.get(Project, scene.project_id) is not None
    assert upload in keeping.objects
    keeping.refusing = False
    done = await go()
    assert done.status_code in (200, 204), done.text
    assert upload not in keeping.objects


async def test_a_phone_whose_session_ended_is_not_listed(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import AppDevice, UserSession
    from tranibor_api.db.session import session_scope

    scene = await _scene("acme")
    async with session_scope(orgs="*") as session:
        mine = (
            await session.execute(select(UserSession).where(UserSession.user_id == scene.user_id))
        ).scalar_one()
    await _add(
        AppDevice(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            user_id=scene.user_id,
            session_id=mine.id,
            name="phone",
        )
    )

    async def listed() -> bool:
        got = await client.get(f"{APPS}/acme/people")
        assert got.status_code == 200, got.text
        [person] = got.json()["people"]
        return bool(person["phone"])

    assert await listed()
    await _set(UserSession, mine.id, revoked_at=utcnow())
    assert not await listed()
