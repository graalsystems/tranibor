# SPDX-License-Identifier: Apache-2.0
"""What the tests of Ask's `make` task share (S97-08, S97-11): an invented workbook, the person's gesture,
the job step as the runner records it, the delivery pass, and what the discussion and the person's artifacts
hold."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from openpyxl import Workbook
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_adapters.fakes.render_check import FakeRenderChecker, reset_fake_render_checker

from .conversations import ME

API = "/api/v1"
#: The reference `TRANIBOR_JOB_IMAGES` maps `make` to, by digest as a release names it.
MAKE_REF = "registry.test/tranibor-make@sha256:" + "a" * 64
QUESTION = "A deck and a page of the totals by region"
SCRIPT = (
    "import pandas as pd\n"
    "table = pd.read_excel('inputs/Bakery-sales.xlsx')\n"
    "table.groupby('region').sum().to_html('out/totals.html')\n"
)
LOW = {"kind": "low_contrast", "message": "“Totals” has a contrast of 2.1:1, under 4.5:1", "target": "h1"}


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


@pytest.fixture
def checker() -> Iterator[FakeRenderChecker]:
    yield reset_fake_render_checker()
    reset_fake_render_checker()


def _workbook() -> bytes:
    """An invented bakery's sales: three regions, two products."""
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    for row in (("region", "product", "amount"), ("North", "Bread", 120), ("South", "Bread", 80)):
        sheet.append(row)
    sheet.append(("West", "Cakes", 45))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


#: Made once: an Office file carries the time it was saved, so two of them differ.
WORKBOOK = _workbook()


def _deck() -> bytes:
    from pptx import Presentation

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    assert slide.shapes.title is not None
    slide.shapes.title.text = "Totals by region"
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


DECK = _deck()


PAGE = (
    b"<!doctype html><title>Totals</title><h1>Totals</h1><table><tr><td>North</td><td>120</td></tr></table>"
)


async def _conversation(client: AsyncClient) -> str:
    opened = await client.post(ME, json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"
    return str(opened.json()["id"])


async def _with_a_file(client: AsyncClient, conversation: str, name: str = "Bakery sales.xlsx") -> str:
    sent = await client.post(
        f"{ME}/{conversation}/files",
        files={"file": (name, WORKBOOK, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert sent.status_code == 201, sent.text
    (file,) = [f for f in sent.json()["items"] if f["filename"] == name]
    return str(file["id"])


async def _makes() -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        items = list((await session.execute(select(WorkItem).order_by(WorkItem.tracker_key))).scalars())
        found = [i for i in items if ((i.documents or {}).get("task") or {}).get("task") == "make"]
        for item in found:
            session.expunge(item)
        return found


async def _handed(item_id: str) -> dict[str, bytes]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store
    from tranibor_api.services.artifacts import content_or_conflict, handed_artifacts

    async with session_scope(orgs="*") as session:
        return {
            row.name: await content_or_conflict(object_store(), row)
            for row in await handed_artifacts(session, item_id)
        }


async def _job(
    item_id: str,
    files: dict[str, tuple[str, bytes]],
    *,
    error: str | None = None,
    attempt: int = 1,
    trace: dict[str, Any] | None = None,
) -> str:
    """What the job step leaves, as the runner records it: a run in the `make` image, each file of `out/`
    stored under its name, and the `made` document the command wrote; `trace` adds what it printed and its
    figures (ADR 0341 §1)."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store
    from tranibor_api.services.artifacts import record_inline_outputs, store_file
    from tranibor_contracts import artifact_digest
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        run = Run(
            id=f"run-make-{attempt}-{item_id[-12:]}",
            work_item_id=item.id,
            project_id=item.project_id,
            stage_role="make",
            status="succeeded",
            stage_input={"job": {"command": ["tranibor-make"], "image": MAKE_REF}},
        )
        session.add(run)
        await session.flush()
        for name, (type_, data) in files.items():
            await store_file(
                session,
                object_store(),
                org_id=project.org_id,
                item=item,
                run=run,
                name=name,
                type_=type_,
                data=data,
            )
        made = {
            "status": "failed" if error else "made",
            "files": [
                {"name": n, "type": t, "digest": artifact_digest(d), "size": len(d)}
                for n, (t, d) in files.items()
            ],
            "inputs": [],
            "question": QUESTION,
            "script_digest": "sha256:" + "0" * 64,
            "exit_code": 1 if error else 0,
            "error": error,
            "refused": [],
            **(trace or {}),
        }
        await record_inline_outputs(
            session, org_id=project.org_id, item=item, run=run, outputs={"made": made}, types={"made": "json"}
        )
        # `t-make` passed its gate: the work item ends in `done`, whose outcome is a success. A task's outputs
        # are delivered only once its work item ended so (#1739), as the interpreter's close-out leaves it.
        item.state = "done"
        item.closed_at = utcnow()
        return run.id


async def _deliver() -> int:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.task_delivery import deliver_pending

    async with session_scope(orgs="*") as session:
        return await deliver_pending(session)


async def _revisions(conversation: str) -> dict[str, Any]:
    """The person's revisions written in this discussion, newest version by name."""
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(ArtifactRecord, ArtifactHead.name)
                .join(ArtifactHead, ArtifactHead.id == ArtifactRecord.head_id)
                .where(ArtifactHead.origin == conversation)
                .order_by(ArtifactRecord.version)
            )
        ).all()
        found: dict[str, Any] = {}
        for row, name in rows:
            session.expunge(row)
            found[name] = row
        return found


async def _messages(conversation: str) -> list[dict[str, Any]]:
    from .conversations import _record

    return list((await _record(conversation)).messages)


async def _started(client: AsyncClient, conversation: str, script: str = SCRIPT, *, only: bool = True) -> Any:
    """The person's gesture; the work item it started (`only`: and no other make exists)."""
    started = await client.post(
        f"{ME}/{conversation}/jobs", json={"task": "make", "question": QUESTION, "script": script}
    )
    assert started.status_code == 201, started.text
    assert started.json()["task"] == "make"
    makes = await _makes()
    if only:
        assert [i.id for i in makes] == [started.json()["id"]]
    return next(i for i in makes if i.id == started.json()["id"])


async def _read_in_discussion(conversation: str, *names: str) -> None:
    """The discussion called each read `<connector>__<operation>`: its reads journal holds the line a call
    leaves (`assistant_reads.journal_read`), which a recipe's proposal asks for (S102-07)."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_reads import journal_read

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        for name in names:
            connector, _, operation = name.partition("__")
            await journal_read(session, record, connector, operation, {})
