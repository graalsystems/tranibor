# SPDX-License-Identifier: Apache-2.0
"""A knowledge base's health: facts the platform can prove, with no model call (S88-03, ADR 0246 §1).

Each line counts one defect and names the documents (or sources) it counts. There is no overall score:
an average hides the dimension that is broken, and the platform would vouch for a number. The report is
read from rows that already exist; a document's markdown is never loaded whole (its head for the OKF
header, a pattern match in the database for its headings), so a base of thousands of documents answers
at once.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument, KnowledgeSource
from . import conflicts, okf
from .index import is_indexed
from .minhash import THRESHOLD, near_duplicates

#: How many documents a line names; the count is always whole.
NAMED = 50
#: A source is overdue when its next sync is this many intervals late (interval mode).
LATE_INTERVALS = 2
#: A `cron` source is overdue when its next sync is this late: a cron has no interval to measure.
CRON_LATE = timedelta(days=1)


@dataclass
class Line:
    key: str
    label: str
    count: int = 0
    #: `{"id", "name"}` of what it counts: documents, or sources for the source lines
    items: list[dict[str, str]] = field(default_factory=list)
    #: one sentence of what the line does not see, when it is an approximation
    note: str | None = None

    def add(self, item_id: str, name: str) -> None:
        self.count += 1
        if len(self.items) < NAMED:
            self.items.append({"id": item_id, "name": name})


def _aware(moment: datetime | None) -> datetime | None:
    """SQLite gives naive datetimes back: they were written in UTC."""
    if moment is None:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def overdue(source: KnowledgeSource, now: datetime) -> bool:
    """Whether a source's next sync is late enough to say so: `manual` never is."""
    if source.refresh_mode == "manual":
        return False
    nxt = _aware(source.next_sync_at)
    if nxt is None:
        return False
    late = (
        CRON_LATE
        if source.refresh_mode == "cron"
        else timedelta(minutes=max(int(source.interval_minutes or 0), 5) * LATE_INTERVALS)
    )
    return now - nxt > late


async def _near_duplicates(session: AsyncSession, base: KnowledgeBase) -> tuple[Line, Line]:
    """Pairs of ready documents whose MinHash signatures say they are near duplicates (S88-06): each pair
    is one item, named `a ≈ b (0.86)`. Documents converted before signatures existed are counted apart."""
    twins = Line(
        "near_duplicates",
        "Pairs of documents that are near duplicates (often two versions of one document)",
        note=f"Estimated from MinHash signatures, reported at a similarity of {THRESHOLD:.0%} or more.",
    )
    unsigned = Line(
        "unsigned",
        "Documents not compared for near duplicates yet (converted before; reindex or convert again)",
    )
    names: dict[str, str] = {}
    signed: list[tuple[str, list[int]]] = []
    for doc_id, filename, value, markdown_head in (
        await session.execute(
            select(
                KnowledgeDocument.id,
                KnowledgeDocument.filename,
                KnowledgeDocument.minhash,
                func.substr(KnowledgeDocument.markdown, 1, okf.HEAD_CHARS),
            )
            .where(KnowledgeDocument.knowledge_base_id == base.id, KnowledgeDocument.status == "ready")
            .order_by(KnowledgeDocument.filename, KnowledgeDocument.id)
        )
    ).tuples():
        if okf.deprecated(markdown_head or ""):
            continue
        names[doc_id] = filename
        if value:
            signed.append((doc_id, list(value)))
        else:
            unsigned.add(doc_id, filename)
    for first, second, estimate in near_duplicates(signed):
        twins.add(f"{first}|{second}", f"{names[first]} ≈ {names[second]} ({estimate:.2f})")
    return twins, unsigned


async def _source_lines(session: AsyncSession, base: KnowledgeBase, now: datetime) -> tuple[Line, Line]:
    failing = Line("sources_failing", "Sources whose last sync failed")
    late = Line("sources_overdue", "Sources whose next sync is overdue")
    for source in (
        await session.execute(
            select(KnowledgeSource)
            .where(KnowledgeSource.knowledge_base_id == base.id)
            .order_by(KnowledgeSource.name, KnowledgeSource.id)
        )
    ).scalars():
        if source.status == "failed" or source.last_error:
            failing.add(source.id, source.name)
        if overdue(source, now):
            late.add(source.id, source.name)
    return failing, late


async def report(session: AsyncSession, base: KnowledgeBase, now: datetime) -> dict[str, Any]:
    """The lines of the report, in the order a curator fixes them."""
    failed = Line("failed", "Documents whose conversion failed")
    waiting = Line("converting", "Documents not converted yet")
    warned = Line("warnings", "Documents converted with a part left out")
    flat = Line(
        "no_outline",
        "Documents with no heading",
        note="Read in the database as a line starting with `#`; a heading inside a fenced block counts.",
    )
    deprecated = Line(
        "deprecated", "Documents that declare themselves deprecated (neither served nor searched)"
    )
    draft = Line("draft", "Documents that declare themselves drafts (still served)")
    stale = Line("stale", "Documents past their `stale_after` and still served")
    has_heading = or_(KnowledgeDocument.markdown.like("#%"), KnowledgeDocument.markdown.contains("\n#"))
    rows = (
        await session.execute(
            select(
                KnowledgeDocument.id,
                KnowledgeDocument.filename,
                KnowledgeDocument.title,
                KnowledgeDocument.status,
                KnowledgeDocument.warnings,
                func.substr(KnowledgeDocument.markdown, 1, okf.HEAD_CHARS),
                has_heading,
            )
            .where(KnowledgeDocument.knowledge_base_id == base.id)
            .order_by(KnowledgeDocument.filename, KnowledgeDocument.id)
        )
    ).tuples()
    ready: list[tuple[str, str, str]] = []
    for doc_id, filename, title, status, warnings, head, headed in rows:
        if status == "failed":
            failed.add(doc_id, filename)
            continue
        if status in ("pending", "converting"):
            waiting.add(doc_id, filename)
            continue
        if status != "ready":
            continue
        ready.append((doc_id, filename, title))
        if warnings:
            warned.add(doc_id, filename)
        lifecycle = okf.lifecycle(head or "", now)
        if lifecycle is not None and lifecycle["status"] == "deprecated":
            deprecated.add(doc_id, filename)
            continue
        if not headed:
            flat.add(doc_id, filename)
        if lifecycle is not None and lifecycle["status"] == "draft":
            draft.add(doc_id, filename)
        if lifecycle is not None and lifecycle["stale"]:
            stale.add(doc_id, filename)

    failing, late = await _source_lines(session, base, now)

    expected: set[str] = set()
    for case in base.eval_set or []:
        expected |= {str(name).strip().lower() for name in case.get("expected") or []}
    unasked = Line("not_in_eval", "Ready documents no question of the eval set expects")
    for doc_id, filename, title in ready:
        if filename.lower() not in expected and title.lower() not in expected:
            unasked.add(doc_id, filename)

    twins, unsigned = await _near_duplicates(session, base)
    disputed = Line("conflicts_open", "Open conflicts between passages (see the conflicts register)")
    for conflict in await conflicts.listed(session, base.id, "open", limit=NAMED):
        disputed.items.append({"id": conflict.id, "name": f"{conflict.filename_a} ≠ {conflict.filename_b}"})
    disputed.count = (await conflicts.counts(session, base.id))["open"]
    lines = [
        failed,
        waiting,
        warned,
        flat,
        deprecated,
        draft,
        stale,
        twins,
        unsigned,
        disputed,
        failing,
        late,
        unasked,
    ]
    result = base.eval_result or {}
    chunks = (
        await session.execute(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_base_id == base.id)
        )
    ).scalar_one()
    return {
        "computed_at": now,
        "documents": len(ready) + failed.count + waiting.count,
        "ready": len(ready),
        "indexed": is_indexed(base),
        "chunks": int(chunks),
        "eval": {
            "questions": len(base.eval_set or []),
            "ran_at": result.get("ran_at"),
            "recall": result.get("recall"),
            "hit_at_1": result.get("hit_at_1"),
            "section_recall": result.get("section_recall"),
            # An eval older than the newest conversion measured another corpus.
            "outdated": _outdated(result.get("ran_at"), await _newest_conversion(session, base)),
        },
        "lines": [
            {
                "key": line.key,
                "label": line.label,
                "count": line.count,
                "items": line.items,
                "note": line.note,
            }
            for line in lines
        ],
    }


async def _newest_conversion(session: AsyncSession, base: KnowledgeBase) -> datetime | None:
    found = (
        await session.execute(
            select(func.max(KnowledgeDocument.converted_at)).where(
                KnowledgeDocument.knowledge_base_id == base.id
            )
        )
    ).scalar_one_or_none()
    return _aware(found)


def _outdated(ran_at: Any, newest: datetime | None) -> bool | None:
    if not ran_at:
        return None
    try:
        ran = _aware(datetime.fromisoformat(str(ran_at)))
    except ValueError:
        return None
    return bool(newest is not None and ran is not None and newest > ran)
