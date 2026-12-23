# SPDX-License-Identifier: Apache-2.0
"""The pages of a PDF without a text layer, read by the base's OCR model and put back in place (ADR 0354).

The converter marks where each page of a PDF starts (`<!-- tranibor:page N -->`, `PAGE_MARK`) and counts the
pages without text. `read_missing` reads those pages with the base's model, through the cache: a page the same
model and version already read for the same file, with the same languages, is not read (nor paid) again.
`splice` puts each page's text where the page was, under a line that says it was read by OCR and by which
model, and removes every mark. A page left unread is named in a warning, with the reason.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.models import KnowledgeBase, KnowledgeDocument, KnowledgeOcrPage
from ...db.session import session_scope
from ...logging import get_logger
from ..pdf_pages import NEEDS_OCR, PageCensus, unread_warning
from . import BUILT_IN, OcrError, OcrModel, PageReading, default_model, get_ocr, languages_for

logger = get_logger("tranibor.knowledge.ocr")

_MARKDOWN_START = re.compile(r"^(#|```|~~~|<!--)", re.MULTILINE)
_PAGE_MARK = re.compile(r"^<!-- tranibor:page (\d+) -->$", re.MULTILINE)
#: A document's pages past this many are not read by OCR, unless the base says another number.
DEFAULT_MAX_PAGES = 200
#: A base's OCR spend per month, in US dollars, unless the base says another (ADR 0354, decision 3).
DEFAULT_MAX_USD_PER_MONTH = 5.0
#: Pages read per call to the model, each batch kept before the next: a scan of 2,000 pages is never held
#: rendered in memory at once, and a crash loses at most one batch (ADR 0354 §7).
BATCH_PAGES = 10
#: How long the estimate waits for the pages of one PDF converted before OCR to be counted.
CENSUS_TIMEOUT_S = 60
#: What a PDF of scans failed with before OCR existed, and how a mixed PDF's unread pages were said then
#: (S88-24): such a document carries no `ocr` field, and turning OCR on must still read it (ADR 0354 §8).
LEGACY_NO_TEXT = "the document holds no text (a scanned PDF needs OCR, not supported)"
LEGACY_UNREAD_SUFFIX = "needs OCR (not available yet)"
#: Above this many pages a document is not read, whatever the base says: a request, not a policy.
MAX_PAGES_CEILING = 2000


@dataclass(frozen=True, slots=True)
class OcrSetting:
    enabled: bool = False
    model: str = ""
    max_pages_per_document: int = DEFAULT_MAX_PAGES
    max_usd_per_month: float = DEFAULT_MAX_USD_PER_MONTH

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "model": self.model,
            "max_pages_per_document": self.max_pages_per_document,
            "max_usd_per_month": self.max_usd_per_month,
        }


def setting_of(base: KnowledgeBase) -> OcrSetting:
    """The base's OCR setting, its defaults filled in: off unless the base turned it on."""
    return setting_from(base.ocr or {})


def setting_from(raw: dict[str, Any]) -> OcrSetting:
    return OcrSetting(
        enabled=bool(raw.get("enabled")),
        model=str(raw.get("model") or default_model()),
        max_pages_per_document=int(raw.get("max_pages_per_document") or DEFAULT_MAX_PAGES),
        max_usd_per_month=float(raw.get("max_usd_per_month", DEFAULT_MAX_USD_PER_MONTH)),
    )


def check_setting(raw: dict[str, Any]) -> str | None:
    """Why a base may not take this OCR setting, or `None`."""
    model = raw.get("model")
    if model is not None and model not in BUILT_IN:
        return f"`{model}` is not an OCR model: the models that read pages are {', '.join(BUILT_IN)}"
    pages = raw.get("max_pages_per_document")
    if pages is not None and not (isinstance(pages, int) and 1 <= pages <= MAX_PAGES_CEILING):
        return f"`max_pages_per_document` is a number of pages from 1 to {MAX_PAGES_CEILING}"
    usd = raw.get("max_usd_per_month")
    if usd is not None and not (isinstance(usd, int | float) and usd >= 0):
        return "`max_usd_per_month` is an amount in US dollars, 0 or more"
    return None


@dataclass(slots=True)
class Outcome:
    """What OCR did for one document: the pages it read, the pages it left and why, what it cost."""

    model: str = ""
    version: str = ""
    languages: list[str] = field(default_factory=list)
    read: dict[int, PageReading] = field(default_factory=dict)
    unread: dict[int, str] = field(default_factory=dict)
    cost_usd: float = 0.0

    def summary(self, total: int) -> dict[str, Any]:
        """The document's `ocr` field (ADR 0354 §4)."""
        return {
            "total_pages": total,
            "pages": [{"page": p, "model": self.model, "version": self.version} for p in sorted(self.read)],
            "unread_pages": sorted(self.unread),
            "cost_usd": round(self.cost_usd, 6),
        }


def settings_digest(languages: list[str]) -> str:
    return hashlib.sha256(("languages=" + "+".join(languages)).encode()).hexdigest()


def _unread_reason(reading: PageReading) -> str:
    return reading.error or "no text found by OCR"


async def read_missing(
    org: str, base_id: str, digest: str, data: bytes, pages: list[int], *, model: OcrModel | None = None
) -> Outcome:
    """Reads `pages` with the base's model, from the cache first; never raises for a page or a model."""
    async with session_scope(orgs=[org]) as session:
        base = await session.get(KnowledgeBase, base_id)
        if base is None:
            return Outcome(unread=dict.fromkeys(pages, "the base is gone"))
        setting, language, org_id = setting_of(base), base.language, base.org_id
    outcome = Outcome(model=setting.model, languages=languages_for(language))
    if not setting.enabled:
        outcome.unread = dict.fromkeys(pages, NEEDS_OCR)
        return outcome
    wanted = sorted(pages)[: setting.max_pages_per_document]
    capped = f"past the base's OCR cap of {setting.max_pages_per_document} pages per document"
    for page in sorted(pages)[setting.max_pages_per_document :]:
        outcome.unread[page] = capped
    try:
        engine = model or get_ocr(setting.model)
        outcome.version = await engine.version()
    except OcrError as exc:
        outcome.unread.update(dict.fromkeys(wanted, f"the OCR model could not run: {exc}"[:300]))
        return outcome
    key = settings_digest(outcome.languages)
    async with session_scope(orgs=[org]) as session:
        cached = {
            row.page: row
            for row in (
                await session.execute(
                    select(KnowledgeOcrPage).where(
                        KnowledgeOcrPage.knowledge_base_id == base_id,
                        KnowledgeOcrPage.digest == digest,
                        KnowledgeOcrPage.model == setting.model,
                        KnowledgeOcrPage.model_version == outcome.version,
                        KnowledgeOcrPage.settings_digest == key,
                        KnowledgeOcrPage.page.in_(wanted),
                    )
                )
            ).scalars()
        }
    readings = [PageReading(p, r.text, r.confidence, r.error, 0.0) for p, r in cached.items()]
    missing = [p for p in wanted if p not in cached]
    for start in range(0, len(missing), BATCH_PAGES):
        batch = missing[start : start + BATCH_PAGES]
        try:
            fresh = await engine.read(data, batch, outcome.languages)
        except OcrError as exc:
            fresh = [PageReading(p, "", None, f"the OCR model could not run: {exc}"[:300], transient=True)
                     for p in batch]  # fmt: skip
        # A failed call is not a reading: kept, it would stand for the page until the model changed.
        await _keep(org, org_id, base_id, digest, setting.model, outcome.version, key, _results(fresh))
        readings += fresh
        if fresh and all(reading.transient for reading in fresh):
            # A model that failed on a whole batch is down or hung: the rest waits for the next conversion
            # rather than holding the conversion slot a batch at a time (ADR 0354 §7).
            why = f"not read, the OCR model failed on pages {batch[0]} to {batch[-1]}: {fresh[0].error}"[:300]
            outcome.unread.update(dict.fromkeys(missing[start + BATCH_PAGES :], why))
            break
    if missing:
        logger.info(
            "knowledge.ocr.read",
            org=org,
            base=base_id,
            model=setting.model,
            pages=len(missing),
            cached=len(cached),
        )
    for reading in readings:
        outcome.cost_usd += reading.cost_usd
        if reading.text.strip() and not reading.error:
            outcome.read[reading.page] = reading
        else:
            outcome.unread[reading.page] = _unread_reason(reading)
    return outcome


def _results(readings: list[PageReading]) -> list[PageReading]:
    return [reading for reading in readings if not reading.transient]


async def _keep(
    org: str,
    org_id: str,
    base_id: str,
    digest: str,
    model: str,
    version: str,
    key: str,
    readings: list[PageReading],
) -> None:
    """Keeps each reading once: another replica that read the same page first wins, nothing is lost."""
    for reading in readings:
        try:
            async with session_scope(orgs=[org]) as session:
                session.add(
                    KnowledgeOcrPage(
                        org_id=org_id,
                        knowledge_base_id=base_id,
                        digest=digest,
                        page=reading.page,
                        model=model,
                        model_version=version,
                        settings_digest=key,
                        text=reading.text,
                        confidence=reading.confidence,
                        error=reading.error,
                        cost_usd=reading.cost_usd,
                    )
                )
        except IntegrityError:
            continue


def _model_label(outcome: Outcome) -> str:
    name = outcome.model.split("/")[-1]
    return f"{name} {outcome.version}, {'+'.join(outcome.languages)}"


def ocr_block(page: int, total: int, outcome: Outcome) -> str:
    """A page's text as read by OCR, said as such (ADR 0354 §4): a comment the chunker reads, a line people
    and agents read, the text, and the comment that closes it."""
    reading = outcome.read[page]
    # A line of the scan is text, never a heading or a fence of the document's markdown.
    text = _MARKDOWN_START.sub(r"\\\1", reading.text.strip())
    return (
        f"<!-- tranibor:ocr page={page} model={outcome.model} version={outcome.version} -->\n\n"
        f"> Page {page} of {total}: text read by OCR ({_model_label(outcome)}), not taken from the file.\n\n"
        f"{text}\n\n<!-- /tranibor:ocr -->"
    )


def splice(marked: str, total: int, outcome: Outcome) -> str:
    """The markdown with each page OCR read in its place, and no page mark left."""
    blocks = {page: ocr_block(page, total, outcome) for page in outcome.read}
    seen: set[int] = set()

    def replace(match: re.Match[str]) -> str:
        page = int(match.group(1))
        seen.add(page)
        return blocks.get(page, "")

    body = _PAGE_MARK.sub(replace, marked)
    if 1 in blocks:
        body = blocks[1] + "\n\n" + body
        seen.add(1)
    # A page the converter did not mark (its text ran past the last mark): its reading goes at the end.
    tail = [blocks[p] for p in sorted(blocks) if p not in seen]
    body = "\n\n".join([body.strip(), *tail]).strip()
    return re.sub(r"\n{3,}", "\n\n", body) + "\n" if body else ""


def unread_warnings(total: int, unread: dict[int, str]) -> list[str]:
    """One warning per reason a page was left unread, naming the pages (ADR 0354 §2)."""
    by_reason: dict[str, list[int]] = {}
    for page, reason in unread.items():
        by_reason.setdefault(reason, []).append(page)
    out: list[str] = []
    for reason, pages in sorted(by_reason.items(), key=lambda item: min(item[1])):
        warning = unread_warning(PageCensus(total, tuple(sorted(pages))), reason)
        if warning:
            out.append(warning)
    return out


def is_legacy(document: KnowledgeDocument) -> bool:
    """A PDF converted before OCR existed whose pages without text were said then: it has no `ocr` field."""
    from ..conversion import FAILED, READY

    if document.ocr is not None or not document.filename.lower().endswith(".pdf"):
        return False
    if document.status == FAILED:
        return document.error == LEGACY_NO_TEXT
    return document.status == READY and any(
        str(warning).endswith(LEGACY_UNREAD_SUFFIX) for warning in document.warnings or []
    )


def needs_reading(document: KnowledgeDocument) -> bool:
    """Pages for OCR to read: a PDF that failed for want of OCR, a ready one with pages unread, or either
    converted before OCR existed."""
    from ..conversion import FAILED, NO_TEXT_OCR_OFF, READY

    if is_legacy(document):
        return True
    if document.status == FAILED:
        return document.error == NO_TEXT_OCR_OFF
    return document.status == READY and bool((document.ocr or {}).get("unread_pages"))


async def backlog(session: AsyncSession, base: KnowledgeBase) -> list[KnowledgeDocument]:
    rows = (
        await session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.knowledge_base_id == base.id,
                KnowledgeDocument.status.in_(("ready", "failed")),
                KnowledgeDocument.ocr.is_not(None) | KnowledgeDocument.filename.ilike("%.pdf"),
            )
        )
    ).scalars()
    return [document for document in rows if needs_reading(document)]


async def _unread_pages(session: AsyncSession, document: KnowledgeDocument) -> list[int]:
    """The pages without text of a document in the backlog; for one converted before OCR, counted afresh."""
    if not is_legacy(document):
        return [int(p) for p in (document.ocr or {}).get("unread_pages") or []]
    data = (
        await session.execute(select(KnowledgeDocument.content).where(KnowledgeDocument.id == document.id))
    ).scalar_one_or_none()
    return await census_apart(data or b"")


async def census_apart(data: bytes) -> list[int]:
    """The pages of `data` without a text layer, counted by PDFium in the OCR child process, never in the
    API's (ADR 0354 §8): a file that crashes it, or a census past its timeout, counts no page."""
    from ..conversion import ConversionError, run_child

    if not data:
        return []
    try:
        out = await run_child(
            "tranibor_api.knowledge.ocr.local", ["--census"], data, timeout_s=CENSUS_TIMEOUT_S,
            what="counting the pages",
        )  # fmt: skip
        return [int(page) for page in json.loads(out).get("without_text") or []]
    except (ConversionError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("knowledge.ocr.census_failed", error=str(exc)[:300])
        return []


async def estimate(session: AsyncSession, base: KnowledgeBase, setting: OcrSetting) -> dict[str, Any]:
    """What reading the base's backlog with `setting` would take: documents, pages, pages already read by the
    model (any version), pages past the cap, and the cost (ADR 0354 §5). The local model costs nothing."""
    documents = await backlog(session, base)
    pages = cached = over = 0
    for document in documents:
        unread = await _unread_pages(session, document)
        over += max(0, len(unread) - setting.max_pages_per_document)
        unread = unread[: setting.max_pages_per_document]
        pages += len(unread)
        cached += int(
            (
                await session.execute(
                    select(func.count(func.distinct(KnowledgeOcrPage.page))).where(
                        KnowledgeOcrPage.knowledge_base_id == base.id,
                        KnowledgeOcrPage.digest == document.digest,
                        KnowledgeOcrPage.model == setting.model,
                        KnowledgeOcrPage.page.in_(unread),
                    )
                )
            ).scalar_one()
        )
    return {
        "model": setting.model,
        "documents": len(documents),
        "pages": pages,
        "pages_cached": cached,
        "pages_over_cap": over,
        "cost_usd": 0.0,
    }
