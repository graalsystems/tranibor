# SPDX-License-Identifier: Apache-2.0
"""Finding triage activities: dedup, ranking, linked work item, memory (docs/plan/05 §5.4)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from temporalio import activity
from tranibor_api.db.models import Finding, WorkItem
from tranibor_api.services import WorkItemBirth, new_work_item, persist_event, work_item_dependencies
from tranibor_api.services.initiator import initiator
from tranibor_contracts import EventType
from tranibor_contracts.stage import RelatedItem
from tranibor_core import NewItem, notice_events, utcnow
from tranibor_core.restricted import RESTRICTED_TITLE, WITHHELD, is_marked, mark

from .base import (
    console_base,
    db,
    internal_ticket_key,
    project_bundle,
    tell_project,
    tracker_for,
    tracker_owns_items,
)
from .finding_match import describe, finding_keys, shared_key, title_keys

#: The most open work items of a project a finding is compared to (the oldest first).
CANDIDATES_MAX = 500
#: The most open work items listed to a triage, the newest first, and the longest title kept of each (#3251).
OPEN_ITEMS_MAX = 50
TITLE_MAX_CHARS = 160

TOKEN_RE = re.compile(r"[a-zà-ÿ0-9_]+")


def embed(text: str) -> dict[str, float]:
    """Normalised bag of words: a "fingerprint" good enough for dedup, with no model call.

    The Ecphoria implementation replaces this with real embeddings (`platform/embed`); the
    policy threshold applies in the same way.
    """
    tokens = [t for t in TOKEN_RE.findall(text.lower()) if len(t) > 2]
    if not tokens:
        return {}
    counts: dict[str, float] = {}
    for token in tokens:
        counts[token] = counts.get(token, 0.0) + 1.0
    norm = math.sqrt(sum(value * value for value in counts.values()))
    return {token: value / norm for token, value in counts.items()}


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    return sum(value * large.get(token, 0.0) for token, value in small.items())


@activity.defn(name="triage_finding")
async def triage_finding(payload: dict[str, Any]) -> dict[str, Any]:
    """Deduplicate, rank, create the linked work item and write the fact to memory."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        row = await session.get(Finding, payload["finding_id"])
        if row is None:
            return {"status": "unknown"}
        if row.status != "pending":
            return await _already_triaged(session, bundle, row)

        threshold = bundle.engine.dedupe_threshold()
        signature = embed(f"{row.title} {row.evidence} {row.suggested_fix or ''}")
        row.embedding = [f"{k}:{v:.4f}" for k, v in sorted(signature.items())[:64]]

        candidates = (
            (
                await session.execute(
                    select(Finding).where(
                        Finding.project_id == bundle.project.id,
                        Finding.id != row.id,
                        Finding.status.in_(["created", "pending"]),
                    )
                )
            )
            .scalars()
            .all()
        )
        # The deterministic test first (#3251): the same title, dependency at a version, or file and rule
        # as an open work item. The bag of words below only catches findings worded alike.
        same = await _same_as_an_open_item(session, bundle.project.id, row)
        if same is not None:
            return await _file_as_duplicate(session, bundle, row, same.finding, same.item, same.key)
        for candidate in candidates:
            other = embed(f"{candidate.title} {candidate.evidence} {candidate.suggested_fix or ''}")
            if cosine(signature, other) >= threshold:
                origin = (
                    await session.get(WorkItem, candidate.created_work_item_id)
                    if candidate.created_work_item_id
                    else None
                )
                return await _file_as_duplicate(session, bundle, row, candidate, origin, None)

        origin = await session.get(WorkItem, row.origin_work_item_id) if row.origin_work_item_id else None
        restricted = list(origin.restricted_knowledge or []) if origin is not None else []
        console = await console_base(bundle)
        body = _ticket_body(row, origin, console, bundle.slug)
        labels = ["finding", "source:agent", f"type:{row.type}", f"severity:{row.severity}", "needs-triage"]
        if origin is not None:
            labels.append(f"origin:{origin.tracker_key.rsplit('#', 1)[-1]}")
        title = f"[{row.type}] {row.title}"
        if tracker_owns_items(bundle.adapters.tracker):
            # A marked work item's finding is the run's content: the tracker gets none of it (ADR 0114).
            outward = (
                NewItem(title=f"[{row.type}] {RESTRICTED_TITLE}", body=WITHHELD, labels=labels)
                if restricted
                else NewItem(title=title, body=body, labels=labels)
            )
            key = await bundle.adapters.tracker.create_item(outward)
        else:
            # The platform holds the work item: it gives it its key. The internal connector used
            # to return the title, hence keys like `[docs] Base de profils manquante`.
            key = await internal_ticket_key(session, bundle)
        # Born in the workflow its labels designate (ADR 0031), no longer hard-coded in `inbox` (#173).
        created = await new_work_item(
            session,
            bundle.project,
            WorkItemBirth(
                tracker_key=key,
                title=row.title,
                body=body,
                size=row.estimate,
                risk="high" if row.severity == "critical" else "low",
                labels=tuple(labels),
                initiated_by=initiator("finding", row.id),
            ),
        )
        mark(created, restricted)
        # Found in a work item still open, the finding often points at code only that work item's branch
        # holds: it waits for it, and starts once it closes (ADR 0308 §8), on a main that has the code.
        waits_for = None
        if origin is not None and await work_item_dependencies.hold_for_origin(
            session, bundle.project, created, origin, by=initiator("finding", row.id)
        ):
            waits_for = origin.tracker_key
        row.created_work_item_id = created.id
        row.status = "created"
        await persist_event(
            session,
            EventType.FINDING_CREATED,
            project_id=bundle.project.id,
            project_slug=bundle.slug,
            subject=row.id,
            finding_id=row.id,
            work_item_key=key,
            severity=row.severity,
        )
        notified: bool | None = None
        if bundle.engine.notify_finding(row.severity) and not restricted:
            # The finding's title and its link: its evidence stays in the console (ADR 0294 §8).
            notified = await tell_project(
                session,
                bundle,
                notice_events.FINDING_RECORDED,
                row.id,
                title=f"Finding {row.severity} — {key}",
                line=row.title,
                path="findings",
                severity="error" if row.severity == "critical" else "warning",
                level=row.severity,
                item=origin,
            )
        # The ticket exists outside: the finding says so NOW (#744). Committed at the end, a failure
        # in any later step rolled it back to `pending`, and Temporal's retry filed the ticket again.
        # A retry now finds it `created` and answers with the ticket it already has.
        await session.commit()

        linked: bool | None = None
        # A fan-out's child is not in an external tracker: nothing to link or comment there (ADR 0199).
        if origin is not None and tracker_for(bundle, origin) is bundle.adapters.tracker:
            # After the commit, a raise would only lose these: a retry no longer reaches them.
            try:
                await bundle.adapters.tracker.link(key, origin.tracker_key, "origin")
                await bundle.adapters.tracker.comment(
                    origin.tracker_key,
                    f"<!-- tranibor:finding -->\nFinding filed during this work item: {key} "
                    f"({row.type}, {row.severity}).",
                )
                linked = True
            except Exception as exc:
                activity.logger.warning("finding %s NOT linked to %s: %s", key, origin.tracker_key, exc)
                linked = False
        remembered: bool | None = None
        if bundle.engine.memory_enabled() and not restricted:
            from tranibor_core import Fact, Provenance

            # A courtesy too (S22-35b): the ticket already exists. On the dev tenant, on 2026-10-18,
            # the memory answered with a `ReadTimeout`, the activity rolled back the finding, and
            # its retry filed the same ticket a second time (choregos-sandbox-dev#26 and #27).
            try:
                await bundle.adapters.memory.write_fact(
                    bundle.slug,
                    Fact(
                        kind="finding",
                        subject=f"finding:{bundle.slug}:{row.id}",
                        content=f"{row.title} — {row.evidence}",
                        external_id=f"finding:{row.id}",
                        provenance=Provenance(source="agent", run_id=row.origin_run_id),
                    ),
                )
                remembered = True
            # Deliberately broad, as for the notifier: no memory failure may undo a filed ticket.
            except Exception as exc:
                activity.logger.warning("finding %s NOT written to memory: %s", row.id, exc)
                remembered = False
        # A held work item is the platform's to start once its origin closes, not this workflow's now.
        auto = bundle.engine.auto_agent_ready(row.estimate) and waits_for is None
        return {
            "status": "created",
            "work_item_key": key,
            "work_item_id": created.id,
            "agent_ready": auto,
            "waits_for": waits_for,
            "linked": linked,
            "notified": notified,
            "remembered": remembered,
        }


@dataclass(slots=True, frozen=True)
class _Same:
    """The open work item a finding repeats, the finding that filed it (none for an item no finding filed) and
    the key they share."""

    item: WorkItem
    finding: Finding | None
    key: str


async def _same_as_an_open_item(session: Any, project_id: str, row: Finding) -> _Same | None:
    """The oldest open work item of the project this finding repeats by `finding_match`, or `None`.

    An item a finding of the same type filed is read by every key; any other open item by its title alone.
    Closed items are not candidates: a finding about something fixed is a regression, not a repeat."""
    own = finding_keys(row.title, row.evidence)
    if not own:
        return None
    query = select(WorkItem).where(WorkItem.project_id == project_id, WorkItem.closed_at.is_(None))
    if row.origin_work_item_id:
        query = query.where(WorkItem.id != row.origin_work_item_id)
    items = (
        await session.execute(query.order_by(WorkItem.created_at, WorkItem.id).limit(CANDIDATES_MAX))
    ).scalars()
    open_items = list(items)
    filed = (
        (
            await session.execute(
                select(Finding).where(
                    Finding.created_work_item_id.in_([item.id for item in open_items]),
                    Finding.id != row.id,
                )
            )
        )
        .scalars()
        .all()
        if open_items
        else []
    )
    by_item = {finding.created_work_item_id: finding for finding in filed}
    for item in open_items:
        candidate = by_item.get(item.id)
        if candidate is not None and candidate.type != row.type:
            continue
        keys = finding_keys(candidate.title, candidate.evidence) if candidate else title_keys(item.title)
        key = shared_key(own, keys)
        if key is not None:
            return _Same(item, candidate, key)
    return None


async def _file_as_duplicate(
    session: Any,
    bundle: Any,
    row: Finding,
    candidate: Finding | None,
    origin: WorkItem | None,
    key: str | None,
) -> dict[str, Any]:
    """Record `row` as a repeat of `candidate` (the finding already filed) or of `origin` (the open work item,
    which no finding may have filed): one more occurrence, and the evidence as a comment on the work item
    instead of a new one. `key` says why when the match was deterministic (`finding_match`)."""
    row.status = "duplicate"
    occurrences: int | None = None
    if candidate is not None:
        row.duplicate_of = candidate.id
        candidate.occurrences += 1
        occurrences = candidate.occurrences
    if origin is not None:
        source = await session.get(WorkItem, row.origin_work_item_id) if row.origin_work_item_id else None
        evidence = WITHHELD if is_marked(origin) or is_marked(source) else row.evidence
        counted = f" ({occurrences})" if occurrences is not None else ""
        why = f" ({describe(key)})" if key is not None else ""
        # A fan-out's child is not in an external tracker: its comment goes nowhere (ADR 0199).
        await tracker_for(bundle, origin).comment(
            origin.tracker_key,
            f"<!-- tranibor:finding-duplicate -->\nOne more occurrence{counted} reported by an agent{why}: "
            f"{evidence}",
        )
    await persist_event(
        session,
        EventType.FINDING_DUPLICATE,
        project_id=bundle.project.id,
        project_slug=bundle.slug,
        subject=row.id,
        finding_id=row.id,
        duplicate_of=candidate.id if candidate is not None else None,
        **(
            {"duplicate_of_work_item": origin.tracker_key, "match": key} if key and origin is not None else {}
        ),
    )
    return {
        "status": "duplicate",
        "duplicate_of": candidate.id if candidate is not None else None,
        **(
            {"duplicate_of_work_item": origin.tracker_key, "match": key} if key and origin is not None else {}
        ),
    }


async def open_items_of(session: Any, item: Any) -> list[RelatedItem]:
    """The project's open work items other than `item`, newest first, as the triage reads them."""
    rows = (
        (
            await session.execute(
                select(WorkItem)
                .where(
                    WorkItem.project_id == item.project_id,
                    WorkItem.closed_at.is_(None),
                    WorkItem.id != item.id,
                )
                .order_by(WorkItem.created_at.desc(), WorkItem.id.desc())
                .limit(OPEN_ITEMS_MAX)
            )
        )
        .scalars()
        .all()
    )
    shown = [row for row in rows if not is_marked(row)]
    findings = (
        {
            finding.created_work_item_id: finding
            for finding in (
                await session.execute(
                    select(Finding).where(Finding.created_work_item_id.in_([row.id for row in shown]))
                )
            ).scalars()
        }
        if shown
        else {}
    )
    return [
        RelatedItem(
            key=row.tracker_key,
            title=row.title[:TITLE_MAX_CHARS],
            state=row.state,
            summary=_filed_by(findings.get(row.id)),
        )
        for row in shown
    ]


def _filed_by(finding: Finding | None) -> str | None:
    return f"filed from a finding: {finding.type}, {finding.severity}" if finding is not None else None


async def _already_triaged(session: Any, bundle: Any, row: Finding) -> dict[str, Any]:
    """A finding triaged before, by an earlier attempt of this activity or by another run (#744).

    `created` answers with its ticket, as the first attempt did: `FindingsTriage` reads
    `work_item_key`, and starts the work item's interpreter when it is agent ready.
    """
    if row.status == "created" and row.created_work_item_id:
        item = await session.get(WorkItem, row.created_work_item_id)
        if item is not None:
            return {
                "status": "created",
                "work_item_key": item.tracker_key,
                "work_item_id": item.id,
                "agent_ready": bundle.engine.auto_agent_ready(row.estimate) and not item.start_held,
                "reused": True,
            }
    return {"status": row.status, "reused": True}


def _ticket_body(row: Finding, origin: WorkItem | None, public_url: str, slug: str) -> str:
    return "\n".join(
        [
            "## Origin",
            f"- Work item: {origin.tracker_key if origin else '—'}",
            f"- Run: {public_url}/p/{slug}/runs/{row.origin_run_id}" if row.origin_run_id else "- Run: —",
            "",
            "## Problem",
            f"- Type: `{row.type}` · Severity: `{row.severity}` · Estimate: `{row.estimate or '?'}`",
            "",
            "## Evidence",
            f"```\n{row.evidence}\n```",
            "",
            "## Suggested fix",
            row.suggested_fix or "_to be assessed_",
            "",
            "## Why it is out of scope",
            "Found during another work item; fixing it there would have widened the scope "
            "and made the review harder.",
        ]
    )


@activity.defn(name="finding_quality_ratio")
async def finding_quality_ratio(payload: dict[str, Any]) -> dict[str, Any]:
    """False-positive rate over 30 days: beyond the threshold, the `implement` prompt needs a review."""
    from datetime import timedelta

    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        since = utcnow() - timedelta(days=30)
        rows = (
            (
                await session.execute(
                    select(Finding).where(
                        Finding.project_id == bundle.project.id, Finding.created_at >= since
                    )
                )
            )
            .scalars()
            .all()
        )
        judged = [row for row in rows if row.relevant is not None]
        if not judged:
            return {"ratio": None, "sample": 0, "alert": False}
        false_positives = sum(1 for row in judged if row.relevant is False)
        ratio = false_positives / len(judged)
        threshold = bundle.policy.findings.false_positive_alert_ratio
        notified: bool | None = None
        if ratio > threshold:
            notified = await tell_project(
                session,
                bundle,
                notice_events.FINDING_FALSE_POSITIVES,
                f"{utcnow():%Y-%m-%d}",
                title=f"Findings: {ratio:.0%} false positives over 30 days",
                line=f"Threshold {threshold:.0%} exceeded — review the rule "
                "“only report what can be acted on”.",
                path="findings",
                severity="warning",
            )
        return {"ratio": ratio, "sample": len(judged), "alert": ratio > threshold, "notified": notified}
