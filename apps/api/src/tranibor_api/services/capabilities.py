# SPDX-License-Identifier: Apache-2.0
"""An agent asks for what it lacks (ADR 0256): the judgement of one `request_capability`.

Order of judgement: a ceiling or a `deny` refuses; a capability already granted to the run is granted;
a request already made is answered as it stands (refused stays refused, pending stays pending); the
bounds refuse; otherwise a person decides, through a `capability` human request. The grant a person
gives is a row of `run_capability_grants`, read for that run only and intersected again at every call
by the readers (S91-19). Every answer leaves an audit event."""

from __future__ import annotations

import ipaddress
import re
from fnmatch import fnmatchcase
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.permissions import (
    MAX_CAPABILITY_REQUESTS_PER_RUN,
    MAX_PENDING_CAPABILITY_REQUESTS,
    CapabilityDecision,
    CapabilityRequest,
    Permissions,
    RuleSyntaxError,
    read_rule,
)
from tranibor_core import utcnow

from ..audit import record
from ..db.models import HumanRequest, Organization, Project, Run, RunCapabilityGrant, WorkItem
from .definitions import ceiling_of, effective_policy
from .human_requests import new_human_request

REQUESTED = "capability.requested"
GRANTED = "capability.granted"
EXPIRED = "capability.expired"
REFUSED = "capability.refused"
#: The kind of the human request a capability creates.
CAPABILITY_KIND = "capability"
#: Who closes a request for a run or a work item that ended, as rows written before `superseded` say it.
LEGACY_CLOSERS = frozenset({"system:run-ended", "the platform"})
_DNS_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")


def is_exact_host(name: str) -> bool:
    """A plain DNS name: no `*`, no IP literal, no port, no path (TRANIBOR-48). Only such a host is kept
    open for a person after its run, and opened in the project's policy when approved."""
    host = name.strip()
    if not host or host != host.lower() or host.endswith("."):
        return False
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        return False
    labels = host.split(".")
    return all(_DNS_LABEL.fullmatch(label) for label in labels) and not labels[-1].isdigit()


def asks_for_exact_host(payload: dict[str, Any]) -> bool:
    return payload.get("kind") == "host" and is_exact_host(str(payload.get("name") or ""))


def was_closed_by_the_platform(row: HumanRequest) -> bool:
    """A request closed because its run or its work item ended, not because a person answered it."""
    return bool((row.decision or {}).get("superseded")) or row.decided_by in LEGACY_CLOSERS


def _denied_by(permissions: Permissions | None, request: CapabilityRequest) -> str | None:
    """The `deny` rule that forbids the capability, if any.

    Only the form and the name are read here: a rule with a condition on the arguments cannot be settled
    before a call, so it is left to the call (S91-19), which reads the same rules again."""
    if permissions is None:
        return None
    for rule in permissions.deny:
        try:
            parsed = read_rule(rule)
        except RuleSyntaxError:
            continue
        if parsed.conditions:
            continue
        if _names(parsed.kind, parsed.target, parsed.name, request):
            return rule if isinstance(rule, str) else rule.match
    return None


def _names(kind: str, target: str, name: str, request: CapabilityRequest) -> bool:
    asked = request.name
    if request.kind == "host":
        return kind == "egress" and fnmatchcase(asked, target)
    if request.kind == "operation":
        if kind != "connector":
            return False
        connector, _, operation = asked.removeprefix("connector:").partition(".")
        return fnmatchcase(connector, target) and fnmatchcase(operation, name)
    if kind != "mcp":
        return False
    # A tool is `<server>/<tool>`; a bare catalogue tool has no server a rule could name, so only a rule
    # that names any server reaches it.
    server, slash, tool = asked.partition("/")
    if not slash:
        return target == "*" and fnmatchcase(asked, name)
    return fnmatchcase(server, target) and fnmatchcase(tool, name)


def _forbidden(
    request: CapabilityRequest, levels: list[tuple[str, Permissions | None]]
) -> tuple[str, str] | None:
    for level, permissions in levels:
        if (rule := _denied_by(permissions, request)) is not None:
            return level, rule
    return None


def forbidden_by_deny(
    request: CapabilityRequest, levels: list[tuple[str, Permissions | None]]
) -> tuple[str, str] | None:
    """The level and the `deny` rule that forbid the capability, if any: no person can grant it."""
    return _forbidden(request, levels)


async def _work_item_requests(session: AsyncSession, run: Run) -> list[HumanRequest]:
    return list(
        (
            await session.execute(
                select(HumanRequest).where(
                    HumanRequest.work_item_id == run.work_item_id, HumanRequest.kind == CAPABILITY_KIND
                )
            )
        )
        .scalars()
        .all()
    )


async def _earlier_requests(session: AsyncSession, run: Run) -> list[HumanRequest]:
    rows = await _work_item_requests(session, run)
    return [row for row in rows if (row.payload or {}).get("run_id") == run.id]


def _same(row: HumanRequest, request: CapabilityRequest) -> bool:
    payload = row.payload or {}
    return payload.get("kind") == request.kind and payload.get("name") == request.name


async def _answer(
    session: AsyncSession,
    run: Run,
    project: Project,
    request: CapabilityRequest,
    decision: CapabilityDecision,
    event: str,
) -> CapabilityDecision:
    await record(
        session,
        None,
        event,
        org_id=project.org_id,
        target_type="run",
        target_id=run.id,
        kind=request.kind,
        name=request.name,
        decision=decision.decision,
        reason=decision.reason,
    )
    return decision


async def judge(
    session: AsyncSession, run: Run, item: WorkItem, project: Project, request: CapabilityRequest
) -> CapabilityDecision:
    """The answer to one capability request of a run (`kind` is a `tool`, an `operation` or a `host`)."""
    policy = await effective_policy(session, project.id)
    organisation = await session.get(Organization, project.org_id)
    ceiling = ceiling_of(organisation)
    if found := _forbidden(
        request, [("ceiling", ceiling.permissions if ceiling else None), ("policy", policy.permissions)]
    ):
        level, rule = found
        reason = f"forbidden by the {level} (`deny: {rule}`): no person can grant it"
        return await _answer(
            session, run, project, request, CapabilityDecision(decision="refused", reason=reason), REFUSED
        )

    granted = (
        await session.execute(
            select(RunCapabilityGrant.id).where(
                RunCapabilityGrant.run_id == run.id,
                RunCapabilityGrant.kind == request.kind,
                RunCapabilityGrant.name == request.name,
            )
        )
    ).first()
    if granted is not None:
        return CapabilityDecision(decision="granted", reason="already granted to this run", expires="run")

    of_the_item = await _work_item_requests(session, run)
    earlier = [row for row in of_the_item if (row.payload or {}).get("run_id") == run.id]
    exact = request.kind == "host" and is_exact_host(request.name)
    # An exact host outlives its run: a later run of the work item finds the request open, and a host a
    # person refused stays refused for all of them. An expired row is never a refusal.
    for row in of_the_item if exact else earlier:
        if not _same(row, request):
            continue
        if row.decided_at is None:
            return CapabilityDecision(
                decision="pending", reason="already sent to a person", request_id=row.id
            )
        if not (row.decision or {}).get("approved") and not was_closed_by_the_platform(row):
            return await _answer(
                session,
                run,
                project,
                request,
                CapabilityDecision(
                    decision="refused", reason="a person refused this already: do not ask again"
                ),
                REFUSED,
            )
    if len(earlier) >= MAX_CAPABILITY_REQUESTS_PER_RUN:
        limit = f"a run asks for at most {MAX_CAPABILITY_REQUESTS_PER_RUN} capabilities"
        return await _answer(
            session, run, project, request, CapabilityDecision(decision="refused", reason=limit), REFUSED
        )
    open_hosts = sum(
        1 for row in of_the_item if row.decided_at is None and asks_for_exact_host(row.payload or {})
    )
    if sum(1 for row in earlier if row.decided_at is None) >= MAX_PENDING_CAPABILITY_REQUESTS or (
        exact and open_hosts >= MAX_PENDING_CAPABILITY_REQUESTS
    ):
        wait = f"{MAX_PENDING_CAPABILITY_REQUESTS} requests wait for a person: wait for an answer first"
        return await _answer(
            session, run, project, request, CapabilityDecision(decision="refused", reason=wait), REFUSED
        )

    row = new_human_request(
        work_item_id=item.id,
        project_id=project.id,
        transition_id=run.transition_id,
        kind=CAPABILITY_KIND,
        payload=_payload(run, request),
    )
    session.add(row)
    await session.flush()
    decision = CapabilityDecision(
        decision="pending",
        reason="sent to a person; carry on without it, or conclude `needs_human`",
        request_id=row.id,
    )
    return await _answer(session, run, project, request, decision, REQUESTED)


def _payload(run: Run, request: CapabilityRequest) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "kind": request.kind,
        "name": request.name,
        "reason": request.reason,
        "run_id": run.id,
    }
    if request.arguments is not None:
        payload["arguments"] = request.arguments
    return payload


async def grant(
    session: AsyncSession, row: HumanRequest, project: Project, decided_by: str | None
) -> RunCapabilityGrant | None:
    """The grant a person's approval of a `capability` request gives to its run (once)."""
    payload = row.payload or {}
    run_id = payload.get("run_id")
    if not run_id or await session.get(Run, run_id) is None:
        return None
    existing = (
        await session.execute(
            select(RunCapabilityGrant).where(
                RunCapabilityGrant.run_id == run_id,
                RunCapabilityGrant.kind == payload.get("kind"),
                RunCapabilityGrant.name == payload.get("name"),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    granted = RunCapabilityGrant(
        run_id=run_id,
        project_id=project.id,
        kind=str(payload.get("kind")),
        name=str(payload.get("name")),
        arguments=payload.get("arguments"),
        request_id=row.id,
        granted_by=decided_by,
        granted_at=utcnow(),
    )
    session.add(granted)
    await session.flush()
    return granted


async def expire_pending(session: AsyncSession, run: Run, project: Project) -> int:
    """A run that ends leaves no request waiting for it (ADR 0256 §3): each one still pending is closed as
    superseded ("the run ended", never a refusal), `capability.expired` is recorded, and the count is
    returned. A request for an exact host stays open for a person (TRANIBOR-48)."""
    rows = (
        (
            await session.execute(
                select(HumanRequest).where(
                    HumanRequest.work_item_id == run.work_item_id,
                    HumanRequest.kind == CAPABILITY_KIND,
                    HumanRequest.decided_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for row in rows:
        payload = row.payload or {}
        if payload.get("run_id") != run.id or asks_for_exact_host(payload):
            continue
        row.decided_at = utcnow()
        row.decided_by = "system:run-ended"
        why = "the run ended before a person answered"
        # `reason` stays for the agent's access page, which reads it until it has a status of its own.
        row.decision = {"approved": False, "reason": why, "superseded": why}
        await record(
            session,
            None,
            EXPIRED,
            org_id=project.org_id,
            target_type="run",
            target_id=run.id,
            kind=payload.get("kind"),
            name=payload.get("name"),
            request_id=row.id,
        )
        count += 1
    if count:
        await session.flush()
    return count
