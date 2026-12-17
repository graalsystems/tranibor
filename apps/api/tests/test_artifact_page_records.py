# SPDX-License-Identifier: Apache-2.0
"""What the console's relay is told of a page it frames (S97-09d, ADR 0314 §4): the address of a person's
page says whether the console answers the page's request for a channel to its records, the collections THAT
revision declares (the only ones relayed), and what the reader writes, which the page reads as
`can('write')`.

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


def records_of(answer: Any) -> dict[str, Any]:
    assert answer.status_code == 200, answer.text
    said: dict[str, Any] = answer.json()["records"]
    return said


async def test_the_owner_is_told_the_collections_of_the_revision_and_writes_them(
    people: Enter, page_store: FakeObjectStore
) -> None:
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
