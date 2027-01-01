# SPDX-License-Identifier: Apache-2.0
"""Inbound webhooks: signature check, dedup, normalisation, response < 500 ms.

Heavy processing does not happen here: we normalise into an `InboundEvent`, deduplicate
by `delivery_id`, and signal Temporal. Everything else is asynchronous.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Annotated, Any

from fastapi import APIRouter, Header, Path, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from tranibor_adapters.errors import AdapterError, UpstreamError
from tranibor_adapters.tracker.assignees import BY_FORGE, BY_ID
from tranibor_contracts import InboundEvent, InboundEventType, wire
from tranibor_contracts.wire import read_header
from tranibor_core import utcnow
from tranibor_core.temporal_connection import organisation_scope

from ..audit import record
from ..config import get_settings
from ..db.models import Connector, OrgConnector, Project, User, WebhookDelivery, WorkItem
from ..deps import PlatformDb, principal_for_user, resolve_project
from ..errors import ApiError, not_found, unauthorized, upstream
from ..extensions import run_inbound_hooks
from ..logging import get_logger
from ..schemas import WebhookAck
from ..security import body_digest, verify_github_signature, verify_shared_secret
from ..services import (
    WorkItemBirth,
    github_app_credentials,
    new_work_item,
    received_events,
    record_labels,
    tickets,
)
from ..services.decision_ledger import ended_issue_reopened, observe_reopening
from ..services.default_responsible import give_by_default
from ..services.initiator import initiator
from ..services.linked_accounts import commenter_link
from ..services.recurrence import restart_work_item, says_back_to_work
from ..services.routing import with_tracker
from ..services.tracker_assignee import (
    Followed,
    ForgeAssignees,
    follow_tracker_assignees,
    offer_tracker_assignee,
)
from ..services.work_item_controls import apply_control
from ..temporal import (
    InterpreterNotRunningError,
    MemoryLoopNotRunningError,
    deliver_inbound,
    get_temporal,
    interpreter_of,
    signal_memory_loop,
)
from ..tenant_host import org_base_url_of_id

router = APIRouter(tags=["webhooks"], prefix="/webhooks")
logger = get_logger("choregos.webhooks")


def json_body(body: bytes) -> dict[str, Any]:
    """A delivery's body as a JSON object; anything else is a 400, never a 500.

    An empty body is the empty object. A sender that is authenticated (a shared secret, an HMAC) may still
    send bytes that are not JSON, or JSON that is not an object (`[]`, `"x"`, `0`): the handlers read the
    payload with `.get`, so either would end as an unhandled error and a 500 the sender retries for ever.
    """
    try:
        payload = json.loads(body or b"{}")
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError are both ValueErrors
        raise ApiError(status.HTTP_400_BAD_REQUEST, "Bad request", "the body is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "Bad request", "the body must be a JSON object")
    return payload


AGENT_READY_LABEL = "agent-ready"
#: The issue events that carry the CURRENT list of its labels: `labeled` (added or removed,
#: `removed`), and `updated`: GitLab emits nothing else when a label is removed.
LABEL_STATE_EVENTS = frozenset({InboundEventType.ITEM_LABELED, InboundEventType.ITEM_UPDATED})


async def already_seen(session: Any, source: str, delivery_id: str, event_type: str, body: bytes) -> bool:
    """Dedup by (source, delivery_id): a replay restarts nothing."""
    existing = (
        await session.execute(
            select(WebhookDelivery).where(
                WebhookDelivery.source == source, WebhookDelivery.delivery_id == delivery_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return True
    session.add(
        WebhookDelivery(
            source=source,
            delivery_id=delivery_id,
            event_type=event_type,
            ts=utcnow(),
            payload_digest=body_digest(body),
        )
    )
    try:
        await session.flush()
    except IntegrityError:  # race between two replicas
        await session.rollback()
        return True
    return False


def repository_path(address: str) -> str:
    """`owner/name` of a repository, lower-cased, from any way it is written: `https://github.com/Acme/Api.git`,
    `git@github.com:acme/api.git`, `ssh://git@host/acme/api`, or the full name `acme/api` itself.

    The last two path segments: a GitLab subgroup (`a/b/c`) keeps `b/c`, as `owner/name` does on GitHub."""
    text = address.strip().removesuffix("/").removesuffix(".git").lower()
    text = text.split("://", 1)[-1].replace(":", "/")
    parts = [p for p in text.split("/") if p]
    return "/".join(parts[-2:])


def repository_names_of(project: Project) -> list[tuple[str, str]]:
    """`(name, owner/name)` of every repository the project declares, the primary first (ADR 0124).

    The primary without a `name` is named after its URL, as `ProjectDelivery.primary_name` does; read from the
    raw configuration, so that an invalid section routes nothing instead of failing the delivery."""
    from tranibor_contracts.delivery import name_of_url

    delivery = (project.config or {}).get("delivery") or {}
    primary = delivery.get("repo") or {}
    found: list[tuple[str, str]] = []
    if isinstance(primary, dict) and isinstance(primary.get("url"), str):
        found.append(
            (str(primary.get("name") or name_of_url(primary["url"])), repository_path(primary["url"]))
        )
    for other in delivery.get("repositories") or []:
        if isinstance(other, dict) and isinstance(other.get("url"), str) and other.get("name"):
            found.append((str(other["name"]), repository_path(other["url"])))
    return found


def _claims(project: Project, full_name: str) -> bool:
    wanted = repository_path(full_name)
    return any(path == wanted for _, path in repository_names_of(project))


def event_repository(event: InboundEvent) -> str | None:
    """The full repository name (`owner/name`) a GitHub or GitLab event comes from: its work item key is
    `<owner/name>#<number>`. `None` for the other sources, whose key is not a repository's."""
    key = event.work_item_key or ""
    if event.source not in {"github", "gitlab"}:
        return None
    # A forge event names its repository in its payload, whatever its branch is called (ADR 0275 §9).
    full = key.rsplit("#", 1)[0] if "#" in key else str((event.payload or {}).get("repository") or "")
    return full if "/" in full else None


async def project_for(session: Any, slug_or_repo: str | None) -> Project | None:
    """The project an event targets: by its slug if that is unique, by its repository otherwise.

    Two organisations can have a project `billing-api`; taking "the first" routed one tenant's
    event to the other. The full repository name (`owner/repo`) removes the ambiguity, matched against
    the primary repository and the other ones (ADR 0124) of each; without it, a slug present twice routes
    nothing, and says so. A repository no project holds under that slug (`tranibor-agents` in the project
    `tranibor`) is looked for among the declared repositories: when exactly one project holds it, it
    routes; when several do, nothing is routed, and it is said.
    """
    if not slug_or_repo:
        return None
    slug = slug_or_repo.rsplit("/", 1)[-1]
    full = "/" in slug_or_repo
    rows = [
        r
        for r in (await session.execute(select(Project).where(Project.slug == slug))).scalars()
        if isinstance(r, Project)
    ]
    if len(rows) > 1 and full:
        rows = [r for r in rows if _claims(r, slug_or_repo)]
    if rows and full:
        # A slug is unique per organisation only: when an organisation claimed the owner's installation, a
        # project of another one that merely shares the repository's name receives nothing (#2764).
        rows = await _of_the_claiming_organisations(session, slug_or_repo, rows)
    if len(rows) == 1:
        return rows[0]
    if not rows and full:
        return await _project_holding(session, slug_or_repo)
    if rows:
        logger.warning("ambiguous event between several projects, not routed", slug=slug_or_repo)
    return None


async def _project_holding(session: Any, full_name: str) -> Project | None:
    """The one live project that declares the repository `owner/name`, as primary or as another one."""
    from sqlalchemy import String, cast

    name = repository_path(full_name).rsplit("/", 1)[-1]
    candidates = (
        await session.execute(
            select(Project).where(
                Project.status != "archived", cast(Project.config, String).ilike(f"%{name}%")
            )
        )
    ).scalars()
    holders = [p for p in candidates if isinstance(p, Project) and _claims(p, full_name)]
    holders = await _of_the_claiming_organisations(session, full_name, holders)
    if len(holders) > 1:
        logger.warning("repository held by several projects, not routed", repository=full_name)
    return holders[0] if len(holders) == 1 else None


async def _of_the_claiming_organisations(
    session: Any, full_name: str, holders: list[Project]
) -> list[Project]:
    """The holders whose organisation claimed the App installation on the repository's owner (ADR 0073).

    A declared URL is only a claim written by the project: when an organisation has claimed the owner's
    installation, a project of another organisation declaring the same repository does not receive its events.
    When no organisation claimed it (a token connector, no App), the declarations alone decide, as before."""
    from ..db.models import GitHubInstallation
    from ..db.session import in_platform_scope

    owner = repository_path(full_name).split("/", 1)[0]
    async with in_platform_scope(session):
        rows = await session.execute(
            select(GitHubInstallation.org_id).where(
                GitHubInstallation.account_key == owner,
                GitHubInstallation.org_id.is_not(None),
                GitHubInstallation.suspended_at.is_(None),
            )
        )
        claimed = set(rows.scalars())
    return [p for p in holders if p.org_id in claimed] if claimed else holders


def _host(url: Any) -> str:
    """The host of an address, lowercased; empty for anything that is not one."""
    from urllib.parse import urlsplit

    return (urlsplit(url).hostname or "").lower() if isinstance(url, str) else ""


async def _jira_project_for(session: Any, payload: dict[str, Any]) -> tuple[Project | None, bool]:
    """The project a Jira delivery is for, by its tracker connector's `project_key`.

    A Jira project key (`XXX` in `XXX-42`) is not the Tranibor project's slug: routing by the slug
    dropped every event of a project named otherwise, with a log line as the only trace. Two
    projects whose connectors hold the same key are told apart by the Jira site the issue lives on
    (`issue.self`); if that does not settle it, nothing is routed. Returns the project and whether a
    connector decided: `(None, False)` lets the caller fall back to the slug, `(None, True)` does not.
    """
    issue = payload.get("issue") if isinstance(payload, dict) else None
    if not isinstance(issue, dict):
        return None, False
    key = issue.get("key")
    if not isinstance(key, str) or "-" not in key:
        return None, False
    prefix = key.rsplit("-", 1)[0].upper()
    rows = (
        await session.execute(
            select(Connector, Project)
            .join(Project, Project.id == Connector.project_id)
            # An archived project keeps its connector, but no longer takes deliveries: holding the
            # same key as its successor, it made the routing ambiguous and nothing was routed.
            .where(Connector.kind == "tracker", Connector.type == "jira", Project.status != "archived")
        )
    ).all()
    matches = [
        (connector, project)
        for connector, project in rows
        if str((connector.config or {}).get("project_key", "")).upper() == prefix
    ]
    if len(matches) > 1 and (site := _host(issue.get("self"))):
        matches = [m for m in matches if _host((m[0].config or {}).get("base_url")) == site]
    if len(matches) > 1:
        matches = _by_labels(matches, issue)
    if len(matches) == 1:
        return matches[0][1], True
    if matches:
        logger.warning("jira event matches several projects, not routed", project_key=prefix)
        return None, True
    return None, False


def _by_labels(matches: list[Any], issue: dict[str, Any]) -> list[Any]:
    """Projects sharing one Jira project are told apart by labels (S59-03): an issue goes to the
    connectors whose `match_labels` it carries; one that carries none of them goes to the connectors that
    claim no label (the project that takes the rest)."""
    raw = issue.get("fields")
    fields: dict[str, Any] = raw if isinstance(raw, dict) else {}
    labels = {str(label) for label in (fields.get("labels") or []) if isinstance(label, str)}

    def claimed(match: Any) -> set[str]:
        return {str(label) for label in ((match[0].config or {}).get("match_labels") or [])}

    by_label = [m for m in matches if claimed(m) & labels]
    return by_label or [m for m in matches if not claimed(m)]


#: Verbs a tracker comment can carry. None is honoured (ADR 0102): a tracker login is not a principal.
DECISION_VERBS = frozenset({"approve", "reject", "answer", "scope"})
CONTROL_VERBS = frozenset({"pause", "resume", "stop"})
COMMAND_MARKER = wire.marker("command")


LINK_HINT = (
    "you can link your forge account from My account in the console, by signing in to the forge: an account "
    "an administrator only declared does not run commands"
)
#: The forges a comment command may come from, as the replies name them.
FORGE_NAMES = {"github": "GitHub", "gitlab": "GitLab", "forgejo": "Forgejo"}


@dataclass(frozen=True, slots=True)
class CommandAnswer:
    """What a `/tranibor pause|resume|stop` comment got: the reply posted on the ticket, and the audit
    action it leaves when the command did not run (`None`: it ran, and `apply_control` audited it)."""

    reply: str | None
    action: str | None = "tracker.command.redirected"
    reason: str = "not_linked"
    detail: dict[str, Any] = field(default_factory=dict)


async def _control_from_a_signed_comment(
    session: Any, project: Project, item: WorkItem, event: InboundEvent, verb: str, signed_by: str | None
) -> CommandAnswer:
    """Apply pause, resume or stop with the rights of the member whose forge account wrote the comment.

    Honoured only when the delivery was verified by a secret only that forge holds (`signed_by`: the GitHub
    App's HMAC, GitLab's dedicated token), and the comment's author, by their numeric id ON THE INSTANCE the
    comment was written on, is a VERIFIED linked account of a member of the project's organisation (ADR 0161,
    amendment of 2026-12-10, owner decision). A login, a username or a display name is never matched (ADR
    0102). A link an administrator only declared is refused, said on the ticket and audited
    `tracker.command.refused`; anything else gets the console link (`tracker.command.redirected`)."""
    if signed_by is None or event.source != signed_by:
        return CommandAnswer(None, reason="not_signed")
    by_id = str(event.payload.get(BY_ID) or "")
    forge = event.payload.get(BY_FORGE)
    if not by_id or not isinstance(forge, dict):
        return CommandAnswer(None, reason="no_identity")
    provider, base_url = str(forge.get("provider") or ""), str(forge.get("base_url") or "")
    link = await commenter_link(session, project.org_id, provider, base_url, by_id)
    if link is None:
        return CommandAnswer(None, detail={"provider": provider, "base_url": base_url, "external_id": by_id})
    where = {"provider": link.provider, "base_url": link.base_url, "external_id": link.external_id}
    if not link.verified:
        return CommandAnswer(
            f"`/{wire.NAME} {verb}` was not applied: the link of this {FORGE_NAMES.get(provider, provider)} "
            f"account ({link.base_url}) was declared by an administrator and is not verified. Its member "
            "verifies it from My account in the console, by signing in to the forge; until then, pause, "
            "resume and stop are done from the work item in the console.",
            action="tracker.command.refused",
            reason="link_not_verified",
            detail={**where, "linked_user_id": link.user_id},
        )
    user = await session.get(User, link.user_id)
    if user is None:
        return CommandAnswer(None, detail=where)
    # Not narrowed and not attributed: a delivery with several commands must not leave the session
    # scoped to, or attributed to, the first member.
    principal = await principal_for_user(session, user, narrow=False)
    _, org_slug = await resolve_project(session, project.id)
    try:
        await apply_control(
            session,
            principal,
            project,
            item,
            org_slug,
            verb,  # type: ignore[arg-type]
            f"/{wire.NAME} {verb} on the tracker",
            "tracker",
        )
    except ApiError as refused:
        return CommandAnswer(f"`/{wire.NAME} {verb}` was not applied: {refused.detail}", action=None)
    except InterpreterNotRunningError:
        return CommandAnswer(
            f"`/{wire.NAME} {verb}` was not applied: the work item is not running", action=None
        )
    return CommandAnswer(f"Done: {verb} by {user.email}", action=None)


async def _answer_tracker_command(
    session: Any, project: Project, item: WorkItem, event: InboundEvent, signed_by: str | None = None
) -> None:
    """Answer a `/tranibor ...` comment (or the former `/choregos ...`) with a console link, and audit it.

    Nothing reaches the interpreter. The reply never starts with the command, so it is not read as one,
    and a tracker that cannot be reached or built never fails the delivery."""
    verb = str(event.payload.get("verb") or "")
    by = event.payload.get("by")
    base = await org_base_url_of_id(session, project.org_id)
    if verb in DECISION_VERBS:
        link = f"{base}/inbox"
        answer = CommandAnswer(
            f"`/{wire.NAME} {verb}` is not taken from a comment: a decision is made in the console, "
            f"after a fresh sign-in: {link}",
            reason="decision",
        )
    else:
        answer = await _control_from_a_signed_comment(session, project, item, event, verb, signed_by)
    link = f"{base}/p/{project.slug}/items/{item.id}"
    text = answer.reply or (
        f"`/{wire.NAME} {verb}` is not taken from this comment: pause, resume and stop are done from "
        f"the work item in the console: {link}. {LINK_HINT[0].upper()}{LINK_HINT[1:]}."
    )
    try:
        _, tracker = await tickets.project_tracker(session, project)
        if tracker is not None:
            await tracker.comment(item.tracker_key, f"{COMMAND_MARKER}\n{text}")
    except (ApiError, AdapterError, UpstreamError) as failure:
        logger.warning(
            "tracker command not answered", project=project.slug, work_item=item.id, reason=str(failure)
        )
    if answer.action is None:
        return
    await record(
        session,
        None,
        answer.action,
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        verb=verb,
        by=by,
        source=event.source,
        reason=answer.reason,
        **answer.detail,
    )


#: Reads what the tracker says about a ticket (`fields.tracker`, S51-04) from the tracker itself.
TrackerOf = Callable[[Project, str], Awaitable[dict[str, Any] | None]]


async def _start_from_event(project: Project, item: WorkItem) -> bool:
    """Starts the interpreter of a work item an event asks to start. `False` when the item stored another
    organisation's workflow name (S112-03): it is left for a person to start."""
    stored = item.temporal_wf_id
    workflow_id = await interpreter_of(item, project)
    if stored and item.temporal_wf_id is None:
        return False
    with organisation_scope(project.org_id):
        await get_temporal().start_interpreter(
            workflow_id,
            {
                "project_id": project.id,
                "project_slug": project.slug,
                "work_item_id": item.id,
                "tracker_key": item.tracker_key,
            },
        )
    item.temporal_wf_id = workflow_id
    return True


async def dispatch(
    session: Any,
    events: list[InboundEvent],
    project_of: Project | None = None,
    tracker_of: TrackerOf | None = None,
    signed_by: str | None = None,
) -> int:
    """Route each event: a signal to its work item's workflow, or a start on `agent-ready`.

    `project_of`: the project, already known from the organisation that verified the delivery (a plugin
    server's webhook, S43-07): never looked up by slug across organisations.

    `tracker_of`: what the tracker says about the ticket, re-read from the tracker (never from the
    payload): a work item born of the event carries it as `fields.tracker`, and an existing one has it
    replaced, so a requester or an answer changed in the tracker reaches the next stage (S51-04).

    `signed_by`: the forge whose own secret verified the delivery (`github`: the App's HMAC; `gitlab`: its
    dedicated token, not the shared one). Only that forge's `/tranibor pause|resume|stop` comments may run,
    and only for a verified linked account (ADR 0161, amendment of 2026-12-10)."""
    delivered = 0
    for received in events:
        project = project_of or await project_for(
            session, event_repository(received) or received.project_slug
        )
        if project is None:
            logger.info(
                "event without a known project", event_type=str(received.type), slug=received.project_slug
            )
            continue
        # The member of a change set the event is about, before the `<repo>#<n>` of its branch: a pull
        # request of another repository than the issue's reaches its work item (ADR 0275 §9).
        item, event, merged_whole = await change_set_member(session, project, received)
        if not merged_whole:
            received_events.record(session, project, event, "ignored", item)
            continue
        key = event.work_item_key
        if key is None:
            received_events.record(session, project, event, "ignored_no_item_key")
            continue
        item = (
            item
            or (
                await session.execute(
                    select(WorkItem).where(WorkItem.project_id == project.id, WorkItem.tracker_key == key)
                )
            ).scalar_one_or_none()
        )

        should_start = event.type in {InboundEventType.ITEM_LABELED, InboundEventType.ITEM_CREATED} and (
            AGENT_READY_LABEL in event.payload.get("labels", [])
            or event.payload.get("label") == AGENT_READY_LABEL
        )
        if item is None and not should_start and _starts_by_rule(project, event):
            should_start = True  # a project rule, not the label (S56-03)
        created = False
        tracker: dict[str, Any] | None = None
        if tracker_of is not None and (item is not None or should_start):
            tracker = await tracker_of(project, key)
        if item is None and should_start:
            created = True
            # Born in the workflow its labels or its type designate (ADR 0031), no longer in a
            # hard-coded `inbox`, which killed the ticket on a workflow starting elsewhere (#173).
            item = await new_work_item(
                session,
                project,
                WorkItemBirth(
                    tracker_key=key,
                    title=event.payload.get("title", key),
                    body=event.payload.get("body", ""),
                    url=event.payload.get("url"),
                    labels=tuple(event.payload.get("labels") or []),
                    item_type=event.payload.get("item_type"),
                    reporter=event.payload.get("reporter"),
                    initiated_by=initiator("tracker", event.source),
                    tracker=tracker,
                    # An issue of another repository of the project does not narrow its scope: a ticket
                    # is a need, its scope the project's default (ADR 0275 §11), so nothing is written.
                ),
            )
        if item is None:
            received_events.record(session, project, event, "ignored_not_agent_ready")
            continue
        if tracker is not None and not created:
            item.fields = with_tracker(dict(item.fields or {}), tracker)
        await _responsible_from_the_tracker(session, project, item, event, created=created)
        label_list = _current_labels(item, event)
        if not created and await _came_back(session, project, item, event, should_start):
            # An ended work item whose ticket came back starts a new pass (C1): its decisions were not
            # right (ADR 0121 §6). The event is the restart: it is not also delivered to the new pass.
            received_events.record(session, project, event, "reopened", item)
            delivered += 1
            continue
        # An ended work item whose issue is open again: its decisions were not right (ADR 0121 §6).
        await observe_reopening(session, item, str(event.type), event.payload)
        if should_start:
            should_start = await _start_from_event(project, item)
        if event.type == InboundEventType.ITEM_MOVED:
            delivered += _card_move(session, project, event, item, created=created, key=key)
            continue
        if event.type == InboundEventType.HUMAN_DECISION:
            await _answer_tracker_command(session, project, item, event, signed_by)
            delivered += 1
            continue
        try:
            await deliver_inbound(item, project, event)
        except InterpreterNotRunningError:
            logger.info(
                "event for a work item whose interpreter has ended",
                project=project.slug,
                work_item=item.id,
                event_type=str(event.type),
            )
        # What an extension does with the event once its work item has it (`extensions.declare_inbound_hook`).
        hooked = await run_inbound_hooks(session, project, item, event)
        received_events.record(
            session, project, event, hooked or _outcome(event, created, should_start, label_list), item
        )
        delivered += 1
    return delivered


async def change_set_member(
    session: Any, project: Project, event: InboundEvent
) -> tuple[WorkItem | None, InboundEvent, bool]:
    """The work item a forge event is about, found by its change set (ADR 0275 §9), and whether to go on.

    A pull request's, a check's or a pipeline's event names its repository and its branch: the member of a
    change set opened on that `(repository, branch)` in THIS project names the work item, whichever of the
    project's repositories the event comes from, and whatever its branch is called. The event then carries
    that work item's key. A merged or closed pull request is recorded on its member; a merge is delivered
    only once EVERY member is merged, so one merged member of two delivers nothing and the console shows
    the change set `partially_merged`. A change set of several is merged once: when the platform merged
    its members itself (ADR 0275 §7, each recorded as it landed), every member's merge event finds the set
    merged, and only the first one delivered reaches the work item. Without a member —
    any event of a work item that opened no pull request, every event that is not a forge's — the work
    item is `None` and the event unchanged: the `<repo>#<n>` of its branch decides, as before."""
    from tranibor_adapters.forge_events import PR_CLOSED, PR_MERGED

    from ..services.change_requests import member_of_event, record_ended

    payload = event.payload or {}
    kind = str(event.type)
    branch = payload.get("head") or payload.get("branch")
    repository = payload.get("repository") or event_repository(event)
    if not (kind.startswith(("scm.", "ci.")) and isinstance(branch, str) and isinstance(repository, str)):
        return None, event, True
    if not (branch and repository):
        return None, event, True
    row = await member_of_event(
        session, org_id=project.org_id, project_id=project.id, repository=repository, branch=branch
    )
    item = await session.get(WorkItem, row.work_item_id) if row is not None else None
    if row is None or item is None or not item.tracker_key:
        return None, event, True
    event = event.model_copy(update={"work_item_key": item.tracker_key})
    if kind not in {PR_MERGED, PR_CLOSED}:
        return item, event, True
    merged_sha = payload.get("merge_sha") or payload.get("sha")
    state = await record_ended(
        session, row, merged=kind == PR_MERGED, merged_sha=str(merged_sha) if merged_sha else None
    )
    if kind == PR_MERGED and state != "merged":
        logger.info(
            "a member of the change set merged, not the whole set: not delivered",
            project=project.slug,
            work_item=item.id,
            repository=row.repository,
            change_set_state=state,
        )
        return item, event, False
    if kind == PR_MERGED and await _merge_announced(session, item):
        logger.info(
            "the change set's merge already reached its work item: not delivered again",
            project=project.slug,
            work_item=item.id,
            repository=row.repository,
        )
        return item, event, False
    return item, event, True


async def _merge_announced(session: Any, item: WorkItem) -> bool:
    """Whether the merge of the work item's change set of SEVERAL pull requests was already delivered. One
    pull request is merged as before: its merge event is delivered as it always was."""
    from tranibor_adapters.forge_events import PR_MERGED

    from ..services.change_requests import change_set

    if len(await change_set(session, item.id)) < 2:
        return False
    return await received_events.delivered_before(session, item.id, PR_MERGED)


async def _responsible_from_the_tracker(
    session: Any, project: Project, item: WorkItem, event: InboundEvent, *, created: bool
) -> None:
    """A forge assignee with a proven link is offered the work item, never given it (ADR 0247 §8): at birth,
    then on each change of assignee while the tracker's own offer, or nobody, holds it. A change it may not
    apply (someone accepted, or the offer came from elsewhere) is journaled beside the event's own row."""
    assignees = ForgeAssignees.of_payload(event.payload or {})
    if created:
        if await offer_tracker_assignee(session, project, item, assignees) is None:
            await give_by_default(session, project, item)
        return
    if await follow_tracker_assignees(session, project, item, assignees) == Followed.NOT_APPLIED:
        received_events.record(session, project, event, "responsible_not_applied", item)


def _current_labels(item: WorkItem, event: InboundEvent) -> Any:
    """The labels the event carries; on an event that carries the CURRENT list, they are recorded on the
    work item, added or removed: the express lane reads them (#279)."""
    label_list = event.payload.get("labels")
    if event.type in LABEL_STATE_EVENTS and isinstance(label_list, list):
        record_labels(item, label_list)
    return label_list


async def _came_back(
    session: Any, project: Project, item: WorkItem, event: InboundEvent, should_start: bool
) -> bool:
    """Whether the event brings an ENDED work item back — its issue reopened (`ended_issue_reopened`:
    GitHub's `reopened`, GitLab's `reopen`, a Jira move back to work), or its start label applied again —
    and this delivery claimed its new pass (C1, `services/recurrence.py`). A second delivery, or another
    door that claimed it first, finds the work item running: false, and the event goes on as usual."""
    if item.closed_at is None:
        return False
    kind = str(event.type)
    if not should_start and not (
        says_back_to_work(kind, event.payload)
        and await ended_issue_reopened(session, item, kind, event.payload)
    ):
        return False
    why = "start label applied again" if should_start else "issue reopened"
    door = f"tracker:{event.source}"
    return await restart_work_item(session, project, item, door=door, reason=why) is not None


#: The events that may start an item the project does not hold yet, by a start rule (S56-03).
STARTS_BY_RULE = frozenset(
    {
        InboundEventType.ITEM_CREATED,
        InboundEventType.ITEM_UPDATED,
        InboundEventType.ITEM_LABELED,
        InboundEventType.ITEM_MOVED,
    }
)


def _card_move(
    session: Any, project: Project, event: InboundEvent, item: WorkItem, *, created: bool, key: str
) -> int:
    """A tracker card move (ADR 0102): never a decision, so never delivered. A move into a start rule's
    state is how the item was born (S56-03): that birth is kept as a received event and counted."""
    if created:
        received_events.record(session, project, event, "created_work_item", item)
        return 1
    # Not counted, not audited, no comment: Tranibor's own mirror comes back as moves too.
    logger.info(
        "tracker move not applied: a card move is not a decision (ADR 0102)",
        project=project.slug,
        work_item=key,
        to_status=event.payload.get("to_status"),
    )
    return 0


def _starts_by_rule(project: Project, event: InboundEvent) -> bool:
    """Whether one of the project's `start_rules` holds for the item the event describes (S56-03,
    ADR 0113): a ServiceNow incident in the desk's queue starts without an `agent-ready` label. Every
    condition of a rule must hold; a value the event does not carry never matches."""
    if event.type not in STARTS_BY_RULE:
        return False
    from ..services.definitions import project_config

    rules = project_config(project).start_rules
    if not rules:
        return False
    payload = event.payload or {}
    labels = {str(label) for label in payload.get("labels") or [] if label}
    if isinstance(payload.get("label"), str) and not payload.get("removed"):
        labels.add(payload["label"])
    item_type = payload.get("item_type")
    state = payload.get("to_status") or payload.get("state")
    return any(
        rule.matches(labels, str(item_type) if item_type else None, str(state) if state else None)
        for rule in rules
    )


def _outcome(event: InboundEvent, created: bool, started: bool, labels: Any) -> str:
    """What `dispatch` did with an event that reached a work item (S42-06f)."""
    if created:
        return "created_work_item"
    if started:
        return "started"
    if event.type in LABEL_STATE_EVENTS and isinstance(labels, list):
        return "labels_updated"
    return "signalled"


# ───────────────────────────── GitHub ─────────────────────────────


@router.post(
    "/github", response_model=WebhookAck, status_code=status.HTTP_202_ACCEPTED, operation_id="githubWebhook"
)
async def github_webhook(
    request: Request,
    session: PlatformDb,
    response: Response,
    x_github_event: Annotated[str, Header()] = "",
    x_github_delivery: Annotated[str, Header()] = "",
    x_hub_signature_256: Annotated[str, Header()] = "",
) -> WebhookAck:
    body = await request.body()
    settings = get_settings()
    # The App's own secret: the deployment's, or the one GitHub generated for an App registered from a
    # manifest (ADR 0167).
    await github_app_credentials.refresh(session)
    secret = github_app_credentials.webhook_secret(settings)
    if not secret:
        # Without a secret, the signature was not verified at all: anyone could inject tracker
        # events. Tolerated only where there is no GitHub.
        if settings.deployed:
            raise unauthorized("GitHub webhook not configured: TRANIBOR_GITHUB_WEBHOOK_SECRET is missing")
    elif not verify_github_signature(secret, body, x_hub_signature_256):
        raise unauthorized("invalid HMAC signature")
    if await already_seen(session, "github", x_github_delivery or body_digest(body), x_github_event, body):
        return WebhookAck(accepted=True, duplicate=True)

    if x_github_event in {"installation", "installation_repositories"}:
        # The App's own events (ADR 0073): they keep `github_installations` in step and are no work item.
        from ..services.github_app import apply_installation_event

        await apply_installation_event(session, x_github_event, json_body(body))
        return WebhookAck(accepted=True)

    from tranibor_adapters.tracker.github_events import parse_github_event

    events = parse_github_event(x_github_event, x_github_delivery, json_body(body))
    # Verified by the App's HMAC only when a secret is set: without one, no comment runs a command.
    delivered = await dispatch(session, events, signed_by="github" if secret else None)
    response.status_code = status.HTTP_202_ACCEPTED
    return WebhookAck(accepted=True, events=delivered)


# ───────────────────────────── Alertmanager ─────────────────────────────


@router.post(
    "/alertmanager",
    response_model=WebhookAck,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="alertmanagerWebhook",
)
async def alertmanager_webhook(
    request: Request,
    session: PlatformDb,
) -> WebhookAck:
    body = await request.body()
    settings = get_settings()
    if not verify_shared_secret(settings.generic_webhook_secret, read_header(request.headers, "Secret")):
        raise unauthorized("invalid shared secret")
    payload = json_body(body)
    alerts = payload.get("alerts", [])
    count = 0
    for alert in alerts:
        labels = alert.get("labels", {})
        delivery = alert.get("fingerprint", body_digest(body)) + alert.get("status", "")
        if await already_seen(session, "alertmanager", delivery, alert.get("status", ""), body):
            continue
        event = InboundEvent(
            type=InboundEventType.ALERT_FIRED
            if alert.get("status") == "firing"
            else InboundEventType.ALERT_RESOLVED,
            source="alertmanager",
            delivery_id=delivery,
            project_slug=labels.get("project"),
            payload={
                "alertname": labels.get("alertname"),
                "severity": labels.get("severity"),
                "labels": labels,
            },
        )
        project = await project_for(session, event.project_slug)
        if project is not None and await _alert_reaches_memory(session, project, event):
            received_events.record(session, project, event, "signalled")
        count += 1
    return WebhookAck(accepted=True, events=count)


async def _alert_reaches_memory(session: Any, project: Project, event: InboundEvent) -> bool:
    """Hand an alert to the project's memory loop, started if it does not run (S51-02).

    `False`, and a log line, when the project's policy disables memory or the loop cannot be reached:
    Alertmanager would retry a 500 forever, and nothing it can resend changes either answer.
    """
    from ..services import policy_engine

    if not (await policy_engine(session, project.id)).memory_enabled():
        logger.info("alert not kept: memory disabled", project=project.slug, delivery=event.delivery_id)
        return False
    try:
        await signal_memory_loop(project.slug, "alert", event.model_dump(mode="json"), org_id=project.org_id)
    except MemoryLoopNotRunningError as exc:
        logger.warning("alert not kept: memory loop not running", project=project.slug, reason=exc.cause)
        return False
    return True


# ───────────────────────────── Jira / GitLab (S13-04) ─────────────────────────────


@router.post(
    "/jira", response_model=WebhookAck, status_code=status.HTTP_202_ACCEPTED, operation_id="jiraWebhook"
)
async def jira_webhook(
    request: Request,
    session: PlatformDb,
    x_atlassian_webhook_identifier: Annotated[str, Header()] = "",
) -> WebhookAck:
    """Jira Cloud does not sign its webhooks: the shared secret is the only barrier."""
    body = await request.body()
    if not verify_shared_secret(
        get_settings().generic_webhook_secret, read_header(request.headers, "Secret")
    ):
        raise unauthorized("invalid shared secret")
    delivery = x_atlassian_webhook_identifier or body_digest(body)
    if await already_seen(session, "jira", delivery, "jira", body):
        return WebhookAck(accepted=True, duplicate=True)

    from tranibor_adapters.tracker.jira_events import parse_jira_event

    payload = json_body(body)
    events = parse_jira_event(delivery, payload)
    project, decided = await _jira_project_for(session, payload)
    if decided and project is None:
        return WebhookAck(accepted=True, events=0)
    delivered = await dispatch(session, events, project_of=project, tracker_of=_jira_tracker_of(session))
    return WebhookAck(accepted=True, events=delivered)


def _jira_tracker_of(session: Any) -> TrackerOf:
    """Re-reads the issue through the project's Jira connector: a webhook payload has no field names
    (`expand=names`) and is only as trustworthy as a shared secret. Best effort: a project without a
    Jira connector, or an issue that cannot be read, leaves `fields.tracker` as it was."""
    from tranibor_core.domain import TRACKER_FIELD

    from ..services.tickets import project_tracker

    async def read(project: Project, key: str) -> dict[str, Any] | None:
        try:
            row, adapter = await project_tracker(session, project)
            if row is None or row.type != "jira" or adapter is None:
                return None
            found = (await adapter.fetch_item(key)).fields.get(TRACKER_FIELD)
        except Exception as failed:  # the delivery is still routed; the block waits for the next one
            logger.warning("jira.webhook.tracker_unread", key=key, error=str(failed)[:300])
            return None
        return dict(found) if isinstance(found, dict) else None

    return read


# ───────────────────────────── Azure DevOps Boards (S13-07) ─────────────────────────────


@router.post(
    "/azure-boards",
    response_model=WebhookAck,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="azureBoardsWebhook",
)
async def azure_boards_webhook(
    request: Request,
    session: PlatformDb,
) -> WebhookAck:
    """A service hook does not sign its deliveries: the shared secret is the only barrier, sent as the
    password of the subscription's basic authentication or in an `X-Tranibor-Secret` header."""
    from tranibor_adapters.azure_devops import shared_secret_of
    from tranibor_adapters.tracker.azure_boards_events import parse_azure_boards_event

    body = await request.body()
    provided = shared_secret_of(request.headers)
    if not verify_shared_secret(get_settings().generic_webhook_secret, provided):
        raise unauthorized("invalid shared secret")
    payload = json_body(body)
    delivery = _azure_delivery_id(payload, body)
    if await already_seen(session, "azure-boards", delivery, "azure-boards", body):
        return WebhookAck(accepted=True, duplicate=True)

    events = parse_azure_boards_event(delivery, payload)
    project, decided = await _azure_boards_project_for(session, payload)
    if decided and project is None:
        return WebhookAck(accepted=True, events=0)
    delivered = await dispatch(
        session, events, project_of=project, tracker_of=_azure_boards_tracker_of(session)
    )
    return WebhookAck(accepted=True, events=delivered)


async def _azure_boards_project_for(session: Any, payload: dict[str, Any]) -> tuple[Project | None, bool]:
    """The project an Azure Boards delivery is for, by its tracker connector's team project.

    The team project's name is not the Tranibor project's slug. Two projects whose connectors hold the
    same team project are told apart by the organisation or collection the item lives on
    (`resourceContainers.collection.baseUrl`, compared whole), then by the area path (`area_path`, the
    item's path is under it), then by tags (`match_labels`); if that does not settle it, nothing is routed.
    Returns the project and whether a connector decided, as `_jira_project_for` does."""
    fields = _azure_fields(payload)
    team_project = str(fields.get("System.TeamProject") or "")
    if not team_project:
        return None, False
    rows = (
        await session.execute(
            select(Connector, Project)
            .join(Project, Project.id == Connector.project_id)
            .where(
                Connector.kind == "tracker", Connector.type == "azure-boards", Project.status != "archived"
            )
        )
    ).all()
    matches = [
        (connector, project)
        for connector, project in rows
        if str((connector.config or {}).get("project", "")).casefold() == team_project.casefold()
    ]
    collection = ((payload.get("resourceContainers") or {}).get("collection") or {}).get("baseUrl")
    matches = _narrow_azure(matches, fields, collection)
    if len(matches) == 1:
        return matches[0][1], True
    if matches:
        logger.warning("azure boards event matches several projects, not routed", project=team_project)
        return None, True
    return None, False


def _narrow_azure(matches: list[Any], fields: dict[str, Any], collection: Any) -> list[Any]:
    """Several connectors on one team project: the organisation (or collection) host, then the area path,
    then the tags, each applied only while more than one connector is left."""
    if len(matches) > 1 and isinstance(collection, str):
        # The organisation is part of the address on the Services (dev.azure.com/<organisation>): compare
        # the whole of it. A legacy `<organisation>.visualstudio.com` address matches no connector, which
        # leaves the candidates as they were rather than dropping them all.
        def same(match: Any) -> bool:
            held = str((match[0].config or {}).get("base_url") or "")
            return held.rstrip("/").casefold() == collection.rstrip("/").casefold()

        matches = [m for m in matches if same(m)] or matches
    if len(matches) > 1:
        area = str(fields.get("System.AreaPath") or "").casefold()

        def under(match: Any) -> bool:
            wanted = str((match[0].config or {}).get("area_path") or "").strip().casefold()
            return bool(wanted) and (area == wanted or area.startswith(wanted + "\\"))

        by_area = [m for m in matches if under(m)]
        matches = by_area or [m for m in matches if not (m[0].config or {}).get("area_path")]
    if len(matches) > 1:
        tags = [t.strip() for t in str(fields.get("System.Tags") or "").split(";") if t.strip()]
        matches = _by_labels(matches, {"fields": {"labels": tags}})
    return matches


def _azure_fields(payload: dict[str, Any]) -> dict[str, Any]:
    resource = payload.get("resource") if isinstance(payload, dict) else None
    resource = resource if isinstance(resource, dict) else {}
    revision = resource.get("revision")
    fields = (revision or {}).get("fields") if isinstance(revision, dict) else None
    if not isinstance(fields, dict):
        fields = resource.get("fields")
    return fields if isinstance(fields, dict) else {}


def _azure_boards_tracker_of(session: Any) -> TrackerOf:
    """Re-reads the work item through the project's Azure Boards connector: the delivery is only as
    trustworthy as a shared secret, and carries no display names. Best effort, as for Jira."""
    from tranibor_core.domain import TRACKER_FIELD

    from ..services.tickets import project_tracker

    async def read(project: Project, key: str) -> dict[str, Any] | None:
        try:
            row, adapter = await project_tracker(session, project)
            if row is None or row.type != "azure-boards" or adapter is None:
                return None
            found = (await adapter.fetch_item(key)).fields.get(TRACKER_FIELD)
        except Exception as failed:  # the delivery is still routed; the block waits for the next one
            logger.warning("azure_boards.webhook.tracker_unread", key=key, error=str(failed)[:300])
            return None
        return dict(found) if isinstance(found, dict) else None

    return read


# ───────────────────────────── ServiceNow (ADR 0228) ─────────────────────────────


@router.post(
    "/servicenow",
    response_model=WebhookAck,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="servicenowWebhook",
)
async def servicenow_webhook(request: Request, session: PlatformDb) -> WebhookAck:
    """What the Business Rule of a project's ServiceNow tracker posts (`connector.tracker.servicenow`).

    ServiceNow signs nothing: the delivery carries a shared secret in `X-Tranibor-Secret`, compared in
    constant time with the `webhook_secret` of each ServiceNow tracker connector (that connector's projects
    are then the only candidates), or with the platform's shared secret (every ServiceNow project is). Each
    record is de-duplicated on `sys_id:sys_mod_count`, routed to its project, then RE-READ through the
    project's connector: nothing of the payload but the record's number is trusted."""
    from tranibor_adapters.tracker.servicenow_events import (
        ServiceNowEventError,
        parse_servicenow_event,
        secret_of,
    )

    body = await request.body()
    provided = secret_of(request.headers)
    connectors = await _servicenow_connectors(session)
    if verify_shared_secret(get_settings().generic_webhook_secret, provided):
        verified = connectors
    else:
        verified = [held for held in connectors if await _holds_secret(session, held, provided)]
        if not verified:
            raise unauthorized("invalid shared secret")
    try:
        events = parse_servicenow_event(body)
    except ServiceNowEventError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "Bad request", str(exc)) from exc
    delivered = duplicates = 0
    for event in events:
        if await already_seen(session, "servicenow", event.delivery_id, str(event.type), body):
            duplicates += 1
            continue
        project = await _servicenow_project_for(session, verified, event)
        if project is None:
            logger.info("servicenow.webhook.unrouted", work_item=event.work_item_key)
            continue
        reread, block = await _servicenow_reread(session, project, event)
        delivered += await dispatch(session, [reread], project_of=project, tracker_of=_known(block))
    return WebhookAck(accepted=True, events=delivered, duplicate=bool(events) and duplicates == len(events))


async def _servicenow_connectors(session: Any) -> list[tuple[Connector, Project]]:
    rows = await session.execute(
        select(Connector, Project)
        .join(Project, Project.id == Connector.project_id)
        .where(Connector.kind == "tracker", Connector.type == "servicenow", Project.status != "archived")
        .order_by(Project.slug)
    )
    return [(connector, project) for connector, project in rows.all()]


async def _holds_secret(session: Any, held: tuple[Connector, Project], provided: str) -> bool:
    """Whether the connector's own `webhook_secret` (sealed, resolved with its organisation) is `provided`."""
    from tranibor_adapters.tracker.servicenow_events import verify_servicenow_delivery

    from ..secret_store import resolved_configuration

    connector, project = held
    if not provided or "webhook_secret" not in (connector.secret_refs or {}):
        return False
    try:
        config = await resolved_configuration(
            session, project.org_id, "tracker", "servicenow", connector.config, connector.secret_refs
        )
    except Exception as failed:  # an unreadable secret verifies nothing; the next connector may
        logger.warning("servicenow.webhook.secret_unread", project=project.slug, error=str(failed)[:300])
        return False
    secret = config.get("webhook_secret")
    return isinstance(secret, str) and verify_servicenow_delivery({"x-tranibor-secret": provided}, secret)


async def _servicenow_project_for(
    session: Any, verified: list[tuple[Connector, Project]], event: InboundEvent
) -> Project | None:
    """The project a record is for, among the verified connectors': those serving the record's table, then
    those on the instance the delivery names (`instance`, when the Business Rule sends it), then the one
    project left, else the one that already holds the record. An ambiguity routes nothing."""
    from urllib.parse import urlsplit

    table = str(event.payload.get("table") or "")
    matches = [m for m in verified if table in ((m[0].config or {}).get("tables") or [table])]
    instance = str(event.payload.get("instance") or "").casefold()
    if instance:

        def on_instance(match: tuple[Connector, Project]) -> bool:
            host = (
                urlsplit(str((match[0].config or {}).get("instance_url") or "")).hostname or ""
            ).casefold()
            return host == instance or host.startswith(instance + ".")

        matches = [m for m in matches if on_instance(m)]
    projects = {project.id: project for _connector, project in matches}
    if len(projects) <= 1:
        return next(iter(projects.values()), None)
    holders = (
        await session.execute(
            select(WorkItem.project_id).where(
                WorkItem.project_id.in_(list(projects)), WorkItem.tracker_key == event.work_item_key
            )
        )
    ).scalars()
    owners = set(holders)
    if len(owners) == 1:
        return projects[owners.pop()]
    logger.warning("servicenow event matches several projects, not routed", work_item=event.work_item_key)
    return None


async def _servicenow_reread(
    session: Any, project: Project, event: InboundEvent
) -> tuple[InboundEvent, dict[str, Any] | None]:
    """The event with what the instance says of the record now, read through the project's connector.
    Best effort: a record that cannot be read is routed with its table and stored state only."""
    from tranibor_core.domain import TRACKER_FIELD

    from ..services.tickets import project_tracker

    key = str(event.work_item_key)
    payload: dict[str, Any] = {**event.payload, "state": event.payload.get("state_value")}
    block: dict[str, Any] | None = None
    try:
        row, adapter = await project_tracker(session, project)
        if row is not None and row.type == "servicenow" and adapter is not None:
            item = await adapter.fetch_item(key)
            payload.update(
                title=item.title,
                body=item.body,
                url=item.url,
                labels=list(item.labels),
                item_type=item.item_type,
                state=item.state,
                reporter=item.author,
            )
            found = item.fields.get(TRACKER_FIELD)
            block = dict(found) if isinstance(found, dict) else None
    except Exception as failed:  # the delivery is still routed; the block waits for the next one
        logger.warning("servicenow.webhook.tracker_unread", key=key, error=str(failed)[:300])
    return event.model_copy(update={"project_slug": project.slug, "payload": payload}), block


# ───────────────────────────── Azure DevOps Repos and Pipelines (S13-08) ─────────────────────────────


@router.post(
    "/azure-devops",
    response_model=WebhookAck,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="azureDevopsWebhook",
)
async def azure_devops_webhook(
    request: Request,
    session: PlatformDb,
) -> WebhookAck:
    """The service hooks of pull requests (`git.pullrequest.*`) and of builds and runs (`build.complete`,
    `ms.vss-pipelines.run-state-changed-event`). A service hook does not sign its deliveries: the shared
    secret is the only barrier, sent as the password of the subscription's basic authentication or in an
    `X-Tranibor-Secret` header, as for the Azure Boards route."""
    from tranibor_adapters.azure_devops import shared_secret_of
    from tranibor_adapters.azure_devops_events import parse_azure_devops_event

    body = await request.body()
    provided = shared_secret_of(request.headers)
    if not verify_shared_secret(get_settings().generic_webhook_secret, provided):
        raise unauthorized("invalid shared secret")
    payload = json_body(body)
    delivery = _azure_delivery_id(payload, body)
    if await already_seen(session, "azure-devops", delivery, "azure-devops", body):
        return WebhookAck(accepted=True, duplicate=True)

    events = parse_azure_devops_event(delivery, payload)
    project, decided = await _azure_devops_project_for(session, payload)
    if decided and project is None:
        return WebhookAck(accepted=True, events=0)
    delivered = await dispatch(session, events, project_of=project)
    return WebhookAck(accepted=True, events=delivered)


def _azure_delivery_id(payload: dict[str, Any], body: bytes) -> str:
    """The id a redelivery shares with its first delivery, and no other delivery does.

    The event's own GUID (`id`) is unique. `notificationId` is a counter per subscription: two
    subscriptions (projects, organisations) reuse the same values, so it only identifies a delivery
    together with its `subscriptionId`. Without either, the body's digest."""
    event = str(payload.get("id") or "")
    if event:
        return event
    subscription = str(payload.get("subscriptionId") or "")
    notification = str(payload.get("notificationId") or "")
    if subscription and notification:
        return f"{subscription}:{notification}"
    return body_digest(body)


async def _azure_devops_project_for(session: Any, payload: dict[str, Any]) -> tuple[Project | None, bool]:
    """The project an Azure Repos or Pipelines delivery is for: the one whose Azure Repos or Azure
    Pipelines connector holds its team project (case-blind), then, among several, the one whose connector
    names the delivery's repository. An ambiguity routes nothing. Returns the project and whether a
    connector decided, as `_jira_project_for` does; without one the lower-cased team project is the slug."""
    from tranibor_adapters.azure_devops_events import repository_name_of, team_project_of

    team_project = team_project_of(payload)
    if not team_project:
        return None, False
    rows = (
        await session.execute(
            select(Connector, Project)
            .join(Project, Project.id == Connector.project_id)
            .where(Connector.type.in_(("azure-repos", "azure-pipelines")), Project.status != "archived")
        )
    ).all()
    matches = [
        (connector, project)
        for connector, project in rows
        if str((connector.config or {}).get("project", "")).casefold() == team_project.casefold()
    ]
    repository = (repository_name_of(payload) or "").casefold()
    if len({project.id for _c, project in matches}) > 1 and repository:
        named = [
            m for m in matches if str((m[0].config or {}).get("repository", "")).casefold() == repository
        ]
        matches = named or matches
    projects = {project.id: project for _c, project in matches}
    if len(projects) == 1:
        return next(iter(projects.values())), True
    if projects:
        logger.warning("azure devops event matches several projects, not routed", project=team_project)
        return None, True
    return None, False


@router.post(
    "/gitlab", response_model=WebhookAck, status_code=status.HTTP_202_ACCEPTED, operation_id="gitlabWebhook"
)
async def gitlab_webhook(
    request: Request,
    session: PlatformDb,
    x_gitlab_token: Annotated[str, Header()] = "",
    x_gitlab_event: Annotated[str, Header()] = "",
    x_gitlab_event_uuid: Annotated[str, Header()] = "",
) -> WebhookAck:
    body = await request.body()
    settings = get_settings()
    # GitLab sends its secret token in clear, it does not sign. The shared secret is held by every unsigned
    # sender (Alertmanager, Jira, Azure, ServiceNow): it delivers events, never a command. GitLab's own
    # token, held by the GitLab webhooks only, also lets a verified member's comment command run.
    own = verify_shared_secret(settings.gitlab_webhook_secret, x_gitlab_token)
    if not own and not verify_shared_secret(settings.generic_webhook_secret, x_gitlab_token):
        raise unauthorized("invalid GitLab token")
    delivery = x_gitlab_event_uuid or body_digest(body)
    if await already_seen(session, "gitlab", delivery, x_gitlab_event, body):
        return WebhookAck(accepted=True, duplicate=True)

    from tranibor_adapters.tracker.gitlab_events import parse_gitlab_event

    events = parse_gitlab_event(x_gitlab_event, delivery, json_body(body))
    delivered = await dispatch(session, events, signed_by="gitlab" if own else None)
    return WebhookAck(accepted=True, events=delivered)


# ───────────────────────────── A plugin's tracker server (S43-07) ─────────────────────────────

PluginName = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
OrgSlug = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
#: Headers a delivery never forwards to the server: the caller's own credentials and transport. The
#: one exception is `Authorization`, to a server whose `webhook.forward_authorization` asks for it (ADR 0198).
_NOT_FORWARDED = frozenset({"authorization", "cookie", "host", "content-length", "connection"})


async def _tracker_servers(session: Any, org: str, plugin: str, server: str) -> list[OrgConnector]:
    """The organisation's running connector of `plugin`'s server `server`, when it is a tracker with a
    webhook. The URL names the organisation: a delivery is never shown to another organisation's server."""
    from ..db.org_aliases import organisation_by_slug_or_alias
    from ..services.plugin_servers import RUNNING

    # A renamed organisation keeps its webhook URL: an old slug is an alias (ADR 0090).
    owner = await organisation_by_slug_or_alias(session, org)
    if owner is None:
        return []
    rows = (
        await session.execute(
            select(OrgConnector).where(OrgConnector.org_id == owner.id, OrgConnector.name == server)
        )
    ).scalars()
    found = []
    for row in rows:
        declared = row.plugin_server or {}
        if (declared.get("plugin"), declared.get("server")) != (plugin, server):
            continue
        if "tracker" in (declared.get("implements") or []) and declared.get("webhook"):
            found.append(row)
    return sorted((r for r in found if r.status in RUNNING), key=lambda r: str(r.org_id))


async def _projects_on(session: Any, org_id: str, plugin: str, server: str) -> list[Project]:
    """The organisation's projects whose tracker is this plugin server. An archived one is not: it would
    take a new item's routing from the only live project, as the other trackers' webhooks already know."""
    rows = await session.execute(
        select(Project, Connector)
        .join(Connector, Connector.project_id == Project.id)
        .where(
            Project.org_id == org_id,
            Connector.kind == "tracker",
            Connector.type == "plugin",
            Project.status != "archived",
        )
        .order_by(Project.slug)
    )
    return [
        project
        for project, connector in rows.all()
        if ((connector.config or {}).get("plugin"), (connector.config or {}).get("server"))
        == (plugin, server)
    ]


async def _project_of_item(session: Any, projects: list[Project], key: str) -> Project | None:
    """The project that holds `key`; else the organisation's only project on this tracker."""
    if not projects:
        return None
    held = (
        await session.execute(
            select(WorkItem.project_id).where(
                WorkItem.project_id.in_([p.id for p in projects]), WorkItem.tracker_key == key
            )
        )
    ).scalars()
    ids = set(held)
    owners = [p for p in projects if p.id in ids]
    if len(owners) == 1:
        return owners[0]
    return projects[0] if len(projects) == 1 and not owners else None


@router.post(
    "/plugins/{org}/{plugin}/{server}",
    response_model=WebhookAck,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="pluginWebhook",
)
async def plugin_webhook(
    org: OrgSlug, plugin: PluginName, server: PluginName, request: Request, session: PlatformDb
) -> WebhookAck:
    """A delivery for a plugin server that is a tracker (plan S43 Decision 3).

    The headers and body go to the server's `tracker_parse_event` through `/mcp` with the server's
    bearer token — the only door of the server the platform authenticates (ADR 0096 §6) — and the
    server says whether the delivery is its own (its secret) and which items changed. Each event is
    de-duplicated on the server's `delivery_id`, then its item is RE-READ with `tracker_fetch_item`:
    nothing of the payload but the key is trusted. The URL names the organisation, so only that
    organisation's server sees the delivery. 404: the organisation runs no tracker server of that
    name; 401: the server does not recognise the delivery."""
    from tranibor_adapters import build

    from ..services.plugin_tracker import pin_plugin_tracker

    candidates = await _tracker_servers(session, org, plugin, server)
    if not candidates:
        raise not_found("Plugin tracker server", f"{org}/{plugin}/{server}")
    body = await request.body()
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _NOT_FORWARDED}
    sender = request.headers.get("authorization")
    for connector in candidates:
        # A sender that signs with a bearer token (ADR 0198): only the server that declares it sees it.
        hook = (connector.plugin_server or {}).get("webhook") or {}
        seen = (
            {**headers, "authorization": sender} if sender and hook.get("forward_authorization") else headers
        )
        config = await pin_plugin_tracker(
            session, connector.org_id, "tracker", "plugin", {"plugin": plugin, "server": server}
        )
        try:
            adapter = build("tracker", "plugin", config)
            verified, events = await adapter.parse_event(seen, body)
        except AdapterError as failed:
            logger.warning("plugin.webhook.server_failed", plugin=plugin, server=server, error=str(failed))
            continue
        if not verified:
            continue
        projects = await _projects_on(session, connector.org_id, plugin, server)
        return await _act_on_profile_events(
            session,
            adapter,
            events,
            body,
            seen_by=("plugin", str(connector.id)),
            source=f"plugin:{plugin}/{server}",
            project_of=partial(_project_of_item, session, projects),
        )
    raise unauthorized("no server recognised the delivery")


# ─────────────────────── A tool that serves the tracker profile itself (ADR 0378) ───────────────────────

#: A delivery is forwarded whole to the tool, before anything says who sent it: a notification of a few
#: items is far below this, as for a trigger (`routers/triggers.py`).
MAX_TRACKER_DELIVERY = 256 * 1024


async def _bounded_body(request: Request, cap: int) -> bytes:
    """The body as it was sent, or a 413 as soon as more than `cap` was read: the bytes received are
    counted, not what a header says."""
    received = bytearray()
    async for chunk in request.stream():
        received += chunk
        if len(received) > cap:
            raise ApiError(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                "Payload too large",
                f"a delivery holds {cap} bytes at most",
            )
    return bytes(received)


@router.post(
    "/trackers/{project_id}",
    response_model=WebhookAck,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="trackerProfileWebhook",
)
async def tracker_profile_webhook(
    project_id: Annotated[str, Path(max_length=64)], request: Request, session: PlatformDb
) -> WebhookAck:
    """A delivery for a project whose tracker is a tool that serves the tracker profile itself (ADR 0378).

    As for a plugin's server, the headers and the body go to the tool's `tracker_parse_event`, under the
    connector's token, and the tool says whether it sent them (its own secret: Tranibor holds none). Each
    event is de-duplicated on the tool's `delivery_id`, then its item is RE-READ with `tracker_fetch_item`:
    nothing of the payload but the key is trusted. The URL names the project, and the delivery reaches that
    one alone. 404: no such project, an archived one, or one with another tracker; 401: the tool does not
    recognise the delivery; 413: a body over 256 KiB; 502: the tool could not be asked, so that its sender
    delivers again."""
    from tranibor_adapters.tracker.plugin import ProfileTracker
    from tranibor_adapters.tracker.tracker_profile import TYPE

    project = await session.get(Project, project_id)
    connector = None
    if project is not None and project.status != "archived":
        connector = (
            await session.execute(
                select(Connector).where(
                    Connector.project_id == project.id, Connector.kind == "tracker", Connector.type == TYPE
                )
            )
        ).scalar_one_or_none()
    if project is None or connector is None:
        raise not_found("Tracker of the project", project_id)
    body = await _bounded_body(request, MAX_TRACKER_DELIVERY)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _NOT_FORWARDED}

    async def the_project(key: str) -> Project:
        return project

    try:
        _, adapter = await tickets.project_tracker(session, project)
        # Under `TRANIBOR_FAKES` the tracker is the platform's fake: no tool there vouches for a delivery.
        verified, events = (
            await adapter.parse_event(headers, body) if isinstance(adapter, ProfileTracker) else (False, [])
        )
        if not verified:
            raise unauthorized("the tracker did not recognise the delivery")
        return await _act_on_profile_events(
            session, adapter, events, body, seen_by=(TYPE, connector.id), source=TYPE, project_of=the_project
        )
    except (AdapterError, ApiError) as failed:
        if isinstance(failed, ApiError) and failed.status_code != status.HTTP_502_BAD_GATEWAY:
            raise
        # The cause is for the logs: whoever posts here has proved nothing yet.
        reason = failed.detail if isinstance(failed, ApiError) else str(failed)
        logger.warning("tracker_profile.webhook.failed", project=project.slug, error=reason[:500])
        raise upstream("tracker", "the delivery could not be handled now: send it again") from failed


# ─────────────────────────── What both do with a verified delivery (S43-07) ───────────────────────────


async def _act_on_profile_events(
    session: Any,
    adapter: Any,
    events: list[dict[str, Any]],
    body: bytes,
    *,
    seen_by: tuple[str, str],
    source: str,
    project_of: Callable[[str], Awaitable[Project | None]],
) -> WebhookAck:
    """The events of a delivery its own server verified: each de-duplicated (`seen_by`: the source and the
    connector its `delivery_id` belongs to), its item re-read, then dispatched to its project.

    Every item is read before any is dispatched: one that cannot be read refuses the delivery whole, and a
    dispatch may already have started a workflow the refusal would not undo."""
    from tranibor_core.domain import TRACKER_FIELD

    read: list[tuple[Project, InboundEvent, dict[str, Any] | None]] = []
    duplicates = 0
    known_by, connector_id = seen_by
    for found in events:
        delivery = f"{connector_id}:{found['delivery_id']}"[:255]
        if await already_seen(session, known_by, delivery, found["kind"], body):
            duplicates += 1
            continue
        project = await project_of(found["item_key"])
        if project is None:
            logger.info("plugin.webhook.unrouted", source=source, key=found["item_key"])
            continue
        item = await adapter.fetch_item(found["item_key"])
        block = item.fields.get(TRACKER_FIELD)
        event = InboundEvent(
            type=InboundEventType(found["kind"]),
            source=source,
            delivery_id=found["delivery_id"],
            project_slug=project.slug,
            work_item_key=item.key,
            payload={
                "title": item.title,
                "body": item.body,
                "url": item.url,
                "labels": list(item.labels),
                "item_type": item.item_type,
                "state": item.state,
                "reporter": item.author,
                # Its assignees' ids and forge, as re-read (ADR 0247 §8): a profile event never says
                # the assignees changed, so they offer the item at its birth only.
                "assignee_ids": list(item.assignee_ids),
                "assignee_forge": item.assignee_forge.model_dump() if item.assignee_forge else None,
            },
        )
        read.append((project, event, block if isinstance(block, dict) else None))
    delivered = 0
    for project, event, known in read:
        delivered += await dispatch(session, [event], project_of=project, tracker_of=_known(known))
    return WebhookAck(accepted=True, events=delivered, duplicate=bool(events) and duplicates == len(events))


def _known(block: dict[str, Any] | None) -> TrackerOf:
    """What the tracker says, already re-read (`tracker_fetch_item`)."""

    async def read(project: Project, key: str) -> dict[str, Any] | None:
        return block

    return read
