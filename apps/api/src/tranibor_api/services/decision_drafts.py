# SPDX-License-Identifier: Apache-2.0
"""A person's client prepares their decision; the person decides (ADR 0163).

A request waits for a person (ADR 0035 point 5, ADR 0153). Through the MCP door their client — Claude Code,
an assistant reached from claude.ai — reads that request and deposits a DRAFT of its decision on the row
(`human_requests.draft`). A draft decides nothing: the request keeps waiting, nothing reaches the workflow's
interpreter, no `workitem.decision` is written. The person takes it into the decision's form in the console,
or discards it; the decision is the one route's, `POST /work-items/{id}/decisions`, under their session.

Why on the request and not a `ConversationAction` (S63-10): that row belongs to a conversation the door's
client does not have, its confirmation calls a source through the broker while a decision must stay on the
one decision route, and its life is a day where a request waits as long as its step (ADR 0163 point 5).

"The caller's own request" (point 3): waiting, on a work item the person may read (ADR 0114), in a project
where they hold `item:decide`, that ADR 0153's rules let them answer THEMSELVES — never through an
organisation administrator's override. Anything else is not found.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import jsonschema
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import HumanRequest, Organization, Project, WorkItem
from ..knowledge.marked import readable_ids
from ..rbac import Permission, Principal
from .approver_facts import SoleMember
from .human_assignee import assignee_of_the_request, assignees_of_requests, sla_passed, step_verdict
from .spaces import listed

#: What a draft may propose, by the request's kind (the decision route's own rules, `post_decision`).
KINDS: dict[str, tuple[str, ...]] = {
    "approval": ("approve", "reject"),
    "scope_change": ("approve", "reject"),
    "question": ("answer",),
    "task": ("complete", "reject"),
}
SUMMARY_CHARS = 300
TEXT_CHARS = {"answer": 20_000, "reason": 2_000, "note": 2_000}
#: How many waiting requests `own_requests` filters at once (one batch of queries each, #2285 follow-up).
ANSWERABLE_SLICE = 200


class DraftRefused(Exception):  # noqa: N818 - a refusal told to the client, not a failure
    """Why a draft is not deposited, in words the client can act on."""


@dataclass(frozen=True, slots=True)
class OwnRequest:
    """A waiting request the person may answer themselves, with what it belongs to."""

    request: HumanRequest
    item: WorkItem
    project: Project
    org: str


async def may_answer(
    session: AsyncSession, principal: Principal, item: WorkItem, project: Project, org: str, row: HumanRequest
) -> str:
    """`ok` (the person answers it themselves), `override` (an organisation administrator the step is not
    addressed to) or `refused` — the decision route's verdict, rank included. A personal installation's one
    person answers a step addressed to a group themselves (ADR 0242 §3)."""
    if not principal.can(Permission.ITEM_DECIDE, org, project.slug):
        return "refused"
    assignee = await assignee_of_the_request(session, item, row)
    verdict, _ = await step_verdict(
        session, principal, org, project.org_id, assignee, after_sla=sla_passed(row)
    )
    return verdict


@dataclass(frozen=True, slots=True)
class WaitingName:
    """What a waiting request is called. NOT CHECKED: it is matched against what a person typed, and only
    what `own_requests` then gives back for its id may be shown, counted or hinted at."""

    request_id: str
    project_id: str
    key: str
    title: str
    item_title: str


def _waiting(
    principal: Principal,
    *columns: Any,
    work_item_id: str | None = None,
    org_id: str | None = None,
    org_slug: str | None = None,
    project_slug: str | None = None,
) -> Any:
    """`columns` of the requests that wait in the person's organisations, oldest first."""
    orgs = sorted(set(principal.org_roles) | {key.split("/", 1)[0] for key in principal.project_roles})
    query = (
        select(*columns)
        .select_from(HumanRequest)
        .join(WorkItem, HumanRequest.work_item_id == WorkItem.id)
        .join(Project, HumanRequest.project_id == Project.id)
        .join(Organization, Project.org_id == Organization.id)
        .where(HumanRequest.decided_at.is_(None), Organization.slug.in_(orgs), listed())
        .order_by(HumanRequest.requested_at, HumanRequest.id)
    )
    if work_item_id is not None:
        query = query.where(WorkItem.id == work_item_id)
    if org_id is not None:  # before the limit: another organisation's backlog never crowds this one out
        query = query.where(Project.org_id == org_id)
    if org_slug is not None:
        query = query.where(Organization.slug == org_slug)
    if project_slug is not None:
        query = query.where(Project.slug == project_slug)
    return query


async def waiting_names(
    session: AsyncSession,
    principal: Principal,
    *,
    work_item_id: str | None = None,
    org_id: str | None = None,
    project_slug: str | None = None,
) -> list[WaitingName]:
    """The names of the waiting requests, oldest first, without their payloads nor their work items' content:
    a long backlog is searched whole for the price of its names."""
    query = _waiting(
        principal,
        HumanRequest.id,
        HumanRequest.project_id,
        WorkItem.tracker_key,
        HumanRequest.payload["title"].as_string(),
        WorkItem.title,
        work_item_id=work_item_id,
        org_id=org_id,
        project_slug=project_slug,
    )
    return [
        WaitingName(request_id, project_id, key, title or item_title, item_title)
        for request_id, project_id, key, title, item_title in (await session.execute(query)).all()
    ]


async def own_requests(
    session: AsyncSession,
    principal: Principal,
    *,
    work_item_id: str | None = None,
    org_id: str | None = None,
    org_slug: str | None = None,
    project_slug: str | None = None,
    request_ids: Sequence[str] | None = None,
    limit: int = 50,
) -> list[OwnRequest]:
    """The waiting requests the person may answer themselves, oldest first; `request_ids`: among these."""
    if not (principal.org_roles or principal.project_roles):
        return []
    query = _waiting(
        principal,
        HumanRequest,
        WorkItem,
        Project,
        Organization.slug,
        work_item_id=work_item_id,
        org_id=org_id,
        org_slug=org_slug,
        project_slug=project_slug,
    )
    if request_ids is not None:
        query = query.where(HumanRequest.id.in_(request_ids))
    rows = [
        OwnRequest(row, item, project, org)
        for row, item, project, org in (await session.execute(query)).all()
    ]
    found: list[OwnRequest] = []
    alone = SoleMember(session, principal)
    # The same three filters as one request at a time (`may_answer`, then `readable`), each applied to a
    # slice of the list at once: a long inbox costs a few queries per slice, not a few per request.
    for start in range(0, len(rows), ANSWERABLE_SLICE):
        candidates = [
            own
            for own in rows[start : start + ANSWERABLE_SLICE]
            if principal.can(Permission.PROJECT_READ, own.org, own.project.slug)
            and principal.can(Permission.ITEM_DECIDE, own.org, own.project.slug)
        ]
        assignees = await assignees_of_requests(session, [(own.item, own.request) for own in candidates])
        # `step_verdict`, as `may_answer`: a personal installation's one person answers a step addressed to
        # a group themselves (ADR 0242 §3); it reads the database only for such a step.
        answerable: list[OwnRequest] = []
        for own, assignee in zip(candidates, assignees, strict=True):
            verdict, _ = await step_verdict(
                session,
                principal,
                own.org,
                own.project.org_id,
                assignee,
                after_sla=sla_passed(own.request),
                alone=alone,
            )
            if verdict == "ok":
                answerable.append(own)
        seen: set[str] = set()
        for oid in sorted({own.project.org_id for own in answerable}):
            items = [own.item for own in answerable if own.project.org_id == oid]
            seen |= await readable_ids(session, principal, items, oid)
        for own in answerable:
            if own.item.id not in seen:
                continue  # the request is the run's content (ADR 0114)
            found.append(own)
            if len(found) >= limit:
                return found
    return found


def _text(arguments: dict[str, Any], key: str) -> str | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise DraftRefused(f"`{key}` must be a string")
    value = value.strip()
    if len(value) > TEXT_CHARS[key]:
        raise DraftRefused(f"`{key}` is longer than {TEXT_CHARS[key]} characters")
    return value or None


def _values(row: HumanRequest, values: object) -> dict[str, Any]:
    """A task's values: no key outside its form, each value valid for its property; required fields may be
    left for the person (a draft is partial by nature)."""
    if values is None:
        return {}
    if not isinstance(values, dict):
        raise DraftRefused("`values` must be an object of the task's form fields")
    form = dict((row.payload or {}).get("form") or {})
    properties = dict(form.get("properties") or {})
    outside = sorted(set(values) - set(properties))
    if outside:
        raise DraftRefused(f"not in the task's form: {', '.join(outside)}")
    partial = {**form, "required": []}
    errors = sorted(
        jsonschema.Draft202012Validator(partial).iter_errors(values), key=lambda error: list(error.path)
    )
    if errors:
        where = ".".join(str(part) for part in errors[0].path) or "values"
        raise DraftRefused(f"`{where}`: {errors[0].message}")
    return dict(values)


def summary_of(kind: str, answer: str | None, reason: str | None, values: dict[str, Any]) -> str:
    detail = answer or reason or (json.dumps(values, ensure_ascii=False) if values else "")
    text = f"{kind}: {detail}" if detail else kind
    return text if len(text) <= SUMMARY_CHARS else text[: SUMMARY_CHARS - 1] + "..."


def draft_of(row: HumanRequest, arguments: dict[str, Any], *, by: str, via: dict[str, Any]) -> dict[str, Any]:
    """The draft the arguments propose for this request, checked; `DraftRefused` otherwise."""
    allowed = KINDS.get(row.kind, ())
    kind = arguments.get("kind")
    if kind not in allowed:
        raise DraftRefused(
            f"a {row.kind} request takes a draft of kind {' or '.join(f'`{k}`' for k in allowed)}, "
            f"not `{kind}`"
        )
    answer, reason, note = _text(arguments, "answer"), _text(arguments, "reason"), _text(arguments, "note")
    if kind == "answer" and not answer:
        raise DraftRefused("an `answer` draft carries the `answer`")
    values = _values(row, arguments.get("values")) if kind == "complete" else {}
    if kind != "complete" and arguments.get("values") is not None:
        raise DraftRefused("only a `complete` draft carries `values`")
    return {
        "kind": kind,
        "answer": answer if kind == "answer" else None,
        "reason": reason if kind == "reject" else None,
        "values": values if kind == "complete" else None,
        "note": note,
        "summary": summary_of(kind, answer if kind == "answer" else None, reason, values),
        "by": by,
        "via": via,
        "at": utcnow().isoformat(),
    }


def deposit(row: HumanRequest, draft: dict[str, Any]) -> None:
    """One draft per request: a new one replaces it; a decided request takes none."""
    if row.decided_at is not None:
        raise DraftRefused("this request has already been decided")
    row.draft = draft


def compared(draft: dict[str, Any] | None, kind: str, body: dict[str, Any]) -> str | None:
    """What the decision's audit says of a draft (ADR 0163 point 7): `same`, `changed`, or `None`."""
    if not draft:
        return None
    same = draft.get("kind") == kind
    if kind == "answer":
        same = same and (draft.get("answer") or "") == (body.get("answer") or "")
    elif kind == "complete":
        same = same and (draft.get("values") or {}) == (body.get("values") or {})
    return "same" if same else "changed"
