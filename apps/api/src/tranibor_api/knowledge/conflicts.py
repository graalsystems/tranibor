# SPDX-License-Identifier: Apache-2.0
"""The register of a knowledge base's conflicts (S88-08, ADR 0346 §7-8).

A conflict joins two passages of ONE base: a pair across two bases would show each base's text to the
readers of the other. Each side is kept with its exact sentence, which must occur in its document when the
conflict is recorded. The same two `(document, sentence)` pairs are the same conflict (`key`): found again,
its `last_seen` moves and a person's decision stands.

The platform closes a conflict only by a mechanism: when either quoted sentence is no longer in its
document, or the document left the base or declared itself deprecated, the conflict is `resolved`. People
`dismiss` (the judge was wrong) or `accept` (both stand, an exception the organisation keeps), with a
reason. The platform never edits, deprecates or ranks a document because of a conflict.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from ..db.models import KnowledgeBase, KnowledgeConflict, KnowledgeDocument
from . import okf

#: The states a person may decide.
DECISIONS = ("dismissed", "accepted")
#: A shared base's precision is shown once this many conflicts are decided (S88-12).
PRECISION_AFTER = 20


def _spaced(text: str) -> str:
    return " ".join(text.split()).casefold()


def occurs(quote: str, markdown: str) -> bool:
    """Whether a quoted sentence is in a document, case and spacing aside."""
    wanted = _spaced(quote)
    return bool(wanted) and wanted in _spaced(markdown)


@dataclass(frozen=True)
class Side:
    document_id: str
    filename: str
    section: str
    quote: str


def conflict_key(a: Side, b: Side) -> str:
    """The same two `(document, sentence)` pairs, in either order, are one conflict."""
    pairs = sorted(((a.document_id, _spaced(a.quote)), (b.document_id, _spaced(b.quote))))
    return "sha256:" + hashlib.sha256(repr(pairs).encode()).hexdigest()


@dataclass(frozen=True)
class Finding:
    """What a judge (or a rule) says of a pair: the verdict, the subject, why, and who said it."""

    verdict: str
    subject: str
    reason: str
    model: str


async def record(
    session: AsyncSession, base: KnowledgeBase, a: Side, b: Side, finding: Finding, now: datetime
) -> KnowledgeConflict:
    """Records a conflict once: found again, it is seen again; a person's decision stands; a conflict the
    platform had resolved opens again, since both sentences are back."""
    key = conflict_key(a, b)
    found = (
        await session.execute(
            select(KnowledgeConflict).where(
                KnowledgeConflict.knowledge_base_id == base.id, KnowledgeConflict.key == key
            )
        )
    ).scalar_one_or_none()
    if found is not None:
        found.last_seen = now
        if found.state == "resolved":
            found.state, found.decided_by, found.decided_at, found.decision_reason = "open", None, None, None
        return found
    first, second = sorted((a, b), key=lambda side: (side.document_id, _spaced(side.quote)))
    conflict = KnowledgeConflict(
        org_id=base.org_id,
        knowledge_base_id=base.id,
        key=key,
        document_a_id=first.document_id,
        document_b_id=second.document_id,
        filename_a=first.filename[:255],
        filename_b=second.filename[:255],
        section_a=first.section[:500],
        section_b=second.section[:500],
        quote_a=first.quote,
        quote_b=second.quote,
        verdict=finding.verdict,
        subject=finding.subject[:300],
        reason=finding.reason,
        model=finding.model[:200],
        first_seen=now,
        last_seen=now,
        state="open",
    )
    session.add(conflict)
    await session.flush()
    return conflict


async def resolve_gone(session: AsyncSession, base_id: str, now: datetime) -> int:
    """Resolves the open conflicts of a base whose quoted sentence is gone: its document left the base,
    declared itself deprecated, or no longer holds the sentence. Returns how many it resolved."""
    conflicts = list(
        (
            await session.execute(
                select(KnowledgeConflict).where(
                    KnowledgeConflict.knowledge_base_id == base_id, KnowledgeConflict.state == "open"
                )
            )
        ).scalars()
    )
    if not conflicts:
        return 0
    ids = {c.document_a_id for c in conflicts} | {c.document_b_id for c in conflicts}
    texts: dict[str, str] = {}
    for document in (
        await session.execute(
            select(KnowledgeDocument)
            .options(undefer(KnowledgeDocument.markdown))
            .where(KnowledgeDocument.id.in_([i for i in ids if i]), KnowledgeDocument.status == "ready")
        )
    ).scalars():
        markdown = document.markdown or ""
        if not okf.deprecated(markdown):
            texts[document.id] = markdown
    resolved = 0
    for conflict in conflicts:
        gone = [
            filename
            for document_id, filename, quote in (
                (conflict.document_a_id, conflict.filename_a, conflict.quote_a),
                (conflict.document_b_id, conflict.filename_b, conflict.quote_b),
            )
            if document_id is None or document_id not in texts or not occurs(quote, texts[document_id])
        ]
        if gone:
            conflict.state, conflict.decided_by, conflict.decided_at = "resolved", "platform", now
            conflict.decision_reason = f"the quoted sentence is no longer in {', '.join(gone)}"
            resolved += 1
    return resolved


async def counts(session: AsyncSession, base_id: str) -> dict[str, int]:
    found = dict.fromkeys(("open", "dismissed", "accepted", "resolved"), 0)
    for (state,) in (
        await session.execute(
            select(KnowledgeConflict.state).where(KnowledgeConflict.knowledge_base_id == base_id)
        )
    ).tuples():
        found[str(state)] = found.get(str(state), 0) + 1
    return found


async def open_counts(session: AsyncSession, base_ids: list[str]) -> dict[str, int]:
    """The open conflicts of several bases, in one query (S88-22); a base without any is absent."""
    if not base_ids:
        return {}
    rows = await session.execute(
        select(KnowledgeConflict.knowledge_base_id, func.count())
        .where(KnowledgeConflict.knowledge_base_id.in_(base_ids), KnowledgeConflict.state == "open")
        .group_by(KnowledgeConflict.knowledge_base_id)
    )
    return {str(base_id): int(count) for base_id, count in rows.tuples()}


def precision(found: dict[str, int]) -> float | None:
    """The precision curators see (S88-12): among the conflicts no longer open, the share not dismissed as
    a judge's mistake. An accepted one was real; a resolved one was fixed at its source, which most often
    means it was real too (a document may also change for another reason: an optimistic count). None until
    `PRECISION_AFTER` are closed."""
    dismissed = found.get("dismissed", 0)
    closed = dismissed + found.get("accepted", 0) + found.get("resolved", 0)
    if closed < PRECISION_AFTER:
        return None
    return round(1 - dismissed / closed, 4)


async def listed(
    session: AsyncSession, base_id: str, state: str | None, limit: int = 200
) -> list[KnowledgeConflict]:
    query = select(KnowledgeConflict).where(KnowledgeConflict.knowledge_base_id == base_id)
    if state is not None:
        query = query.where(KnowledgeConflict.state == state)
    query = query.order_by(KnowledgeConflict.state != "open", KnowledgeConflict.first_seen.desc()).limit(
        limit
    )
    return list((await session.execute(query)).scalars())


async def open_for_documents(session: AsyncSession, document_ids: list[str]) -> list[KnowledgeConflict]:
    """The open conflicts quoting any of these documents (what a disputed hit carries, S88-13)."""
    if not document_ids:
        return []
    return list(
        (
            await session.execute(
                select(KnowledgeConflict).where(
                    KnowledgeConflict.state == "open",
                    or_(
                        KnowledgeConflict.document_a_id.in_(document_ids),
                        KnowledgeConflict.document_b_id.in_(document_ids),
                    ),
                )
            )
        ).scalars()
    )


def as_dict(conflict: KnowledgeConflict) -> dict[str, Any]:
    return {
        "id": conflict.id,
        "verdict": conflict.verdict,
        "subject": conflict.subject,
        "reason": conflict.reason,
        "model": conflict.model,
        "state": conflict.state,
        "a": {
            "document_id": conflict.document_a_id,
            "filename": conflict.filename_a,
            "section": conflict.section_a,
            "quote": conflict.quote_a,
        },
        "b": {
            "document_id": conflict.document_b_id,
            "filename": conflict.filename_b,
            "section": conflict.section_b,
            "quote": conflict.quote_b,
        },
        "first_seen": conflict.first_seen,
        "last_seen": conflict.last_seen,
        "decided_by": conflict.decided_by,
        "decided_at": conflict.decided_at,
        "decision_reason": conflict.decision_reason,
    }
