# SPDX-License-Identifier: Apache-2.0
"""An artifact with data keeps its own records, behind the reader's rights on its head (S97-09b, ADR 0314 §2,
§3, §5 and §9).

The owner writes a page that declares two collections, `steps` (shared) and `notes` (private), and shares it.
Through `/artifacts/{id}/records/{collection}[/{record}]`: the owner and a reader read the shared records;
each reads and writes only their own private ones; a reader writes no shared record; everyone else is answered
404, as for an artifact that does not exist. Each write is checked against the manifest of the caller's
revision, names the version it read, stays within the limits, and leaves an audit row that holds no data. A
record goes with its head, and a private one with its reader's membership. Records are written only where
the organisation turned `artifacts.records` on, and read and exported whatever it says (S97-09j): `_board`
turns it on, as its administrator does.

The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`); `test_artifact_records_postgres.py` proves the policies on their own.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

from . import test_person_artifacts_sharing as sharing
from .kits.artifact_records import records_turned
from .kits.person_artifacts import _rows, _write
from .test_person_artifacts_sharing import (
    OTHER,
    OWNER,
    READER,
    STRANGER,
    Enter,
    _another_organisation,
    _shared_with,
    _user_id,
)

#: The sharing suite's fixtures, as they are there: `store` is autouse, `enter` signs people in.
enter = sharing.enter
store = sharing.store

API = "/api/v1"
ORIGIN = "conv-records"
#: A word only the records hold: it must never appear in an audit row.
SECRET = "OKAPIMARMOSET"
STEPS: dict[str, Any] = {
    "name": "steps",
    "scope": "shared",
    "schema": {
        "type": "object",
        "properties": {"label": {"type": "string", "maxLength": 200}, "done": {"type": "boolean"}},
        "required": ["label"],
    },
}
NOTES: dict[str, Any] = {
    "name": "notes",
    "scope": "private",
    "schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
}


def _page(*collections: dict[str, Any], marker: str = "Board") -> bytes:
    manifest = json.dumps({"collections": list(collections)})
    return (
        f"<!doctype html><title>{marker}</title>"
        f'<script type="application/tranibor-records+json">{manifest}</script><main id="app"></main>'
    ).encode()


@pytest.fixture(autouse=True)
def fresh_windows() -> Iterator[None]:
    from tranibor_api.services import artifact_records

    artifact_records.WRITES._windows.clear()
    artifact_records._MANIFESTS.clear()
    yield
    artifact_records.WRITES._windows.clear()


async def _board(store: FakeObjectStore, *collections: dict[str, Any], marker: str = "Board") -> str:
    """The owner's page `board`, written as the assistant's tools write it, in an organisation that turned
    records on; its head's id."""
    await records_turned()
    head, _ = await _write(
        store,
        OWNER,
        ORIGIN,
        name="board",
        type_="html",
        data=_page(*(collections or (STEPS, NOTES)), marker=marker),
        layout="page",
    )
    return head


def _records(head: str, collection: str, record: str | None = None) -> str:
    return f"{API}/artifacts/{head}/records/{collection}" + (f"/{record}" if record else "")


async def _put(
    person: AsyncClient, head: str, collection: str, record: str, data: Any, version: int | None = None
):  # type: ignore[no-untyped-def]
    body: dict[str, Any] = {"data": data}
    if version is not None:
        body["version"] = version
    return await person.put(_records(head, collection, record), json=body)


async def _ids(person: AsyncClient, head: str, collection: str) -> list[str]:
    listed = await person.get(_records(head, collection))
    assert listed.status_code == 200, listed.text
    return [item["id"] for item in listed.json()["items"]]


async def _audited(*actions: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(AuditLog).where(AuditLog.action.in_(actions)).order_by(AuditLog.ts)
        )
        return list(found.scalars())


async def _scene(
    client: AsyncClient, enter: Enter, store: FakeObjectStore
) -> tuple[AsyncClient, AsyncClient, str]:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER, org_role="viewer")
    head = await _board(store)
    await _shared_with(owner, head, READER)
    return owner, reader, head


# ───────────────────────── who reads and who writes ─────────────────────────


async def test_the_owner_and_a_viewer_read_the_shared_records_and_each_only_their_own_private_ones(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner, reader, head = await _scene(client, enter, store)
    other = await enter(OTHER, org_role="viewer")
    await _shared_with(owner, head, OTHER)

    made = await _put(owner, head, "steps", "s1", {"label": "Book the room", "done": False})
    assert made.status_code == 201, made.text
    assert (made.json()["version"], made.json()["scope"], made.json()["matches"]) == (1, "shared", True)
    assert (await _put(owner, head, "notes", "n1", {"text": "owner's own"})).status_code == 201
    assert (await _put(reader, head, "notes", "n1", {"text": "reader's own"})).status_code == 201
    assert (await _put(other, head, "notes", "n2", {"text": "other's own"})).status_code == 201

    for person in (owner, reader, other):
        assert await _ids(person, head, "steps") == ["s1"]
    assert await _ids(owner, head, "notes") == ["n1"]
    assert await _ids(reader, head, "notes") == ["n1"]
    assert await _ids(other, head, "notes") == ["n2"]
    mine = (await reader.get(_records(head, "notes", "n1"))).json()
    assert mine["data"] == {"text": "reader's own"}, (
        "the same id in a private collection is each reader's own"
    )
    # Another reader's private record is not there for anyone else, the owner included.
    for person in (owner, reader):
        assert (await person.get(_records(head, "notes", "n2"))).status_code == 404
    listed = (await reader.get(_records(head, "steps"))).json()
    assert (listed["scope"], listed["role"], listed["writes_shared"]) == ("shared", "viewer", False)
    assert (await owner.get(_records(head, "steps"))).json()["role"] == "owner"


async def test_a_viewer_writes_no_shared_record_whatever_it_asks(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner, reader, head = await _scene(client, enter, store)
    assert (await _put(owner, head, "steps", "s1", {"label": "Book the room"})).status_code == 201

    refused = [
        await _put(reader, head, "steps", "s2", {"label": "Mine now"}),
        await _put(reader, head, "steps", "s1", {"label": "Changed"}, version=1),
        await reader.delete(_records(head, "steps", "s1"), params={"version": 1}),
    ]
    for answer in refused:
        assert (answer.status_code, answer.json()["code"]) == (403, "read_only"), answer.text
        assert "its owner may make you an editor" in answer.json()["detail"]
    assert await _ids(owner, head, "steps") == ["s1"]
    assert (await owner.get(_records(head, "steps", "s1"))).json()["data"] == {"label": "Book the room"}


async def test_whoever_does_not_read_the_artifact_is_answered_404_on_every_route(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner, _, head = await _scene(client, enter, store)
    assert (await _put(owner, head, "steps", "s1", {"label": f"Ask {SECRET}"})).status_code == 201
    await _another_organisation()
    outsiders = [
        await enter(OTHER, org_role="org_admin"),
        await enter(STRANGER, org_role="org_admin", org="acme"),
    ]
    for person in outsiders:
        for answer in (
            await person.get(_records(head, "steps")),
            await person.get(_records(head, "steps", "s1")),
            await _put(person, head, "steps", "s9", {"label": "x"}),
            await _put(person, head, "notes", "n9", {"text": "x"}),
            await person.delete(_records(head, "steps", "s1"), params={"version": 1}),
        ):
            assert answer.status_code == 404, answer.text
            assert SECRET not in answer.text and "code" not in answer.json(), "nothing tells it exists"
    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://test") as nobody:
        assert (await nobody.get(_records(head, "steps"))).status_code == 401
    assert await _ids(owner, head, "steps") == ["s1"]


# ───────────────────────── against the manifest ─────────────────────────


async def test_a_write_is_checked_against_the_callers_revision_and_a_record_that_no_longer_matches_is_kept(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner, reader, head = await _scene(client, enter, store)
    refused = await _put(owner, head, "steps", "s1", {"label": "x" * 201})
    assert (refused.status_code, refused.json()["code"]) == (422, "record_invalid")
    assert refused.json()["detail"] == "the record is refused: `label` is at most 200 characters"
    extra = await _put(owner, head, "steps", "s1", {"label": "ok", "colour": "red"})
    assert extra.json()["detail"] == 'the record is refused: `colour` is not a property of "steps"'
    unknown = await _put(owner, head, "tasks", "t1", {"label": "ok"})
    assert (unknown.status_code, unknown.json()["code"]) == (404, "unknown_collection")
    bad_id = await _put(owner, head, "steps", "not an id!", {"label": "ok"})
    assert (bad_id.status_code, bad_id.json()["code"]) == (422, "record_id")
    assert (await _put(owner, head, "steps", "s1", {"label": "Book the room"})).status_code == 201

    # The owner writes a version 2 whose `steps` requires `done`, and renames `notes`: the owner's revision is
    # the latest, the reader's the published one, version 1.
    changed = json.loads(json.dumps(STEPS))
    changed["schema"]["required"] = ["label", "done"]
    await _board(store, changed, {**NOTES, "name": "journal"}, marker="Board 2")
    by_owner = (await owner.get(_records(head, "steps"))).json()["items"]
    assert [(item["id"], item["matches"]) for item in by_owner] == [("s1", False)], (
        "kept, shown as not matching"
    )
    by_reader = (await reader.get(_records(head, "steps"))).json()["items"]
    assert [(item["id"], item["matches"]) for item in by_reader] == [("s1", True)]
    # A collection the owner's revision no longer declares: answered to the owner, never written.
    assert (await _put(owner, head, "notes", "n1", {"text": "x"})).json()["code"] == "unknown_collection"
    assert (await _put(reader, head, "notes", "n1", {"text": "x"})).status_code == 201, "v1 declares it"
    gone = (await owner.get(_records(head, "notes"))).json()
    assert (gone["scope"], gone["items"]) == (None, []), "the reader's private record is still theirs alone"
    assert (await _put(owner, head, "journal", "j1", {"text": "x"})).status_code == 201
    assert (await reader.get(_records(head, "journal"))).json()["code"] == "unknown_collection"


async def test_a_page_without_records_declares_no_collection(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    head, _ = await _write(store, OWNER, ORIGIN, name="notes", content="# Notes\n")
    refused = await _put(owner, head, "steps", "s1", {"label": "x"})
    assert (refused.status_code, refused.json().get("code")) == (404, "unknown_collection"), refused.text
    # Its owner is answered what an earlier revision may have left: nothing, of no scope.
    listed = (await owner.get(_records(head, "steps"))).json()
    assert (listed["scope"], listed["items"]) == (None, [])


# ───────────────────────── the version ─────────────────────────


async def test_a_stale_write_or_delete_is_refused_with_the_current_version(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner, reader, head = await _scene(client, enter, store)
    assert (await _put(owner, head, "steps", "s1", {"label": "One"})).status_code == 201
    again = await _put(owner, head, "steps", "s1", {"label": "Created twice"})
    assert (again.status_code, again.json()["code"], again.json()["current_version"]) == (
        409,
        "stale_version",
        1,
    )
    moved = await _put(owner, head, "steps", "s1", {"label": "Two"}, version=1)
    assert (moved.status_code, moved.json()["version"]) == (200, 2)
    # A second writer who read version 1 is told the record moved, and changes nothing.
    stale = await _put(owner, head, "steps", "s1", {"label": "Lost update"}, version=1)
    assert (stale.status_code, stale.json()["code"], stale.json()["current_version"]) == (
        409,
        "stale_version",
        2,
    )
    assert "is at version 2 now: list it again, then write" in stale.json()["detail"]
    stale_delete = await owner.delete(_records(head, "steps", "s1"), params={"version": 1})
    assert (stale_delete.status_code, stale_delete.json()["current_version"]) == (409, 2)
    assert (await owner.get(_records(head, "steps", "s1"))).json()["data"] == {"label": "Two"}
    assert (await owner.delete(_records(head, "steps", "s1"), params={"version": 2})).status_code == 204
    gone = await _put(owner, head, "steps", "s1", {"label": "Three"}, version=2)
    assert (gone.status_code, gone.json()["current_version"]) == (409, None)
    # The reader's own private record moves the same way.
    assert (await _put(reader, head, "notes", "n1", {"text": "a"})).status_code == 201
    assert (await _put(reader, head, "notes", "n1", {"text": "b"}, version=1)).json()["version"] == 2
    assert (await reader.delete(_records(head, "notes", "n1"), params={"version": 2})).status_code == 204


# ───────────────────────── the limits ─────────────────────────


async def test_a_record_over_16_kib_is_refused_with_its_size(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.services import artifact_records

    assert artifact_records.MAX_RECORD_BYTES == 16 * 1024
    owner, _, head = await _scene(client, enter, store)
    fits = await _put(owner, head, "notes", "n1", {"text": "é" * 8000})
    assert fits.status_code == 201, fits.text
    refused = await _put(owner, head, "notes", "n2", {"text": "é" * 8200})
    assert (refused.status_code, refused.json()["code"]) == (413, "record_too_large")
    assert refused.json()["detail"] == "a record is at most 16 KiB, and this one is 16411 bytes"


async def test_a_collection_holds_5000_records_and_a_private_one_5000_per_reader(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactDataRecord, ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import artifact_records

    assert artifact_records.MAX_RECORDS == 5_000
    owner, reader, head = await _scene(client, enter, store)
    owner_id = await _user_id(OWNER)
    async with session_scope(orgs="*") as session:
        org_id = (await session.get_one(ArtifactHead, head)).org_id
        session.add_all(
            ArtifactDataRecord(
                org_id=org_id,
                head_id=head,
                collection=collection,
                scope=scope,
                owner_user_id=owner,
                record_id=f"r{index}",
                data=data,
                version=1,
                updated_by=owner_id,
            )
            for collection, scope, owner, data in (
                ("steps", "shared", None, {"label": "x"}),
                ("notes", "private", owner_id, {"text": "x"}),
            )
            for index in range(5_000)
        )
    full = await _put(owner, head, "steps", "one-more", {"label": "x"})
    assert (full.status_code, full.json()["code"]) == (409, "too_many_records")
    assert full.json()["detail"] == 'the collection "steps" holds 5000 records, its limit: delete one first'
    assert (await _put(reader, head, "steps", "r1", {"label": "x"}, version=1)).status_code == 403
    # A record that exists is still written; a private collection counts each reader's own.
    assert (await _put(owner, head, "steps", "r1", {"label": "y"}, version=1)).status_code == 200
    assert (await _put(owner, head, "notes", "one-more", {"text": "x"})).json()["code"] == "too_many_records"
    assert (await _put(reader, head, "notes", "one-more", {"text": "x"})).status_code == 201


async def test_sixty_writes_a_minute_per_reader_and_artifact(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.services import artifact_records

    assert artifact_records.WRITES_PER_MINUTE == 60
    owner, reader, head = await _scene(client, enter, store)
    for index in range(60):
        written = await _put(reader, head, "notes", f"n{index}", {"text": "x"})
        assert written.status_code == 201, (index, written.text)
    refused = await _put(reader, head, "notes", "n60", {"text": "x"})
    assert (refused.status_code, refused.json()["code"]) == (429, "too_many_writes")
    assert refused.json()["detail"].startswith(
        "you wrote this artifact's records 60 times in the last minute"
    )
    assert refused.json()["retry_after"] >= 1 and refused.headers.get("retry-after")
    deleted = await reader.delete(_records(head, "notes", "n0"), params={"version": 1})
    assert deleted.json()["code"] == "too_many_writes", "a delete is a write"
    # Reading is not counted, and the owner has a window of their own.
    assert len(await _ids(reader, head, "notes")) == 50
    assert (await _put(owner, head, "steps", "s1", {"label": "x"})).status_code == 201


# ───────────────────────── audited, never the data ─────────────────────────


async def test_each_write_and_delete_leaves_one_audit_row_that_holds_no_data(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner, reader, head = await _scene(client, enter, store)
    await _put(owner, head, "steps", "s1", {"label": f"Call {SECRET}"})
    await _put(owner, head, "steps", "s1", {"label": f"Call {SECRET} again"}, version=1)
    await _put(reader, head, "notes", "n1", {"text": SECRET})
    await reader.delete(_records(head, "notes", "n1"), params={"version": 1})
    await _put(reader, head, "steps", "s2", {"label": SECRET})  # refused: no row
    rows = await _audited("artifact.record.write", "artifact.record.delete")
    owner_id, reader_id = await _user_id(OWNER), await _user_id(READER)
    assert [
        (
            row.action,
            row.actor_id,
            row.target_id,
            row.payload["collection"],
            row.payload["record"],
            row.payload["version"],
        )
        for row in rows
    ] == [
        ("artifact.record.write", owner_id, head, "steps", "s1", 1),
        ("artifact.record.write", owner_id, head, "steps", "s1", 2),
        ("artifact.record.write", reader_id, head, "notes", "n1", 1),
        ("artifact.record.delete", reader_id, head, "notes", "n1", 1),
    ]
    assert [row.payload["created"] for row in rows[:3]] == [True, False, True]
    for row in rows:
        assert SECRET not in json.dumps(row.payload) and "data" not in row.payload
        assert set(row.payload) <= {"collection", "scope", "record", "version", "created"}


# ───────────────────────── erasure ─────────────────────────


async def test_a_membership_that_ends_takes_its_private_records_and_its_name_off_the_shared_ones(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactDataRecord

    owner, reader, head = await _scene(client, enter, store)
    other = await enter(OTHER, org_role="viewer")
    await _shared_with(owner, head, OTHER)
    assert (await _put(owner, head, "steps", "s1", {"label": "kept"})).status_code == 201
    assert (await _put(reader, head, "notes", "n1", {"text": "the reader's"})).status_code == 201
    assert (await _put(other, head, "notes", "n1", {"text": "the other's"})).status_code == 201
    reader_id, other_id = await _user_id(READER), await _user_id(OTHER)
    # The reader wrote the shared record last (as an editor will, S97-09c): made so here, by the platform.
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        shared = (
            await session.execute(select(ArtifactDataRecord).where(ArtifactDataRecord.record_id == "s1"))
        ).scalar_one()
        shared.updated_by = reader_id

    assert (await client.delete(f"{API}/orgs/northwind/members/{reader_id}")).status_code == 204
    rows = await _rows(ArtifactDataRecord)
    assert sorted((row.collection, row.record_id, row.owner_user_id) for row in rows) == [
        ("notes", "n1", other_id),
        ("steps", "s1", None),
    ]
    (kept,) = [row for row in rows if row.record_id == "s1"]
    assert kept.updated_by.startswith("former-reader:") and reader_id not in kept.updated_by
    assert (await other.get(_records(head, "notes", "n1"))).json()["data"] == {"text": "the other's"}


async def test_records_are_written_only_where_the_organisation_turned_them_on_and_read_whatever_it_says(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    """S97-09j (ADR 0314 §6, defence in depth): with `artifacts.records` off, the console hands a page no
    channel (S97-09e), and the routes refuse a write and a delete themselves, to the owner and to a reader,
    with 403 `records_off` and a sentence, whoever's client asks: nothing changes and nothing is audited.
    Listing a collection, reading a record and exporting stay open, so that the owner reads and takes away
    what was kept. Removed (the default) is off; on again, the records are written."""
    owner, reader, head = await _scene(client, enter, store)
    assert (await _put(owner, head, "steps", "s1", {"label": "kept"})).status_code == 201
    assert (await _put(reader, head, "notes", "n1", {"text": "the reader's"})).status_code == 201
    audited = len(await _audited("artifact.record.write", "artifact.record.delete"))

    for value in ("off", None):
        await records_turned(value)
        for person, collection, record in (
            (owner, "steps", "s1"),
            (owner, "steps", "s2"),
            (reader, "notes", "n1"),
        ):
            for refused in (
                await _put(person, head, collection, record, {"label": "x", "text": "x"}, version=1),
                await _put(person, head, collection, "new", {"label": "x", "text": "x"}),
                await person.delete(_records(head, collection, record), params={"version": 1}),
            ):
                assert refused.status_code == 403, refused.text
                body = refused.json()
                assert body["code"] == "records_off", body
                assert body["detail"].startswith("this organisation has not turned an artifact's records on")
        assert await _ids(owner, head, "steps") == ["s1"]
        assert (await owner.get(_records(head, "steps", "s1"))).json()["data"] == {"label": "kept"}
        assert (await reader.get(_records(head, "notes", "n1"))).json()["data"] == {"text": "the reader's"}
        exported = await owner.get(f"{API}/artifacts/{head}/record-exports/steps", params={"format": "csv"})
        assert exported.status_code == 200 and "kept" in exported.text, exported.text
    assert len(await _audited("artifact.record.write", "artifact.record.delete")) == audited
    # Someone who does not read the artifact is still answered 404 first: the setting says nothing of it.
    assert (
        await _put(await enter(STRANGER), head, "steps", "s1", {"label": "x"}, version=1)
    ).status_code == 404

    await records_turned("on")
    assert (await _put(owner, head, "steps", "s1", {"label": "changed"}, version=1)).status_code == 200
    assert (await reader.delete(_records(head, "notes", "n1"), params={"version": 1})).status_code == 204


async def test_the_records_go_with_their_head(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactDataRecord

    owner, reader, head = await _scene(client, enter, store)
    assert (await _put(owner, head, "steps", "s1", {"label": "x"})).status_code == 201
    assert (await _put(reader, head, "notes", "n1", {"text": "x"})).status_code == 201
    # Erasing a shared artifact is refused while it is shared (409 `shared`): unshare it first.
    grants = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    for grant in grants:
        assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant['id']}")).status_code == 204
    erased = await owner.delete(f"{API}/artifacts/{head}")
    assert erased.status_code == 204, erased.text
    assert await _rows(ArtifactDataRecord) == []
