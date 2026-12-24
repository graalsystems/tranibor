# SPDX-License-Identifier: Apache-2.0
"""Conversions run in the background, never inside the request that uploaded the document.

An upload answers 202 with a `pending` document; `schedule()` starts a task that claims it
(`pending` → `converting`, one replica only, by a conditional UPDATE), runs the converter in a child
process with a timeout, and writes `ready` with the markdown, or `failed` with the reason. A replica
that dies mid-conversion leaves a `converting` row: `recover()`, at start-up, puts the stale ones
back to `pending` and schedules every pending one.

Nothing here may hold the API's event loop (S39-26): the converter is a child process, started at a
low priority so that, under a CPU limit shared by the whole pod, the kernel serves the API first;
what stays in the process and is CPU-bound (parsing the answer, cutting chunks) runs in a worker
thread. Only I/O awaits on the loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import sys
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import undefer
from tranibor_core import utcnow

from ..config import get_settings
from ..db.models import KnowledgeBase, KnowledgeDocument, Organization
from ..db.session import ALL_ORGS, session_scope
from ..logging import get_logger
from . import okf, originals
from .formats import STRUCTURED
from .pdf_pages import PageCensus, strip_marks, unread_warning

logger = get_logger("choregos.knowledge")

PENDING, CONVERTING, READY, FAILED = "pending", "converting", "ready", "failed"
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)
#: Formats whose first heading names a part, not the document: a workbook's are its sheets' names, and
#: every workbook made in Excel starts with `Sheet1` (S88-17).
_HEADINGS_ARE_PARTS = frozenset({".xlsx"})
#: The environment a converter sees: enough to run Python, nothing of the API's secrets.
_ENV_KEPT = ("PATH", "LANG", "LC_ALL", "HOME", "TMPDIR", "PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME")


#: Niceness of the converter process: the API's own threads win every contest for the pod's CPU.
CONVERTER_NICE = 15


def _lower_priority() -> None:
    """Runs in the child between fork and exec."""
    with contextlib.suppress(OSError):
        os.nice(CONVERTER_NICE)


#: Why a document without text fails: converting the same bytes again answers the same (S88-22).
NO_TEXT = "the document holds no text"
#: Why a PDF whose pages hold no text layer fails in a base without OCR: turning it on repairs it (ADR 0354).
NO_TEXT_OCR_OFF = (
    "the document holds no text layer: its pages are scans, or text drawn as shapes, which OCR reads once "
    "it is turned on for this base"
)


#: Why a page without a text layer is not read outside a knowledge base.
NO_OCR_HERE = "a scanned page, or text drawn as shapes, needs OCR, which only knowledge bases have"


def needs_new_file(status: str, error: str | None) -> bool:
    """Whether only another file repairs a failed document: a retry reads the same bytes and fails alike. A
    scanned PDF in a base without OCR is not one: turning OCR on reads it (ADR 0354 §8)."""
    return status == "failed" and error == NO_TEXT


class ConversionError(RuntimeError):
    """The converter could not produce markdown; the message is what the console shows."""

    #: a PDF's pages without a text layer, when that is why it failed (ADR 0354)
    ocr: dict[str, Any] | None = None


def title_of(markdown: str, declared: str | None, filename: str) -> str:
    """The title a document goes by: the one its format declares, then its OKF header's (ADR 0174),
    its first heading, its name. A `#` comment of the header is not a heading. A workbook's first
    heading is its first sheet's name: a workbook goes by its name (S88-17)."""
    declared = declared if declared and declared.strip() else okf.declared_title(markdown)
    if declared and declared.strip():
        return declared.strip()[:300]
    if PurePosixPath(filename.lower()).suffix not in _HEADINGS_ARE_PARTS:
        first = _HEADING.search(okf.split(markdown)[1])
        if first:
            return first.group(1).strip()[:300]
    return PurePosixPath(filename).stem[:300] or filename[:300]


def heading_text(path: str) -> str:
    """A path as the text of one markdown heading: one line, nothing a heading would swallow."""
    return " ".join(path.split())[:300] or "document"


def child_environment() -> dict[str, str]:
    """What the converter process sees of the environment: no database URL, no key, no token."""
    return {key: os.environ[key] for key in _ENV_KEPT if key in os.environ}


async def run_child(
    module: str, arguments: list[str], data: bytes, *, timeout_s: float, what: str = "conversion"
) -> bytes:
    """`python -m module arguments…` with `data` on stdin: a bare environment, a low priority, killed past
    its timeout. What it wrote on stdout; its stderr is the `ConversionError` of a failure. The converter runs
    here, and the writer of documents (`documents.render`, ADR 0293)."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        module,
        *arguments,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=child_environment(),
        preexec_fn=_lower_priority,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(data), timeout=timeout_s)
    except TimeoutError as exc:
        process.kill()
        await process.wait()
        raise ConversionError(f"{what} took longer than {timeout_s:g} s and was stopped") from exc
    if process.returncode != 0:
        raise ConversionError(
            stderr.decode("utf-8", "replace").strip()[:1000] or f"{what} exited {process.returncode}"
        )
    return stdout


async def run_converter(
    data: bytes,
    extension: str,
    *,
    timeout_s: float,
    max_bytes: int,
    rows_per_sheet: int | None = None,
    pages: bool = False,
) -> dict[str, Any]:
    """Runs `knowledge.convert` in a child process; raises `ConversionError` on any failure.

    With `pages`, a PDF's markdown keeps its page marks and its pages without a text layer (`pdf`), for the
    caller to read them by OCR (ADR 0354); a PDF with no text but such pages is then not a failure here."""
    # The cap travels by argv: the child's environment is bare by design (`child_environment`).
    arguments = [extension, *([str(rows_per_sheet)] if rows_per_sheet else [])]
    stdout = await run_child("tranibor_api.knowledge.convert", arguments, data, timeout_s=timeout_s)
    # Up to `max_bytes` of JSON and UTF-8: decoded off the loop.
    return await asyncio.to_thread(_checked_answer, stdout, max_bytes, pages)


def _checked_answer(stdout: bytes, max_bytes: int, pages: bool = False) -> dict[str, Any]:
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ConversionError("the converter answered something that is not JSON") from exc
    markdown = str(result.get("markdown") or "")
    if len(markdown.encode("utf-8")) > max_bytes:
        raise ConversionError(
            f"the converted text exceeds {max_bytes // (1024 * 1024)} MiB: split the document"
        )
    pdf = result.get("pdf") if isinstance(result.get("pdf"), dict) else None
    warnings = [str(w)[:300] for w in (result.get("warnings") or [])][:50]
    if pdf and not pages:
        # Outside a knowledge base nothing reads a page by OCR: the pages are named, the marks go.
        markdown = strip_marks(markdown) + "\n"
        found = PageCensus(int(pdf.get("total") or 0), tuple(int(p) for p in pdf.get("without_text") or []))
        warning = unread_warning(found, NO_OCR_HERE)
        warnings += [warning] if warning and markdown.strip() else []
        pdf = None
    if not strip_marks(markdown) and not pdf:
        raise ConversionError(NO_TEXT)
    return {"markdown": markdown, "title": result.get("title"), "warnings": warnings, "pdf": pdf}


async def _signature(markdown: str, document_id: str) -> list[int] | None:
    """The document's MinHash signature (S88-06), in the worker process: CPU-bound, never on the loop.
    A signature that cannot be computed leaves the document without one; the health report counts it."""
    from . import offload
    from .minhash import signature

    try:
        return await offload.run(signature, markdown)  # type: ignore[no-any-return]
    except Exception:
        logger.exception("knowledge.document.signature_failed", document=document_id)
        return None


async def _resolve_conflicts(org: str, document_id: str) -> None:
    """A document converted again may no longer hold a sentence an open conflict quotes (S88-08), nor the
    bytes its earlier pages were read by OCR from (an edit replaced them, ADR 0354 §7)."""
    from .conflicts import resolve_gone
    from .ocr.pages import forget_orphans

    async with session_scope(orgs=[org]) as session:
        base_id = (
            await session.execute(
                select(KnowledgeDocument.knowledge_base_id).where(KnowledgeDocument.id == document_id)
            )
        ).scalar_one_or_none()
        if base_id is not None:
            await resolve_gone(session, base_id, utcnow())
            await forget_orphans(session, base_id)


async def fill_signatures(org: str, base_id: str) -> int:
    """Signs the ready documents of a base converted before signatures existed; returns how many."""
    async with session_scope(orgs=[org]) as session:
        # A JSON column may hold SQL NULL or JSON `null`: both are read back as `None`, so the test is here.
        missing = [
            document_id
            for document_id, value in (
                await session.execute(
                    select(KnowledgeDocument.id, KnowledgeDocument.minhash).where(
                        KnowledgeDocument.knowledge_base_id == base_id, KnowledgeDocument.status == READY
                    )
                )
            ).tuples()
            if not value
        ]
    signed = 0
    for document_id in missing:
        async with session_scope(orgs=[org]) as session:
            document = (
                await session.execute(
                    select(KnowledgeDocument)
                    .options(undefer(KnowledgeDocument.markdown))
                    .where(KnowledgeDocument.id == document_id)
                )
            ).scalar_one_or_none()
            if document is None or not document.markdown:
                continue
            found = await _signature(document.markdown, document_id)
            if found is not None:
                document.minhash = found
                signed += 1
    return signed


#: the `ocr` field of a document with no page to read, kept only to carry its `model_override`
_NO_PAGES: dict[str, Any] = {"total_pages": 0, "pages": [], "unread_pages": [], "cost_usd": 0.0}


async def _read_pages(
    org: str, base_id: str, digest: str, data: bytes, result: dict[str, Any], override: str | None = None
) -> dict[str, Any] | None:
    """Reads by OCR the pages of a PDF without a text layer, where the base allows, with the base's model or
    the document's `override`, puts their text in place, and names the pages left unread (ADR 0354); the
    document's `ocr` field, or `None` for any other file. Raises `NO_TEXT_OCR_OFF` for a PDF of which nothing
    was read because the base has no OCR."""
    pdf = result.pop("pdf", None)
    if not pdf:
        return {**_NO_PAGES, "model_override": override} if override else None
    from .ocr.pages import read_missing, splice, unread_warnings
    from .pdf_pages import NEEDS_OCR

    total = int(pdf.get("total") or 0)
    without_text = [int(p) for p in pdf.get("without_text") or []]
    outcome = await read_missing(org, base_id, digest, data, without_text, model_name=override)
    summary = {**outcome.summary(total), **({"model_override": override} if override else {})}
    result["markdown"] = await asyncio.to_thread(splice, str(result["markdown"]), total, outcome)
    if not result["markdown"].strip() and set(outcome.unread.values()) == {NEEDS_OCR}:
        error = ConversionError(NO_TEXT_OCR_OFF)
        error.ocr = summary  # what turning OCR on would read (`ocr.pages.estimate`)
        raise error
    result["warnings"] = [*(result.get("warnings") or []), *unread_warnings(total, outcome.unread)][:50]
    return summary


async def convert_document(org: str, document_id: str) -> str:
    """Claims one pending document, converts it, records the outcome; returns the final status.

    Idempotent: a document another replica already claimed, or already converted, is left alone.
    """
    settings = get_settings()
    async with session_scope(orgs=[org]) as session:
        claimed = await session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id, KnowledgeDocument.status == PENDING)
            .values(status=CONVERTING, error=None, warnings=[], updated_at=utcnow())
        )
        if claimed.rowcount != 1:  # type: ignore[attr-defined]
            return ""
    async with session_scope(orgs=[org]) as session:
        document = (
            await session.execute(
                select(KnowledgeDocument)
                .options(undefer(KnowledgeDocument.content))
                .where(KnowledgeDocument.id == document_id)
            )
        ).scalar_one()
        filename = document.filename
        stored = (document.org_id, document.content, document.object_key, document.content_sha256)
        path = document.source_ref or filename
        base_id, digest = document.knowledge_base_id, document.digest
        override = (document.ocr or {}).get("model_override")
    extension = PurePosixPath(filename.lower()).suffix
    try:
        try:
            data = await originals.read(*stored) or b""
        except originals.OriginalUnavailableError as exc:
            raise ConversionError(f"{exc.detail}: convert it again once it is back") from exc
        result = await run_converter(
            data,
            extension,
            timeout_s=settings.knowledge_conversion_timeout_s,
            max_bytes=settings.knowledge_max_markdown_mib * 1024 * 1024,
            rows_per_sheet=settings.knowledge_xlsx_rows_per_sheet,
            pages=True,
        )
        ocr = await _read_pages(org, base_id, digest, data, result, override)
        if extension in STRUCTURED:
            # A YAML or JSON file says nothing of where it lives: its path heads it (and titles it).
            result["markdown"] = f"# {heading_text(path)}\n\n{result['markdown']}"
        status, values = (
            READY,
            {
                "markdown": result["markdown"],
                "title": await asyncio.to_thread(title_of, result["markdown"], result.get("title"), filename),
                "error": None,
                "warnings": result.get("warnings") or [],
                "converted_at": utcnow(),
                "ocr": ocr,
            },
        )
        values["minhash"] = await _signature(str(result["markdown"]), document_id)
    except ConversionError as exc:
        kept = exc.ocr or ({**_NO_PAGES, "model_override": override} if override else None)
        status, values = FAILED, {"error": str(exc), "markdown": None, "minhash": None, "ocr": kept}
    async with session_scope(orgs=[org]) as session:
        await session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id, KnowledgeDocument.status == CONVERTING)
            .values(status=status, updated_at=utcnow(), **values)
        )
    logger.info("knowledge.document.converted", org=org, document=document_id, status=status)
    await _resolve_conflicts(org, document_id)
    if status == READY:
        # An `index` base cuts and embeds the document now; a failure leaves it unindexed, which
        # the base's page shows (indexed documents against ready ones), and a reindex repairs.
        from .index import index_document

        try:
            await index_document(org, document_id)
        except Exception:
            logger.exception("knowledge.document.index_failed", org=org, document=document_id)
    return status


class Conversions:
    """The background tasks of this replica, bounded by `knowledge_conversion_concurrency`."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[None]] = set()
        self._limit: asyncio.Semaphore | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._limit is None or self._loop is not loop:
            self._limit = asyncio.Semaphore(max(1, get_settings().knowledge_conversion_concurrency))
            self._loop = loop
        return self._limit

    def slot(self) -> asyncio.Semaphore:
        """One of this process's conversion slots, for a converter run inside a request: what bounds the
        memory the children take together."""
        return self._semaphore()

    def schedule(self, org: str, document_id: str) -> None:
        """Starts the conversion after the caller's transaction is COMMITTED (it claims the row)."""
        task = asyncio.get_running_loop().create_task(self._run(org, document_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, org: str, document_id: str) -> None:
        async with self._semaphore():
            try:
                await convert_document(org, document_id)
            except Exception:  # a task that dies silently would leave `converting` forever
                logger.exception("knowledge.document.conversion_crashed", org=org, document=document_id)

    def spawn(self, label: str, work: Callable[[], Awaitable[Any]]) -> None:
        """Any other background work of the knowledge bases (a reindex), under the same limit."""

        async def run() -> None:
            async with self._semaphore():
                try:
                    await work()
                except Exception:
                    logger.exception("knowledge.background_failed", work=label)

        task = asyncio.get_running_loop().create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Waits for every scheduled conversion (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def stop(self) -> None:
        """Cancels what runs (shutdown): the rows stay `converting`, and `recover()` takes them back."""
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def recover(self) -> int:
        """Re-schedules what a stopped replica left: pending documents, and stale `converting` ones."""
        settings = get_settings()
        stale = utcnow() - timedelta(seconds=settings.knowledge_conversion_timeout_s * 2 + 60)
        async with session_scope(orgs=ALL_ORGS) as session:
            await session.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.status == CONVERTING, KnowledgeDocument.updated_at < stale)
                .values(status=PENDING)
            )
            rows = (
                await session.execute(
                    select(Organization.slug, KnowledgeDocument.id)
                    .join(Organization, Organization.id == KnowledgeDocument.org_id)
                    .where(KnowledgeDocument.status == PENDING)
                )
            ).tuples()
            pending = list(rows)
        for org, document_id in pending:
            self.schedule(org, document_id)
        await self._interrupt_distillations()
        return len(pending)

    async def _interrupt_distillations(self) -> int:
        """A distillation `running` is a task of a replica that stopped: say so, so the base can be
        distilled again (the route also ignores one older than 30 minutes, for the replica that died
        without a start-up). With Temporal the workflow is durable and outlives the replica (S42-10c):
        only the in-process distillation of the fakes is interrupted."""
        if not get_settings().fakes:
            return 0
        async with session_scope(orgs=ALL_ORGS) as session:
            bases = (
                await session.execute(select(KnowledgeBase).where(KnowledgeBase.distillation.is_not(None)))
            ).scalars()
            interrupted = [b for b in bases if (b.distillation or {}).get("status") == "running"]
            for base in interrupted:
                base.distillation = {
                    **(base.distillation or {}),
                    "status": "failed",
                    "error": "interrupted by a restart: distil again",
                    "at": utcnow().isoformat(),
                }
        return len(interrupted)


conversions = Conversions()
