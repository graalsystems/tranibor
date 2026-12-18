# SPDX-License-Identifier: Apache-2.0
"""Who writes an artifact's records: the `editor` role (S97-09c, ADR 0314 §3, which amends ADR 0295 §7).

A viewer reads the shared records and reads and writes its own private ones; an editor also writes the shared
ones; the owner is an editor. The API refuses a write the role does not allow, whatever the page asks. The
matrix below is played by all three, through the routes, on the shared and the private collection, for read,
write and delete; then the role is changed by sharing again, and the change is audited.

The whole module runs a second time on PostgreSQL (`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`), where the table's
policies refuse the same writes (`test_artifact_records_postgres.py`).
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore

from . import test_artifact_records as records
from .test_artifact_records import _board, _ids, _put, _records
from .test_person_artifacts_sharing import OTHER, OWNER, READER, Enter, _audited, _share, _user_id

#: The fixtures of the suites this one builds on, as they are there.
enter = records.enter
store = records.store
fresh_windows = records.fresh_windows

#: Who plays the matrix: the owner, a reader shared with as an editor, a reader shared with as a viewer.
ROLES = ("owner", "editor", "viewer")


async def _scene(enter: Enter, store: FakeObjectStore) -> tuple[dict[str, AsyncClient], str]:
    """The owner's page, shared with READER as an editor and with OTHER as a viewer; a shared record `s0`
    and a private record `mine` of each of the three."""
    people = {
        "owner": await enter(OWNER, org_role="contributor"),
        "editor": await enter(READER, org_role="viewer"),
        "viewer": await enter(OTHER, org_role="viewer"),
    }
    head = await _board(store)
    for role, email in (("editor", READER), ("viewer", OTHER)):
        shared = await _share(people["owner"], head, subject=await _user_id(email), role=role)
        assert shared.status_code == 201, shared.text
    assert (await _put(people["owner"], head, "steps", "s0", {"label": "Book the room"})).status_code == 201
    for role, person in people.items():
        written = await _put(person, head, "notes", "mine", {"text": f"{role}'s own note"})
        assert written.status_code == 201, written.text
    return people, head


async def test_the_owner_lists_each_grant_under_its_role(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    people, head = await _scene(enter, store)
    listed = await people["owner"].get(f"{records.API}/artifacts/{head}/grants")
    assert listed.status_code == 200, listed.text
    roles = {grant["subject"]: grant["role"] for grant in listed.json()["grants"]}
    assert roles == {await _user_id(READER): "editor", await _user_id(OTHER): "viewer"}


@pytest.mark.parametrize("role", ROLES)
async def test_everyone_reads_the_shared_records_and_only_their_own_private_ones(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, role: str
) -> None:
    people, head = await _scene(enter, store)
    person = people[role]
    assert await _ids(person, head, "steps") == ["s0"]
    listed = await person.get(_records(head, "notes"))
    assert [item["data"]["text"] for item in listed.json()["items"]] == [f"{role}'s own note"]
    told = (await person.get(_records(head, "steps"))).json()
    assert (told["role"], told["writes_shared"]) == (role, role != "viewer")


@pytest.mark.parametrize(("role", "allowed"), [("owner", True), ("editor", True), ("viewer", False)])
async def test_only_the_owner_and_an_editor_write_and_delete_the_shared_records(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, role: str, allowed: bool
) -> None:
    people, head = await _scene(enter, store)
    person = people[role]
    created = await _put(person, head, "steps", f"by-{role}", {"label": "Order the chairs"})
    changed = await _put(person, head, "steps", "s0", {"label": "Book the hall"}, version=1)
    deleted = await person.delete(_records(head, "steps", "s0"), params={"version": 2 if allowed else 1})
    if allowed:
        assert (created.status_code, changed.status_code, deleted.status_code) == (201, 200, 204)
        assert await _ids(people["viewer"], head, "steps") == [f"by-{role}"]
        return
    for refused in (created, changed, deleted):
        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "read_only"
        assert "its owner may make you an editor" in refused.json()["detail"]
    # Nothing moved: the record is as the owner wrote it, at its first version.
    (kept,) = (await people["owner"].get(_records(head, "steps"))).json()["items"]
    assert (kept["id"], kept["version"], kept["data"]) == ("s0", 1, {"label": "Book the room"})


@pytest.mark.parametrize("role", ROLES)
async def test_everyone_writes_and_deletes_their_own_private_records_and_never_reaches_another_s(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, role: str
) -> None:
    people, head = await _scene(enter, store)
    person = people[role]
    changed = await _put(person, head, "notes", "mine", {"text": "changed"}, version=1)
    assert changed.status_code == 200, changed.text
    others = [other for other in ROLES if other != role]
    # Another's private record of the same id is not there to read, change or delete: `mine` is each one's.
    read = await person.get(_records(head, "notes", "mine"))
    assert read.json()["data"] == {"text": "changed"}
    assert (await person.delete(_records(head, "notes", "mine"), params={"version": 2})).status_code == 204
    assert (await person.get(_records(head, "notes", "mine"))).status_code == 404
    assert (await person.delete(_records(head, "notes", "mine"), params={"version": 1})).status_code == 404
    for other in others:
        kept = await people[other].get(_records(head, "notes", "mine"))
        assert kept.status_code == 200, kept.text
        assert kept.json()["data"] == {"text": f"{other}'s own note"}, "another reader's record never moved"


async def test_a_role_changes_by_sharing_again_and_the_change_is_audited(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    people, head = await _scene(enter, store)
    editor_id = await _user_id(READER)
    # A share asked again without a role leaves the role as it is.
    again = await _share(people["owner"], head, subject=editor_id)
    assert again.status_code == 200, again.text
    assert (await _put(people["editor"], head, "steps", "e1", {"label": "Chairs"})).status_code == 201
    # The owner makes the editor a viewer: their next shared write is refused, their private one is not.
    lowered = await _share(people["owner"], head, subject=editor_id, role="viewer")
    assert lowered.status_code == 200, lowered.text
    roles = {grant["subject"]: grant["role"] for grant in lowered.json()["grants"]}
    assert roles[editor_id] == "viewer"
    refused = await _put(people["editor"], head, "steps", "e2", {"label": "Tables"})
    assert refused.status_code == 403 and refused.json()["code"] == "read_only"
    assert (await _put(people["editor"], head, "notes", "n2", {"text": "still mine"})).status_code == 201
    # ... and an editor again.
    raised = await _share(people["owner"], head, subject=editor_id, role="editor")
    assert raised.status_code == 200, raised.text
    assert (await _put(people["editor"], head, "steps", "e2", {"label": "Tables"})).status_code == 201
    changes = [
        row.payload
        for row in await _audited()
        if row.action == "artifact.share" and "role_was" in row.payload
    ]
    assert [(change["role_was"], change["role"]) for change in changes] == [
        ("editor", "viewer"),
        ("viewer", "editor"),
    ]
    assert all(change["subject"] == editor_id for change in changes)


async def test_a_role_that_is_not_one_is_refused(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    await enter(READER, org_role="viewer")
    head = await _board(store)
    refused = await _share(owner, head, subject=await _user_id(READER), role="owner")
    assert refused.status_code == 422, refused.text
    listed = await owner.get(f"{records.API}/artifacts/{head}/grants")
    assert listed.json()["grants"] == []
