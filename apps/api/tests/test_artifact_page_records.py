# SPDX-License-Identifier: Apache-2.0
"""What the console's relay is told of a page it frames (S97-09d, ADR 0314 §4): the address of a person's
page says whether the console answers the page's request for a channel to its records, the collections THAT
revision declares (the only ones relayed), and what the reader writes, which the page reads as
`can('write')`.

S97-09e (ADR 0314 §6) closes the channel twice: the organisation's `artifacts.records` is `off` until its
administrator turns it on (`state: off`), and a reader other than the owner is refused a revision its owner
never opened as a page (`state: owner_not_opened`); the owner's opening is recorded per revision, server
side, in `artifact_page_openings`. A revision that does not run (tainted, restricted) is refused before any
of this, and its opening is never recorded.

The relay itself, the library and the hostile pages are the browsers': `apps/web/tests/records-relay.test.tsx`
and `apps/web/e2e-pages/records-page.spec.ts`.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore

from .kits.artifact_pages import (
    CLEAN,
    ORIGIN,
    OWNER,
    PAGE,
    READER,
    Enter,
    a_page,
    a_runs_output,
    ask,
    ask_item,
    pages_run,
)
from .kits.artifacts import _work_item
from .kits.person_artifacts import _write
from .test_artifact_pages import _of
from .test_person_artifacts_sharing import _shared_with

pytestmark = pytest.mark.usefixtures("content_host")

EDITOR = "editor@northwind.dev"
STEPS: dict[str, Any] = {
    "name": "steps",
    "scope": "shared",
    "schema": {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"]},
}
NOTES: dict[str, Any] = {
    "name": "notes",
    "scope": "private",
    "schema": {"type": "object", "properties": {"text": {"type": "string"}}},
}


def board(*collections: dict[str, Any]) -> bytes:
    """A page that declares `collections`, as Ask writes one."""
    manifest = json.dumps({"collections": list(collections)})
    return (
        "<!doctype html><title>Board</title>"
        f'<script type="application/tranibor-records+json">{manifest}</script><p>MARMOTFALCON</p>'
    ).encode()


async def records_run(value: object = "on") -> None:
    """The organisation's `artifacts.records`, as stored; `None` removes it (the default, `off`)."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        settings = {k: v for k, v in (organisation.settings or {}).items() if k != "artifacts.records"}
        organisation.settings = settings if value is None else {**settings, "artifacts.records": value}


async def openings() -> list[tuple[str, int]]:
    """The revisions their owner opened, as (head, version)."""
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactPageOpening, ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(ArtifactRecord.head_id, ArtifactRecord.version)
            .join(ArtifactPageOpening, ArtifactPageOpening.revision_id == ArtifactRecord.id)
            .order_by(ArtifactRecord.version)
        )
        return [(str(head), int(version)) for head, version in rows.all()]


def records_of(answer: Any) -> dict[str, Any]:
    assert answer.status_code == 200, answer.text
    said: dict[str, Any] = answer.json()["records"]
    return said


async def test_the_owner_is_told_the_collections_of_the_revision_and_writes_them(
    people: Enter, page_store: FakeObjectStore
) -> None:
    await records_run()
    owner = await people(OWNER)
    head = await a_page(page_store, data=board(STEPS, NOTES))
    assert records_of(await ask(owner, head)) == {
        "state": "open",
        "collections": [{"name": "steps", "scope": "shared"}, {"name": "notes", "scope": "private"}],
        "role": "owner",
        "writes_shared": True,
    }


async def test_a_page_without_a_manifest_reaches_no_records(
    people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    head = await a_page(page_store, data=PAGE)
    assert records_of(await ask(owner, head)) == {
        "state": "none",
        "collections": [],
        "role": "owner",
        "writes_shared": True,
    }


async def test_a_viewer_and_an_editor_are_told_what_they_write(
    people: Enter, page_store: FakeObjectStore
) -> None:
    owner, viewer, editor = await people(OWNER), await people(READER), await people(EDITOR)
    head = await a_page(page_store, data=board(STEPS))
    await records_run()
    records_of(await ask(owner, head))
    await _shared_with(owner, head, READER)
    await _shared_with(owner, head, EDITOR, role="editor")
    seen = {name: records_of(await ask(person, head)) for name, person in (("v", viewer), ("e", editor))}
    assert {name: (said["role"], said["writes_shared"]) for name, said in seen.items()} == {
        "v": ("viewer", False),
        "e": ("editor", True),
    }
    assert seen["v"]["collections"] == seen["e"]["collections"] == [{"name": "steps", "scope": "shared"}]


async def test_the_collections_are_those_of_the_version_in_the_frame(
    people: Enter, page_store: FakeObjectStore
) -> None:
    await records_run()
    owner = await people(OWNER)
    head = await a_page(page_store, data=board(STEPS))
    _, version = await _write(
        page_store, OWNER, ORIGIN, "sales", type_="html", data=board(NOTES), provenance=CLEAN
    )
    assert version == 2
    names = [[each["name"] for each in records_of(await ask(owner, head, n))["collections"]] for n in (1, 2)]
    assert names == [["steps"], ["notes"]]


async def test_a_page_that_does_not_run_is_told_nothing_of_its_records(
    people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    head = await a_page(page_store, data=board(STEPS), provenance={**CLEAN, "tainted": True})
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (403, "tainted")
    assert "records" not in refused.json()


async def test_a_runs_output_never_reaches_records(
    client: AsyncClient, admin: str, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    item = await _work_item(client, project)
    await pages_run("all")
    await a_runs_output(page_store, project, item, data=board(STEPS))
    answer = await ask_item(client, item["id"])
    assert answer.status_code == 200, answer.text
    assert answer.json().get("records") is None


async def test_records_are_off_until_the_organisation_turns_them_on(
    people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    head = await a_page(page_store, data=board(STEPS))
    for stored in (None, "off", "ON", True, "all"):
        await records_run(stored)
        said = records_of(await ask(owner, head))
        assert (said["state"], said["collections"]) == ("off", []), stored
    await records_run("on")
    assert records_of(await ask(owner, head))["state"] == "open"
    await records_run("off")
    assert records_of(await ask(owner, head))["state"] == "off", "turning it off closes the next address"


async def test_a_reader_waits_until_the_owner_opened_that_revision(
    people: Enter, page_store: FakeObjectStore
) -> None:
    await records_run()
    owner, viewer = await people(OWNER), await people(READER)
    head = await a_page(page_store, data=board(STEPS))
    await _shared_with(owner, head, READER)
    before = records_of(await ask(viewer, head))
    assert (before["state"], before["collections"], before["role"]) == ("owner_not_opened", [], "viewer")
    assert await openings() == [], "a reader's request records nothing"
    assert records_of(await ask(owner, head))["state"] == "open"
    assert records_of(await ask(owner, head))["state"] == "open", "opening twice records once"
    assert await openings() == [(head, 1)]
    after = records_of(await ask(viewer, head))
    assert (after["state"], after["collections"]) == ("open", [{"name": "steps", "scope": "shared"}])

    _, version = await _write(
        page_store, OWNER, ORIGIN, "sales", type_="html", data=board(STEPS, NOTES), provenance=CLEAN
    )
    published = await owner.post(f"/api/v1/artifacts/{head}/publish", json={"version": version})
    assert published.status_code == 200, published.text
    newer = records_of(await ask(viewer, head, version))
    assert newer["state"] == "owner_not_opened", "new code waits for its owner again"
    assert records_of(await ask(owner, head, version))["state"] == "open"
    assert records_of(await ask(viewer, head, version))["state"] == "open"
    assert await openings() == [(head, 1), (head, 2)]


async def test_an_editor_waits_for_the_owner_too(people: Enter, page_store: FakeObjectStore) -> None:
    await records_run()
    owner, editor = await people(OWNER), await people(EDITOR)
    head = await a_page(page_store, data=board(STEPS))
    await _shared_with(owner, head, EDITOR, role="editor")
    assert records_of(await ask(editor, head))["state"] == "owner_not_opened"
    await ask(owner, head)
    assert records_of(await ask(editor, head))["state"] == "open"


async def test_the_owners_opening_counts_while_records_are_off(
    people: Enter, page_store: FakeObjectStore
) -> None:
    owner, viewer = await people(OWNER), await people(READER)
    head = await a_page(page_store, data=board(STEPS))
    await _shared_with(owner, head, READER)
    assert records_of(await ask(owner, head))["state"] == "off"
    assert await openings() == [(head, 1)], "the owner saw it run, records or not"
    await records_run()
    assert records_of(await ask(viewer, head))["state"] == "open"


async def test_a_page_without_records_records_no_opening(people: Enter, page_store: FakeObjectStore) -> None:
    await records_run()
    owner = await people(OWNER)
    head = await a_page(page_store, data=PAGE)
    assert records_of(await ask(owner, head))["state"] == "none"
    assert await openings() == []


@pytest.mark.parametrize(
    ("change", "code"),
    [({"provenance": {**CLEAN, "tainted": True}}, "tainted"), ({"restricted": True}, "restricted")],
)
async def test_a_revision_that_does_not_run_is_never_opened_even_after_its_owner_saw_it(
    people: Enter, page_store: FakeObjectStore, change: dict[str, Any], code: str
) -> None:
    await records_run()
    owner, viewer = await people(OWNER), await people(READER)
    head = await a_page(page_store, data=board(STEPS))
    await _shared_with(owner, head, READER)
    assert records_of(await ask(owner, head))["state"] == "open"
    await _of(head, **change)
    for person in (owner, viewer):
        refused = await ask(person, head)
        assert refused.status_code == 403 and refused.json()["code"] == code, refused.text
        assert "records" not in refused.json()


async def test_a_tainted_revision_records_no_opening(people: Enter, page_store: FakeObjectStore) -> None:
    await records_run()
    owner = await people(OWNER)
    head = await a_page(page_store, data=board(STEPS), provenance={**CLEAN, "tainted": True})
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (403, "tainted")
    assert await openings() == [], "a revision that never ran was never opened"
