# SPDX-License-Identifier: Apache-2.0
"""Finding triage activities: dedup, ranking, linked work item, memory (docs/plan/05 §5.4)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import func, select
from temporalio import activity
from tranibor_api.db.models import ChangeRequest, Finding, Project, Run, WorkItem
from tranibor_api.services import (
    WorkItemBirth,
    default_responsible,
    new_work_item,
    persist_event,
    work_item_dependencies,
)
from tranibor_api.services.initiator import initiator
from tranibor_contracts import EventType, FindingType
from tranibor_contracts.stage import RelatedItem
from tranibor_core import NewItem, notice_events, utcnow
from tranibor_core.outside import item_is_outside
from tranibor_core.restricted import RESTRICTED_TITLE, WITHHELD, is_marked, mark

from .base import (
    console_base,
    db,
    internal_ticket_key,
    project_bundle,
    project_key,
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
    outcome = await _triage(payload)
    if outcome.get("status") == "created" and outcome.get("agent_ready"):
        await _name_the_interpreter(outcome)
    return outcome


async def _name_the_interpreter(outcome: dict[str, Any]) -> None:
    """The name `FindingsTriage` starts the work item's interpreter under: built here, where the database
    is, stored on the work item and returned (S112-03). The workflow stores nothing."""
    from tranibor_api.temporal import interpreter_of

    async with db() as session:
        item = await session.get(WorkItem, outcome["work_item_id"])
        project = await session.get(Project, item.project_id) if item is not None else None
        if item is None or project is None:
            return
        outcome["workflow_id"] = await interpreter_of(item, project)
        outcome["org_id"] = project.org_id
        item.temporal_wf_id = outcome["workflow_id"]


async def _triage(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        row = await session.get(Finding, payload["finding_id"])
        if row is None:
            return {"status": "unknown"}
        # The finding's own project (#3422): `FindingsTriage` is one per slug, which two organisations may
        # share, so neither its slug nor its input says which of their projects the finding belongs to.
        bundle = await project_bundle(session, row.project_id)
        if row.status != "pending":
            return await _already_triaged(session, bundle, row)
        # A problem of the platform, not of the project, is filed where the policy says (ADR 0342).
        home = await _platform_home(session, bundle, row)
        if home is not None:
            return await _file_in_platform_project(session, bundle, home, row)

        signature = embed(f"{row.title} {row.evidence} {row.suggested_fix or ''}")
        row.embedding = [f"{k}:{v:.4f}" for k, v in sorted(signature.items())[:64]]
        # The deterministic test first (#3251): the same title, dependency at a version, or file and rule
        # as an open work item. The bag of words below only catches findings worded alike.
        same = await _same_as_an_open_item(session, bundle.project.id, row)
        if same is not None:
            return await _file_as_duplicate(session, bundle, row, same.finding, same.item, same.key)
        alike = await _worded_alike(session, bundle, row, signature)
        if alike is not None:
            filed = alike.created_work_item_id
            origin = await session.get(WorkItem, filed) if filed else None
            return await _file_as_duplicate(session, bundle, row, alike, origin, None)

        origin = await session.get(WorkItem, row.origin_work_item_id) if row.origin_work_item_id else None
        restricted = list(origin.restricted_knowledge or []) if origin is not None else []
        # Below the policy's bar: held for a digest, with no work item of its own (ADR 0343). A restricted
        # work item's finding is filed as before: a digest would show its evidence to the whole project.
        if not restricted and _held_by_policy(bundle, origin, row):
            return await _hold(session, bundle, row)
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
                # Its evidence comes from a run that read the origin's text (S112-06).
                outside=origin is not None and item_is_outside(origin),
            ),
        )
        mark(created, restricted)
        # A finding of a work item not to be explained in public is not either (ADR 0402).
        created.withhold_in_public = bool(origin is not None and origin.withhold_in_public)
        await default_responsible.give_by_default(session, bundle.project, created)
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
            "project_id": bundle.project.id,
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


async def open_rows_of(session: Any, item: Any, *, limit: int, started: bool = False) -> list[Any]:
    """The project's open work items other than `item`, newest first: every one, or those whose interpreter
    `started` (their neighbours read it too, ADR 0390)."""
    query = select(WorkItem).where(
        WorkItem.project_id == item.project_id, WorkItem.closed_at.is_(None), WorkItem.id != item.id
    )
    if started:
        query = query.where(WorkItem.temporal_wf_id.is_not(None))
    newest = query.order_by(WorkItem.created_at.desc(), WorkItem.id.desc()).limit(limit)
    return list((await session.execute(newest)).scalars())


async def merged_rows_of(session: Any, item: Any, *, limit: int) -> list[tuple[Any, Any]]:
    """The project's pull requests merged after `item`'s first run, the latest first, each with its work item
    (ADR 0390 §3). None before that run: `item` starts from a base branch that holds them."""
    first = select(func.min(Run.started_at)).where(Run.work_item_id == item.id).scalar_subquery()
    query = (
        select(ChangeRequest, WorkItem)
        .join(WorkItem, WorkItem.id == ChangeRequest.work_item_id)
        .where(
            ChangeRequest.project_id == item.project_id,
            ChangeRequest.work_item_id != item.id,
            ChangeRequest.state == "merged",
            ChangeRequest.merged_at > first,
        )
        .order_by(ChangeRequest.merged_at.desc(), ChangeRequest.id.desc())
        .limit(limit)
    )
    return [(row, owner) for row, owner in (await session.execute(query)).tuples()]


async def open_items_of(session: Any, item: Any) -> list[RelatedItem]:
    """The project's open work items other than `item`, newest first, as the triage reads them."""
    rows = await open_rows_of(session, item, limit=OPEN_ITEMS_MAX)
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
            # A work item filed in another project (ADR 0342) is that project's to start.
            here = item.project_id == bundle.project.id
            return {
                "status": "created",
                "work_item_key": item.tracker_key,
                "work_item_id": item.id,
                "project_id": bundle.project.id,
                "agent_ready": here and bundle.engine.auto_agent_ready(row.estimate) and not item.start_held,
                "reused": True,
            }
    return {"status": row.status, "reused": True}


def _ticket_body(
    row: Finding, origin: WorkItem | None, public_url: str, slug: str, project: str | None = None
) -> str:
    return "\n".join(
        [
            "## Origin",
            *([f"- Project: `{project}`"] if project else []),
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


async def _worded_alike(
    session: Any, bundle: Any, row: Finding, signature: dict[str, float]
) -> Finding | None:
    """The first finding of the project worded like `row` by the bag of words (`findings.dedupe_threshold`).

    A held finding is one too (ADR 0343): its repeat is one more occurrence, not a second held finding."""
    threshold = bundle.engine.dedupe_threshold()
    candidates = (
        await session.execute(
            select(Finding).where(
                Finding.project_id == bundle.project.id,
                Finding.id != row.id,
                Finding.status.in_(["created", "pending", "held"]),
            )
        )
    ).scalars()
    for candidate in candidates:
        other = embed(f"{candidate.title} {candidate.evidence} {candidate.suggested_fix or ''}")
        if cosine(signature, other) >= threshold:
            return cast(Finding, candidate)
    return None


def _held_by_policy(bundle: Any, origin: WorkItem | None, row: Finding) -> bool:
    """Whether the policy holds `row` for a digest (ADR 0343); never one a marked work item found."""
    if origin is not None and is_marked(origin):
        return False
    return bool(bundle.engine.holds_finding(row.type, row.severity))


async def _hold(session: Any, bundle: Any, row: Finding) -> dict[str, Any]:
    """Keep `row` `held` (ADR 0343); once the project holds `digest_size` findings, file them all as one
    digest work item. Its answer is then a `created` one, which `FindingsTriage` starts as any other."""
    row.status = "held"
    await persist_event(
        session,
        EventType.FINDING_HELD,
        project_id=bundle.project.id,
        project_slug=bundle.slug,
        subject=row.id,
        finding_id=row.id,
        severity=row.severity,
    )
    await session.flush()
    held = list(
        (
            await session.execute(
                select(Finding)
                .where(Finding.project_id == bundle.project.id, Finding.status == "held")
                .order_by(Finding.created_at, Finding.id)
            )
        )
        .scalars()
        .all()
    )
    if len(held) < bundle.engine.digest_size():
        await session.commit()
        return {"status": "held", "held": len(held), "digest_size": bundle.engine.digest_size()}
    return await _file_digest(session, bundle, held)


async def _file_digest(session: Any, bundle: Any, held: list[Finding]) -> dict[str, Any]:
    """One work item for the held findings (ADR 0343): each one's title, type, severity, origin, evidence and
    suggested fix, in the order they were found. Every one of them is then `created`, with this work item."""
    found_in = list(
        (
            await session.execute(
                select(WorkItem).where(
                    WorkItem.id.in_([f.origin_work_item_id for f in held if f.origin_work_item_id])
                )
            )
        ).scalars()
    )
    origins = {item.id: item.tracker_key for item in found_in}
    stranger = any(item_is_outside(item) for item in found_in)
    title = f"{len(held)} small findings held for one pass"
    body = _digest_body(held, origins)
    types = sorted({f.type for f in held})
    labels = ["finding", "finding-digest", "source:agent", "needs-triage"]
    labels += [f"type:{kind}" for kind in types]
    if tracker_owns_items(bundle.adapters.tracker):
        key = await bundle.adapters.tracker.create_item(NewItem(title=title, body=body, labels=labels))
    else:
        key = await internal_ticket_key(session, bundle)
    created = await new_work_item(
        session,
        bundle.project,
        WorkItemBirth(
            tracker_key=key,
            title=title,
            body=body,
            size=None,
            risk="low",
            labels=tuple(labels),
            initiated_by=initiator("finding", held[0].id),
            outside=stranger,
        ),
    )
    await default_responsible.give_by_default(session, bundle.project, created)
    for finding in held:
        finding.status = "created"
        finding.created_work_item_id = created.id
        await persist_event(
            session,
            EventType.FINDING_CREATED,
            project_id=bundle.project.id,
            project_slug=bundle.slug,
            subject=finding.id,
            finding_id=finding.id,
            work_item_key=key,
            severity=finding.severity,
            digest=True,
        )
    # As for a single finding (#744): the work item exists, a retry must find its findings `created`.
    await session.commit()
    return {
        "status": "created",
        "work_item_key": key,
        "work_item_id": created.id,
        "project_id": bundle.project.id,
        "agent_ready": bundle.engine.auto_agent_ready(None),
        "digest": len(held),
    }


#: The longest evidence a digest keeps of one finding; the finding itself keeps all of it.
DIGEST_EVIDENCE_MAX_CHARS = 1500


def _digest_body(held: list[Finding], origins: dict[str, str]) -> str:
    lines = [
        "Findings the project's policy holds rather than files one by one",
        "(`findings.hold_severities`, ADR 0343), gathered here to be judged and fixed in one pass.",
        "Each keeps its own page under *Findings*.",
    ]
    for number, finding in enumerate(held, start=1):
        origin = origins.get(finding.origin_work_item_id or "", "—")
        evidence = finding.evidence[:DIGEST_EVIDENCE_MAX_CHARS]
        lines += [
            "",
            f"## {number}. {finding.title}",
            f"- Type: `{finding.type}` · Severity: `{finding.severity}` · Found in: {origin}",
            f"- Occurrences: {finding.occurrences}",
            "",
            "```",
            evidence,
            "```",
        ]
        if finding.suggested_fix:
            lines += ["", f"Suggested fix: {finding.suggested_fix}"]
    return "\n".join(lines)


async def _platform_home(session: Any, bundle: Any, row: Finding) -> Any | None:
    """The bundle of the project a `platform` finding is filed in (ADR 0342), or `None` to file it here.

    Only a `platform` finding moves, only to a project of the same organisation that the policy names
    (`findings.platform_project`), and never one a restricted work item found: its content stays with the
    readers of that work item (ADR 0114). A name that matches no project is logged and the finding stays."""
    if row.type != FindingType.PLATFORM:
        return None
    slug = bundle.engine.platform_project()
    if not slug or slug == bundle.slug:
        return None
    origin = await session.get(WorkItem, row.origin_work_item_id) if row.origin_work_item_id else None
    if origin is not None and is_marked(origin):
        return None
    target = (
        await session.execute(
            select(Project).where(Project.org_id == bundle.project.org_id, Project.slug == slug)
        )
    ).scalar_one_or_none()
    if target is None:
        activity.logger.warning(
            "platform finding %s stays in %s: no project `%s` in its organisation", row.id, bundle.slug, slug
        )
        return None
    return await project_bundle(session, target.id)


async def _file_in_platform_project(session: Any, bundle: Any, home: Any, row: Finding) -> dict[str, Any]:
    """`row`, a `platform` finding of `bundle`'s project, filed in `home`'s (ADR 0342): one more occurrence of
    an open work item there that it repeats, else a new work item there, never started by itself. The work
    item it was found in is told where it went."""
    origin = await session.get(WorkItem, row.origin_work_item_id) if row.origin_work_item_id else None
    same = await _same_as_an_open_item(session, home.project.id, row)
    if same is not None:
        return await _file_as_duplicate(session, home, row, same.finding, same.item, same.key)
    found_in = f"{bundle.org_slug}:{bundle.slug}"
    body = _ticket_body(row, origin, await console_base(bundle), bundle.slug, project=found_in)
    labels = [
        "finding",
        "source:agent",
        f"type:{row.type}",
        f"severity:{row.severity}",
        "needs-triage",
        f"found-in:{bundle.slug}",
    ]
    if tracker_owns_items(home.adapters.tracker):
        key = await home.adapters.tracker.create_item(
            NewItem(title=f"[{row.type}] {row.title}", body=body, labels=labels)
        )
    else:
        key = await internal_ticket_key(session, home)
    created = await new_work_item(
        session,
        home.project,
        WorkItemBirth(
            tracker_key=key,
            title=row.title,
            body=body,
            size=row.estimate,
            risk="high" if row.severity == "critical" else "low",
            labels=tuple(labels),
            initiated_by=initiator("finding", row.id),
            outside=origin is not None and item_is_outside(origin),
        ),
    )
    await default_responsible.give_by_default(session, home.project, created)
    row.created_work_item_id = created.id
    row.status = "created"
    filed_in = f"{home.org_slug}:{home.slug}"
    await persist_event(
        session,
        EventType.FINDING_CREATED,
        project_id=bundle.project.id,
        project_slug=bundle.slug,
        subject=row.id,
        finding_id=row.id,
        work_item_key=key,
        severity=row.severity,
        filed_in=filed_in,
    )
    notified: bool | None = None
    if home.engine.notify_finding(row.severity):
        notified = await tell_project(
            session,
            home,
            notice_events.FINDING_RECORDED,
            row.id,
            title=f"Finding {row.severity} — {key}",
            line=row.title,
            path="findings",
            severity="error" if row.severity == "critical" else "warning",
            level=row.severity,
            item=None,
        )
    # Committed before the courtesy below, as a finding filed here is (#744).
    await session.commit()
    told: bool | None = None
    if origin is not None:
        try:
            await tracker_for(bundle, origin).comment(
                origin.tracker_key,
                f"<!-- tranibor:finding -->\nPlatform finding filed in `{filed_in}` during this work item: "
                f"{key} ({row.severity}).",
            )
            told = True
        except Exception as exc:
            activity.logger.warning("finding %s NOT told to %s: %s", key, origin.tracker_key, exc)
            told = False
    return {
        "status": "created",
        "work_item_key": key,
        "work_item_id": created.id,
        # Started by the people of the project it was filed in, not by this project's triage.
        "agent_ready": False,
        "filed_in": filed_in,
        "linked": told,
        "notified": notified,
    }


@activity.defn(name="finding_quality_ratio")
async def finding_quality_ratio(payload: dict[str, Any]) -> dict[str, Any]:
    """False-positive rate over 30 days: beyond the threshold, the `implement` prompt needs a review."""
    from datetime import timedelta

    async with db() as session:
        bundle = await project_bundle(session, await project_key(session, payload))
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
