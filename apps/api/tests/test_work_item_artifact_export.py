# SPDX-License-Identifier: Apache-2.0
"""A work item's Markdown output is exported to an Office file (S95-13, ADR 0295 §4).

`GET /work-items/{id}/artifacts/{ref}/export` lays a Markdown revision out as a docx, a pptx or an xlsx, or
serves `md`, its source. It is read under the rights of the revision's content (the project, and the mark of
a restricted work item), and the rest is a person's export: the digest checked again before anything is
rendered or taken from memory, one child process per export and none the second time, nothing stored.
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pytest
from docx import Document
from httpx import AsyncClient
from openpyxl import load_workbook
from pptx import Presentation
from tranibor_adapters.fakes import FakeObjectStore

from .kits.artifacts import _run, _work_item
from .test_knowledge_rights import _as, _checkout
from .test_restricted_outputs import MEMBER, READER, STRANGER, _marked

REPORT = (
    "# Quarterly review\n\nRevenue grew on the ZEBRAQUOKKA line.\n\n"
    "# Figures\n\n| Year | Revenue |\n|---|---|\n| 2025 | 12 |\n| 2026 | 19 |\n"
)
WORDS = "# Words\n\nOnly words, no table.\n"
MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
OPENED = {"docx": Document, "pptx": Presentation, "xlsx": load_workbook}
SANDBOX = "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'"
OUTSIDER = "outsider@northwind.dev"


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


@pytest.fixture
def children(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The child processes started to lay a file out, by format."""
    from tranibor_api.services import artifact_exports

    started: list[str] = []
    real = artifact_exports.render_in_child

    async def counted(markdown: str, extension: str, **how: Any) -> bytes:
        started.append(extension)
        return await real(markdown, extension, **how)

    monkeypatch.setattr(artifact_exports, "render_in_child", counted)
    return started


async def _stored(item_id: str, store: FakeObjectStore, run_id: str, name: str, text: str) -> str:
    """A Markdown file the run wrote, kept in the object store: its key there."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import store_file

    async with session_scope() as session:
        work_item = await session.get(WorkItem, item_id)
        run = await session.get(Run, run_id)
        assert work_item is not None and run is not None
        owner = await session.get(Project, work_item.project_id)
        assert owner is not None
        row = await store_file(
            session,
            store,
            org_id=owner.org_id,
            item=work_item,
            run=run,
            name=name,
            type_="markdown",
            data=text.encode(),
        )
        assert isinstance(row.storage_key, str)
        return row.storage_key


async def _reported(
    client: AsyncClient, project: dict[str, Any], outputs: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """A work item whose run answered with these inline outputs, and where its artifacts are read."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import record_inline_outputs

    item = await _work_item(client, project)
    await _run(item, project, "run-write", "write")
    async with session_scope() as session:
        work_item = await session.get(WorkItem, item["id"])
        run = await session.get(Run, "run-write")
        owner = await session.get(Project, project["id"])
        assert work_item is not None and run is not None and owner is not None
        recorded = await record_inline_outputs(
            session, org_id=owner.org_id, item=work_item, run=run, outputs=outputs
        )
        assert len(recorded) == len(outputs)
    return item, f"/api/v1/work-items/{item['id']}/artifacts"


async def test_a_markdown_output_is_exported_to_the_three_formats_once_each_and_never_stored(
    client: AsyncClient, project: dict[str, Any], store: FakeObjectStore, children: list[str]
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.services import artifact_exports

    from .kits.discussion_files import rows

    _, artifacts = await _reported(client, project, {"report": REPORT})
    address = f"{artifacts}/report/export"
    listed = (await client.get(artifacts)).json()["items"]
    assert [(a["name"], a["type"]) for a in listed] == [("report", "markdown")]

    # A member of the project, not an administrator of the organisation: the project's rights are enough.
    async with _as(client, "member@northwind.dev", **MEMBER) as member:
        for format_ in ("docx", "pptx", "xlsx"):
            before = list(children)
            first = await member.get(address, params={"format": format_})
            assert first.status_code == 200, first.text
            assert first.headers["content-type"] == MEDIA[format_]
            assert first.headers["content-disposition"] == f"attachment; filename*=UTF-8''report.{format_}"
            assert first.headers["x-content-type-options"] == "nosniff"
            assert first.headers["content-security-policy"] == SANDBOX
            assert first.content[:4] == b"PK\x03\x04", "an OOXML file is a ZIP archive"
            OPENED[format_](io.BytesIO(first.content))
            assert children == [*before, f".{format_}"], "laid out in one child process"
            # The second identical export starts no process: the same bytes, from this process's memory.
            second = await member.get(address, params={"format": format_})
            assert second.status_code == 200 and second.content == first.content
            assert children == [*before, f".{format_}"], (format_, children)
        assert children == [".docx", ".pptx", ".xlsx"] and len(artifact_exports.CACHE) == 3

        # What was laid out is the revision's content.
        deck = await member.get(address, params={"format": "pptx"})
        slides = list(Presentation(io.BytesIO(deck.content)).slides)
        assert [s.shapes.title.text_frame.text for s in slides] == ["Quarterly review", "Figures"]

        # A work item's output has no layout: without `format` it is a document, the one already in memory.
        by_default = await member.get(address)
        assert by_default.headers["content-type"] == MEDIA["docx"] and children[3:] == []
        # A given revision is asked for as the content route names it.
        assert (await member.get(f"{artifacts}/report@1/export")).content == by_default.content
        assert children[3:] == [], "the same revision, the same export"

        # `md` is the source itself: no process, no entry.
        source = await member.get(address, params={"format": "md"})
        assert source.text == REPORT and source.headers["content-type"] == "text/markdown; charset=utf-8"
        assert source.headers["content-disposition"] == "attachment; filename*=UTF-8''report.md"
        assert children[3:] == [] and len(artifact_exports.CACHE) == 3

    # Forgotten by the process, it is rendered again: the cache is the only place an export ever was.
    artifact_exports.CACHE.clear()
    assert (await client.get(address)).content[:2] == b"PK"
    assert children == [".docx", ".pptx", ".xlsx", ".docx"]
    (revision,) = await rows(ArtifactRecord)
    assert (revision.name, revision.type, revision.storage_key) == ("report", "markdown", None)
    assert store.objects == {} and store.puts == 0


async def test_an_export_is_read_under_the_rights_of_the_content_even_from_memory(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore, children: list[str]
) -> None:
    item = await _marked(client, project)
    await _stored(item["id"], store, item["run"], "notes", REPORT)
    artifacts = f"/api/v1/work-items/{item['id']}/artifacts"
    content, address = f"{artifacts}/notes/content", f"{artifacts}/notes/export"

    # Who reads the restricted base reads the content, and its export: in memory from here on.
    async with _as(client, READER, **MEMBER) as reader:
        assert (await reader.get(content)).status_code == 200
        for format_ in ("docx", "pptx", "xlsx"):
            assert (await reader.get(address, params={"format": format_})).status_code == 200, format_
    started = list(children)
    assert started == [".docx", ".pptx", ".xlsx"]

    # A member of the project who does not read the base: the work item's content does not exist for them.
    async with _as(client, STRANGER, **MEMBER) as stranger:
        assert (await stranger.get(content)).status_code == 404
        for format_ in ("docx", "pptx", "xlsx", "md"):
            refused = await stranger.get(address, params={"format": format_})
            assert refused.status_code == 404, (format_, refused.status_code)
            assert not refused.content.startswith(b"PK") and "ZEBRAQUOKKA" not in refused.text

    # A work item nothing restricts, and a person of the organisation who works in another project: the
    # content route refuses them for the project's rights, and so does the export, in memory or not.
    await _checkout(client)
    plain = await _work_item(client, project)
    await _run(plain, project, "run-open", "write")
    await _stored(plain["id"], store, "run-open", "notes", REPORT)
    elsewhere = f"/api/v1/work-items/{plain['id']}/artifacts/notes"
    assert (await client.get(f"{elsewhere}/export")).status_code == 200
    assert children == started, "the same content under the same name: the export the reader was served"
    async with _as(client, OUTSIDER, projects={"checkout-web": "contributor"}) as outsider:
        assert (await outsider.get(f"{elsewhere}/content")).status_code == 403
        for format_ in ("docx", "pptx", "xlsx", "md"):
            refused = await outsider.get(f"{elsewhere}/export", params={"format": format_})
            assert refused.status_code == 403, (format_, refused.status_code)
            assert not refused.content.startswith(b"PK") and "ZEBRAQUOKKA" not in refused.text
        # And the marked one does not exist for them either.
        assert (await outsider.get(content)).status_code == (await outsider.get(address)).status_code == 404

    # Nobody signed in at all.
    client.cookies.clear()
    assert (await client.get(content)).status_code == (await client.get(address)).status_code == 401
    assert children == started, "refused before anything is rendered or read from memory"


async def _stored_deck(
    item: dict[str, Any], project: dict[str, Any], store: FakeObjectStore, run_id: str
) -> None:
    """A file the run wrote beside its Markdown: a deck, which has no source to lay out."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import store_file

    async with session_scope() as session:
        work_item = await session.get(WorkItem, item["id"])
        run = await session.get(Run, run_id)
        owner = await session.get(Project, project["id"])
        assert work_item is not None and run is not None and owner is not None
        await store_file(
            session,
            store,
            org_id=owner.org_id,
            item=work_item,
            run=run,
            name="deck",
            type_="pptx",
            data=b"PK\x03\x04" + b"slides" * 50,
        )


async def test_only_a_markdown_output_is_exported_and_a_refusal_is_a_sentence(
    client: AsyncClient, project: dict[str, Any], store: FakeObjectStore, children: list[str]
) -> None:
    item, artifacts = await _reported(client, project, {"words": WORDS, "facts": {"total": 3}})
    await _stored_deck(item, project, store, "run-write")

    # A file the agent wrote and a JSON value are downloaded as they are: they have no source to lay out.
    for name, type_ in (("deck", "pptx"), ("facts", "json")):
        for format_ in ("docx", "pptx", "xlsx", "md"):
            refused = await client.get(f"{artifacts}/{name}/export", params={"format": format_})
            assert refused.status_code == 422, (name, format_, refused.text)
            assert "markdown" in refused.json()["detail"] and f"`{type_}`" in refused.json()["detail"]
    assert children == []

    assert (await client.get(f"{artifacts}/words/export", params={"format": "pdf"})).status_code == 422
    assert (await client.get(f"{artifacts}/nothing/export")).status_code == 404
    assert (await client.get(f"{artifacts}/words@7/export")).status_code == 404
    assert (await client.get("/api/v1/work-items/nothing/artifacts/words/export")).status_code == 404
    assert children == []
    # A document without a table has no workbook: a sentence, not a broken file.
    no_table = await client.get(f"{artifacts}/words/export", params={"format": "xlsx"})
    assert no_table.status_code == 422 and "table" in no_table.json()["detail"], no_table.text


async def test_content_altered_in_the_store_is_refused_before_it_is_rendered_or_served_from_memory(
    client: AsyncClient, project: dict[str, Any], store: FakeObjectStore, children: list[str]
) -> None:
    item, artifacts = await _reported(client, project, {"words": WORDS})
    key = await _stored(item["id"], store, "run-write", "notes.md", REPORT)
    address = f"{artifacts}/notes.md/export"

    # The file's own extension is not kept under the format's: `notes.md` is exported as `notes.docx`.
    served = await client.get(address)
    assert served.status_code == 200, served.text
    assert served.headers["content-disposition"] == "attachment; filename*=UTF-8''notes.docx"
    assert children == [".docx"]

    store.tamper(key, REPORT.encode() + b"\n\nPELICANWALRUS\n")
    assert (await client.get(f"{artifacts}/notes.md/content")).status_code == 409
    # The export of the recorded digest is still in this process's memory: it is not served, the content
    # that would be its source no longer is what was recorded. Another format is not rendered either.
    for format_ in ("docx", "pptx", "xlsx", "md"):
        refused = await client.get(address, params={"format": format_})
        assert refused.status_code == 409, (format_, refused.status_code)
        assert "no longer matches its digest" in refused.text
        assert not refused.content.startswith(b"PK") and "PELICANWALRUS" not in refused.text
    assert children == [".docx"], "nothing was rendered from the altered content"
