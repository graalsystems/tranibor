# SPDX-License-Identifier: Apache-2.0
"""Originals in the object store (ADR 0365): where they are written, read and deleted, and the move."""

from __future__ import annotations

import base64
import hashlib
import io
from datetime import UTC, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from tranibor_adapters.fakes.storage import FakeObjectStore
from tranibor_core import utcnow

from . import knowledge_fixtures as fx
from .kits.conversations import ME, _open
from .kits.knowledge import BASE, converted, create_base, upload
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

TEXT = b"# Zoning\n\nEvery zone has a firewall.\n"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWmjHgAAAABJRU5ErkJggg=="
)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch, client: AsyncClient) -> Any:
    """The object store in memory, and the setting on."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.object_store import use_object_store

    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_ORIGINALS_IN_OBJECT_STORE", "true")
    reset_settings_cache()
    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)
    reset_settings_cache()


def _turn(monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_ORIGINALS_IN_OBJECT_STORE", "true" if on else "false")
    reset_settings_cache()


async def _scope() -> Any:
    from tranibor_api.db.session import session_scope

    return session_scope(orgs="*")


async def _row(document_id: str) -> Any:
    from tranibor_api.db.models import KnowledgeDocument as D

    async with await _scope() as session:
        return (
            await session.execute(
                select(D.org_id, D.content, D.object_key, D.content_sha256, D.status, D.error).where(
                    D.id == document_id
                )
            )
        ).first()


async def _entries() -> list[Any]:
    from tranibor_api.db.models.object_deletions import ObjectDeletion

    async with await _scope() as session:
        return list((await session.execute(select(ObjectDeletion))).scalars())


async def _sweep(*, later: bool = False) -> int:
    """One pass; `later` first makes what waits for its grace period due."""
    from tranibor_api.db.models.object_deletions import ObjectDeletion
    from tranibor_api.knowledge.originals_move import sweep

    if later:
        async with await _scope() as session:
            await session.execute(update(ObjectDeletion).values(not_before=utcnow() - timedelta(seconds=1)))
    return await sweep()


async def _document(client: AsyncClient, name: str = "zoning.md", data: bytes = TEXT) -> dict[str, Any]:
    await create_base(client)
    return await converted(client, name, data)


async def test_without_the_setting_the_row_keeps_the_bytes(client: AsyncClient, admin: str) -> None:
    from tranibor_api.object_store import object_store, use_object_store

    use_object_store(None)
    document = await _document(client)
    row = await _row(document["id"])
    assert bytes(row.content) == TEXT and row.object_key is None and row.content_sha256 is None
    assert object_store().puts == 0  # type: ignore[attr-defined]


async def test_an_upload_goes_to_the_store_and_is_converted_from_it(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    deck = fx.pptx([("Encryption", "TLS 1.3 everywhere")])
    document = await _document(client, "deck.pptx", deck)
    assert document["status"] == "ready", document["error"]
    assert "Encryption" in document["markdown"]
    row = await _row(document["id"])
    assert row.content is None
    assert row.object_key.startswith(f"knowledge/{row.org_id}/")
    assert row.content_sha256 == hashlib.sha256(deck).hexdigest()
    assert store.objects[row.object_key][0] == deck
    # The same file again is the same document, and writes no second object.
    again = await upload(client, "deck.pptx", deck)
    assert again.status_code == 200 and store.puts == 1
    # A second conversion reads the object; one that is gone says so.
    store.forget(row.object_key)
    asked = await client.post(f"{BASE}/architecture/documents/{document['id']}/convert")
    assert asked.status_code == 202, asked.text
    from tranibor_api.knowledge.conversion import conversions

    await conversions.drain()
    row = await _row(document["id"])
    assert row.status == "failed" and "object store" in row.error


async def test_an_upload_the_store_refuses_is_a_503_and_keeps_nothing(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import KnowledgeDocument

    await create_base(client)
    store.fail_next()
    sent = await upload(client, "zoning.md", TEXT)
    assert sent.status_code == 503, sent.text
    async with await _scope() as session:
        assert list((await session.execute(select(KnowledgeDocument.id))).scalars()) == []


async def test_deleting_a_document_deletes_its_object(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    document = await _document(client)
    key = (await _row(document["id"])).object_key
    assert await _sweep(later=True) == 0 and key in store.objects  # named: the put's entry is only dropped
    assert await _entries() == []
    removed = await client.delete(f"{BASE}/architecture/documents/{document['id']}")
    assert removed.status_code == 204
    assert [e.key for e in await _entries()] == [key]
    assert await _sweep() == 1
    assert store.objects == {} and await _entries() == []


@pytest.mark.parametrize("cascade", ["base", "organisation"])
async def test_a_cascade_deletes_the_objects_too(
    client: AsyncClient, admin: str, store: FakeObjectStore, cascade: str
) -> None:
    from tranibor_api.db.models import KnowledgeBase, Organization

    document = await _document(client)
    async with await _scope() as session:
        if cascade == "base":
            await session.execute(delete(KnowledgeBase))
        else:
            await session.execute(delete(Organization))
    assert await _row(document["id"]) is None
    await _sweep(later=True)
    assert store.objects == {}


async def test_deleting_a_source_deletes_the_objects(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import KnowledgeDocument, KnowledgeSource

    document = await _document(client)
    async with await _scope() as session:
        row = await session.get(KnowledgeDocument, document["id"])
        source = KnowledgeSource(
            org_id=row.org_id, knowledge_base_id=row.knowledge_base_id, kind="web", name="site"
        )
        session.add(source)
        await session.flush()
        row.source_id = source.id
        source_id = source.id
    removed = await client.delete(f"{BASE}/architecture/sources/{source_id}")
    assert removed.status_code == 204, removed.text
    await _sweep(later=True)
    assert store.objects == {}


async def test_replaced_bytes_leave_one_object(
    client: AsyncClient, admin: str, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What `keep` replaces is deleted, in the store and back to the column."""
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.knowledge import originals

    document = await _document(client)
    first = (await _row(document["id"])).object_key
    async with await _scope() as session:
        row = await session.get(KnowledgeDocument, document["id"])
        await originals.keep(session, row, b"second")
    second = (await _row(document["id"])).object_key
    await _sweep(later=True)
    assert first != second and list(store.objects) == [second]
    _turn(monkeypatch, False)
    async with await _scope() as session:
        row = await session.get(KnowledgeDocument, document["id"])
        await originals.keep(session, row, b"third")
    await _sweep()
    assert store.objects == {} and bytes((await _row(document["id"])).content) == b"third"


async def test_a_rolled_back_upload_leaves_an_object_for_one_grace_period(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.knowledge import originals

    document = await _document(client)
    kept = (await _row(document["id"])).object_key
    with pytest.raises(LookupError):
        async with await _scope() as session:
            row = await session.get(KnowledgeDocument, document["id"])
            await originals.keep(session, row, b"never committed")
            await session.flush()
            raise LookupError
    assert len(store.objects) == 2
    await _sweep()
    assert len(store.objects) == 2  # not due yet: its transaction may still be running
    await _sweep(later=True)
    assert list(store.objects) == [kept]


async def test_a_rolled_back_deletion_keeps_the_object(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import KnowledgeDocument

    await _document(client)
    await _sweep(later=True)
    with pytest.raises(LookupError):
        async with await _scope() as session:
            await session.execute(delete(KnowledgeDocument))
            raise LookupError
    assert await _entries() == [] and len(store.objects) == 1


async def test_a_store_that_refuses_a_deletion_is_asked_again(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    document = await _document(client)
    await _sweep(later=True)
    await client.delete(f"{BASE}/architecture/documents/{document['id']}")
    store.fail_next()
    assert await _sweep() == 0 and len(store.objects) == 1
    (entry,) = await _entries()
    assert entry.attempts == 1 and entry.not_before is not None
    assert await _sweep(later=True) == 1 and store.objects == {}


async def test_after_a_long_outage_an_erased_original_waits_ten_minutes_at_most(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    document = await _document(client)
    await _sweep(later=True)
    await client.delete(f"{BASE}/architecture/documents/{document['id']}")
    for _ in range(12):
        store.fail_next()
        assert await _sweep(later=True) == 0
    (entry,) = await _entries()
    due = entry.not_before if entry.not_before.tzinfo else entry.not_before.replace(tzinfo=UTC)
    assert entry.attempts == 12 and due - utcnow() <= timedelta(minutes=10)


async def test_a_sweep_takes_every_due_entry_whatever_the_batch(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.knowledge.originals_move import sweep

    await create_base(client)
    for i in range(3):
        await converted(client, f"d{i}.md", TEXT + str(i).encode())
    await _sweep(later=True)
    async with await _scope() as session:
        await session.execute(delete(KnowledgeBase))
    assert await sweep(batch=2) == 3 and store.objects == {} and await _entries() == []


async def test_the_sweeper_never_deletes_what_is_not_an_original(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from sqlalchemy import text
    from tranibor_api.db.models.object_deletions import ObjectDeletion
    from tranibor_api.knowledge.originals_move import sweep

    await store.put("orgs/o/people/u/artifacts/a", b"an artifact", "text/plain")
    with pytest.raises(IntegrityError):  # the table refuses it
        async with await _scope() as session:
            session.add(ObjectDeletion(key="orgs/o/people/u/artifacts/a"))
    async with await _scope() as session:  # a row the table should not hold, written behind its constraint
        if session.get_bind().dialect.name == "sqlite":
            await session.execute(text("PRAGMA ignore_check_constraints = ON"))
        else:
            pytest.skip("PostgreSQL has no way around a CHECK short of dropping it")
        session.add(ObjectDeletion(key="orgs/o/people/u/artifacts/a"))
        await session.flush()
        await session.execute(text("PRAGMA ignore_check_constraints = OFF"))
    assert len(await _entries()) == 1
    assert await sweep() == 0
    assert list(store.objects) == ["orgs/o/people/u/artifacts/a"] and await _entries() == []


async def test_a_read_refuses_other_bytes_and_another_organisations_key(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.knowledge import originals

    document = await _document(client)
    row = await _row(document["id"])
    assert await originals.read(row.org_id, None, row.object_key, row.content_sha256) == TEXT
    with pytest.raises(originals.OriginalUnavailableError, match="Object store") as refused:
        await originals.read("another", None, row.object_key, row.content_sha256)
    assert "organisation" in refused.value.detail
    store.tamper(row.object_key, b"other")
    with pytest.raises(originals.OriginalUnavailableError) as other:
        await originals.read(row.org_id, None, row.object_key, row.content_sha256)
    assert other.value.status_code == 502 and "other bytes" in other.value.detail
    # What an older replica wrote into the column wins over the key it left behind.
    assert await originals.read(row.org_id, b"newer", row.object_key, row.content_sha256) == b"newer"


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(out, "PNG")
    return out.getvalue()


async def _discussion(client: AsyncClient, admin: str) -> tuple[str, dict[str, str]]:
    """A discussion holding a text file and an image: its id, and each file's id by name."""
    await _agent(client)
    conversation = await _open("northwind", admin)
    for name, data in (("plan.md", TEXT), ("photo.png", _png())):
        sent = await client.post(f"{ME}/{conversation}/files", files={"file": (name, data)})
        assert sent.status_code == 201, sent.text
    listed = (await client.get(f"{ME}/{conversation}/files")).json()["items"]
    return conversation, {f["filename"]: f["id"] for f in listed}


async def test_a_discussions_files_are_stored_read_back_and_erased(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    store: FakeObjectStore,
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import discussion_files, discussion_images

    conversation, ids = await _discussion(client, admin)
    assert (await _row(ids["plan.md"])).content is None and (await _row(ids["photo.png"])).content is None
    assert len(store.objects) == 2
    shown = await client.get(f"{ME}/{conversation}/files/{ids['photo.png']}/content")
    assert shown.status_code == 200, shown.text
    assert shown.content == store.objects[(await _row(ids["photo.png"])).object_key][0]
    async with session_scope(orgs="*") as session:
        urls = await discussion_images.data_urls(session, conversation, [ids["photo.png"]])
        assert urls[ids["photo.png"]].startswith("data:image/")
        (kept,) = await discussion_files.kept_documents(session, conversation, None)
        assert kept.data == TEXT
    removed = await client.delete(f"{ME}/{conversation}/files/{ids['plan.md']}")
    assert removed.status_code == 204, removed.text
    await _sweep(later=True)
    assert len(store.objects) == 1
    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204
    await _sweep(later=True)
    assert store.objects == {}


async def test_the_retention_purge_deletes_a_discussions_objects(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
    store: FakeObjectStore,
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_retention import purge_conversations

    conversation, _ = await _discussion(client, admin)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        record.retention_until = utcnow() - timedelta(days=1)
    async with session_scope(orgs="*") as session:
        assert await purge_conversations(session, utcnow()) == 1
    await _sweep(later=True)
    assert store.objects == {}
    async with session_scope(orgs="*") as session:
        assert await session.get(AgentSessionRecord, conversation) is None


async def test_the_move_is_a_dry_run_then_resumes_and_comes_back(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, store: FakeObjectStore
) -> None:
    from tranibor_api.knowledge.originals_move import move, plan

    _turn(monkeypatch, False)
    await create_base(client)
    ids = [(await converted(client, f"d{i}.md", TEXT + str(i).encode()))["id"] for i in range(3)]
    waiting = await plan()
    assert (waiting.documents, store.puts) == (3, 0)
    _turn(monkeypatch, True)
    stopped = await move(limit=1, batch=2)
    assert stopped.documents == 1 and (await plan()).documents == 2
    # A store that gives back other bytes than it took: the column is kept.
    real = store.get

    async def wrong(key: str) -> bytes:
        return await real(key) + b"!"

    store.get = wrong  # type: ignore[method-assign]
    failed = await move()
    assert failed.documents == 0 and len(failed.failed) == 2 and (await plan()).documents == 2
    store.get = real  # type: ignore[method-assign]
    done = await move(batch=1)
    assert done.documents == 2 and done.failed == [] and (await plan()).documents == 0
    assert (await move()).documents == 0
    await _sweep(later=True)  # the two objects of the failed round go
    assert len(store.objects) == 3
    for i, document_id in enumerate(ids):
        row = await _row(document_id)
        assert row.content is None and store.objects[row.object_key][0] == TEXT + str(i).encode()
    back = await move(back=True)
    assert back.documents == 3 and back.failed == []
    await _sweep()
    assert store.objects == {}
    for i, document_id in enumerate(ids):
        row = await _row(document_id)
        assert bytes(row.content) == TEXT + str(i).encode() and row.object_key is None


async def test_the_command_refuses_what_would_lose_bytes(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from tranibor_api.admin_cli import app
    from tranibor_api.db.session import dispose_engine
    from typer.testing import CliRunner

    _turn(monkeypatch, False)
    await create_base(client)
    await converted(client, "d.md", TEXT)
    run = CliRunner()
    await dispose_engine()  # the command runs on a loop of its own: it opens its own connections
    dry = await asyncio.to_thread(run.invoke, app, ["originals", "move"])
    assert dry.exit_code == 0, dry.output
    assert "1 documents" in dry.output and "dry run" in dry.output
    off = await asyncio.to_thread(run.invoke, app, ["originals", "move", "--apply"])
    assert off.exit_code == 2 and "not set" in off.output
    _turn(monkeypatch, True)
    memory = await asyncio.to_thread(run.invoke, app, ["originals", "move", "--apply"])
    assert memory.exit_code == 2 and "in memory" in memory.output
