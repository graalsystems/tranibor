# SPDX-License-Identifier: Apache-2.0
"""Normalization of GitHub webhooks into `InboundEvent`, and the `/tranibor ...` commands.

This is where the tracker becomes an interface: a moved card or a label that was set become
events the orchestrator understands.

The `/tranibor ...` comments (and, until 0.32.0, the former `/choregos ...`, ADR 0226) are PARSED
into `HUMAN_DECISION`, but the orchestrator translates
them into nothing: no decision goes through them (#138). A tracker login is not a Tranibor
principal: no rights, no recent authentication, no gesture checks. Wiring them up will mean
resolving that login to a user and going through `extensions.check_gesture`.
"""

from __future__ import annotations

import re
from typing import Any

from tranibor_contracts import InboundEvent, InboundEventType, wire

from ..forge_events import (
    CHECK_COMPLETED,
    CI_FAILED,
    CI_STARTED,
    CI_SUCCEEDED,
    PR_CLOSED,
    PR_MERGED,
    PR_OPENED,
    PR_REVIEW_SUBMITTED,
    PR_SYNCHRONIZED,
    forge_events,
)
from .assignees import commenter_fields, event_fields, ids_of, instance_of_page

#: `/tranibor <verb>`, or the former `/choregos <verb>`: a comment written before the upgrade, or by a person
#: who still types the former word, is the same command (ADR 0226, R9c).
COMMAND_RE = re.compile(
    rf"^\s*/(?:{'|'.join(wire.COMMAND_WORDS)})\s+"
    r"(?P<verb>approve|reject|answer|scope|pause|resume|stop)\b(?P<rest>.*)$",
    re.I | re.M,
)


def parse_command(body: str) -> dict[str, Any] | None:
    """`/tranibor approve`, `/tranibor reject <reason>`, `/tranibor answer <text>`… (or `/choregos …`)."""
    match = COMMAND_RE.search(body or "")
    if match is None:
        return None
    verb = match.group("verb").lower()
    rest = match.group("rest").strip()
    return {"verb": verb, "argument": rest}


def _repo_slug(payload: dict[str, Any]) -> str | None:
    repo = payload.get("repository", {}) or {}
    full_name = repo.get("full_name")
    return str(full_name) if full_name else None


def _project_slug(payload: dict[str, Any]) -> str | None:
    full = _repo_slug(payload)
    return full.split("/")[-1] if full else None


def _issue_key(payload: dict[str, Any], issue: dict[str, Any]) -> str:
    return f"{_repo_slug(payload)}#{issue.get('number')}"


def parse_github_event(event_name: str, delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    """Translates a GitHub webhook into zero, one or several `InboundEvent`."""
    handler = _HANDLERS.get(event_name)
    if handler is None:
        return []
    return handler(delivery_id, payload)


def _base(
    delivery_id: str, payload: dict[str, Any], key: str | None, actor_field: str = "sender"
) -> dict[str, Any]:
    sender = payload.get(actor_field, {}) or {}
    return {
        "source": "github",
        "delivery_id": delivery_id,
        "project_slug": _project_slug(payload),
        "work_item_key": key,
        "actor": sender.get("login"),
    }


def _issues(delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    issue = payload.get("issue", {})
    key = _issue_key(payload, issue)
    action = payload.get("action")
    labels = [label.get("name") for label in issue.get("labels", []) if label.get("name")]
    common = _base(delivery_id, payload, key)
    body = {
        "title": issue.get("title"),
        "body": issue.get("body") or "",
        "url": issue.get("html_url"),
        "labels": labels,
        "state": issue.get("state"),
        "reporter": (issue.get("user") or {}).get("login"),
        # Who it is assigned to, by numeric id, on the instance the repository lives on (ADR 0247 §8).
        **event_fields(
            instance_of_page(
                "github", (payload.get("repository") or {}).get("html_url"), _repo_slug(payload)
            ),
            ids_of(issue.get("assignees")),
            changed=action in {"assigned", "unassigned"},
        ),
    }
    if action == "opened":
        return [InboundEvent(type=InboundEventType.ITEM_CREATED, payload=body, **common)]
    if action == "closed":
        return [InboundEvent(type=InboundEventType.ITEM_CLOSED, payload=body, **common)]
    if action in {"labeled", "unlabeled"}:
        label = (payload.get("label") or {}).get("name")
        return [
            InboundEvent(
                type=InboundEventType.ITEM_LABELED,
                payload={**body, "label": label, "removed": action == "unlabeled"},
                **common,
            )
        ]
    if action == "reopened":
        # The issue is open again: an ended work item's decisions were not right (ADR 0121 §6).
        reopened = {**body, "reopened": True}
        return [InboundEvent(type=InboundEventType.ITEM_UPDATED, payload=reopened, **common)]
    return [InboundEvent(type=InboundEventType.ITEM_UPDATED, payload=body, **common)]


def _issue_comment(delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    if payload.get("action") == "deleted":
        return []
    issue = payload.get("issue", {})
    comment = payload.get("comment", {}) or {}
    key = _issue_key(payload, issue)
    common = _base(delivery_id, payload, key)
    body = comment.get("body") or ""
    command = parse_command(body)
    events = [
        InboundEvent(
            type=InboundEventType.ITEM_COMMENTED,
            payload={
                "body": body,
                "author": (comment.get("user") or {}).get("login"),
                "url": comment.get("html_url"),
            },
            **common,
        )
    ]
    if command:
        events.append(
            InboundEvent(
                type=InboundEventType.HUMAN_DECISION,
                payload={
                    "verb": command["verb"],
                    "argument": command["argument"],
                    "channel": "tracker",
                    "by": (comment.get("user") or {}).get("login"),
                    # Its author's numeric id and the instance it is an id of (github.com, or a GitHub
                    # Enterprise Server by its repository's address): never the login.
                    **commenter_fields(
                        instance_of_page(
                            "github", (payload.get("repository") or {}).get("html_url"), _repo_slug(payload)
                        ),
                        comment.get("user"),
                    ),
                },
                **common,
            )
        )
    return events


def _projects_v2_item(delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    """A card move: as much a human decision as a state change."""
    changes = payload.get("changes", {}) or {}
    field_value = changes.get("field_value", {}) or {}
    item = payload.get("projects_v2_item", {}) or {}
    content_key = item.get("content_node_id")
    key = payload.get("work_item_key") or content_key
    common = _base(delivery_id, payload, key)
    if field_value.get("field_name") in {"Status", "Statut"}:
        return [
            InboundEvent(
                type=InboundEventType.ITEM_MOVED,
                payload={
                    "field": field_value.get("field_name"),
                    "from_status": (field_value.get("from") or {}).get("name"),
                    "to_status": (field_value.get("to") or {}).get("name"),
                    "project_number": (payload.get("projects_v2_item", {}) or {}).get("project_node_id"),
                },
                **common,
            )
        ]
    return [InboundEvent(type=InboundEventType.ITEM_UPDATED, payload={"changes": changes}, **common)]


def _pull_request(delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    pr = payload.get("pull_request", {}) or {}
    action = payload.get("action")
    key = _work_item_from_branch(pr.get("head", {}).get("ref", ""), payload)
    common = _base(delivery_id, payload, key)
    body = {
        "number": pr.get("number"),
        "pr_url": pr.get("html_url"),
        "sha": (pr.get("head") or {}).get("sha"),
        "base": (pr.get("base") or {}).get("ref"),
        "head": (pr.get("head") or {}).get("ref"),
        "draft": pr.get("draft"),
        "labels": [label.get("name") for label in pr.get("labels", [])],
        "merged": pr.get("merged", False),
        # The commit the merge made, and the repository the pull request is in: a webhook matches
        # `(repository, head)` against the work item's change set (ADR 0275 §9).
        "merge_sha": pr.get("merge_commit_sha"),
        "repository": _repo_slug(payload),
    }
    if action == "opened":
        return forge_events(PR_OPENED, payload=body, **common)
    if action == "synchronize":
        return forge_events(PR_SYNCHRONIZED, payload=body, **common)
    if action == "closed":
        kind = PR_MERGED if pr.get("merged") else PR_CLOSED
        return forge_events(kind, payload=body, **common)
    return []


def _pull_request_review(delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    review = payload.get("review", {}) or {}
    pr = payload.get("pull_request", {}) or {}
    key = _work_item_from_branch((pr.get("head") or {}).get("ref", ""), payload)
    common = _base(delivery_id, payload, key)
    return forge_events(
        PR_REVIEW_SUBMITTED,
        payload={
            "state": (review.get("state") or "").lower(),
            "reviewer": (review.get("user") or {}).get("login"),
            "body": review.get("body") or "",
            "pr_url": pr.get("html_url"),
            "number": pr.get("number"),
            "head": (pr.get("head") or {}).get("ref"),
            "repository": _repo_slug(payload),
        },
        **common,
    )


def _check_suite(delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    suite = payload.get("check_suite", payload.get("check_run", {})) or {}
    if payload.get("action") not in {"completed", None}:
        return []
    prs = suite.get("pull_requests", []) or []
    head_branch = suite.get("head_branch", "")
    key = _work_item_from_branch(head_branch, payload)
    common = _base(delivery_id, payload, key)
    return forge_events(
        CHECK_COMPLETED,
        payload={
            "conclusion": suite.get("conclusion"),
            "sha": suite.get("head_sha"),
            "branch": head_branch,
            "pr_numbers": [pr.get("number") for pr in prs],
            "url": suite.get("html_url"),
            "repository": _repo_slug(payload),
        },
        **common,
    )


#: A workflow run's `conclusion`s that do not block a merge: GitHub treats `neutral` and `skipped` as passing.
PASSING_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})


def _workflow_run(delivery_id: str, payload: dict[str, Any]) -> list[InboundEvent]:
    """`workflow_run` (GitHub Actions): `requested` and `in_progress` are a start, `completed` a success
    or a failure by its conclusion. `run_attempt` is in the payload: a rerun of the same run is a new
    attempt, not a duplicate."""
    run = payload.get("workflow_run", {}) or {}
    action = payload.get("action")
    if action == "completed":
        kind = CI_SUCCEEDED if run.get("conclusion") in PASSING_CONCLUSIONS else CI_FAILED
    elif action in {"requested", "in_progress"}:
        kind = CI_STARTED
    else:
        return []
    head_branch = run.get("head_branch") or ""
    key = _work_item_from_branch(head_branch, payload)
    common = _base(delivery_id, payload, key)
    return forge_events(
        kind,
        payload={
            "run_id": run.get("id"),
            "run_attempt": run.get("run_attempt"),
            "workflow": run.get("name"),
            "conclusion": run.get("conclusion"),
            "sha": run.get("head_sha"),
            "branch": head_branch,
            "event": run.get("event"),
            "pr_numbers": [pr.get("number") for pr in run.get("pull_requests", []) or []],
            "url": run.get("html_url"),
            "repository": _repo_slug(payload),
        },
        **common,
    )


BRANCH_KEY_RE = re.compile(r"choregos/(?P<number>\d+)")


def _work_item_from_branch(branch: str, payload: dict[str, Any]) -> str | None:
    """`choregos/123-slug` designates ticket #123 of the repository."""
    match = BRANCH_KEY_RE.search(branch or "")
    if match is None:
        return None
    return f"{_repo_slug(payload)}#{match.group('number')}"


_HANDLERS = {
    "issues": _issues,
    "issue_comment": _issue_comment,
    "projects_v2_item": _projects_v2_item,
    "pull_request": _pull_request,
    "pull_request_review": _pull_request_review,
    "check_suite": _check_suite,
    "check_run": _check_suite,
    "workflow_run": _workflow_run,
}
