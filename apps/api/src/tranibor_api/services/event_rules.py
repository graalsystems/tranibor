# SPDX-License-Identifier: Apache-2.0
"""A person's own rules decide what an event addressed to them does (S89-66, ADR 0273 §9 and §10).

`chat_intake` asks `decide` once per addressee. The addressee's enabled rules are read in their order, the
first one that matches acts, and one routed event does at most one thing:

- `notify` only RECORDS the decision here (`routed`, the rule's id): the personal notice (ADR 0246, S89-68) is
  written by its own service from that row. `propose` files an `event_proposals` row (S89-67) that
  waits in the person's pending list; a target that cannot be proposed is `refused` with a code.
- `task`: the person's enabled subscription to the installation's task, through `assistant_tasks.gate` and
  `start_run`, as `subscriber:<email>`.
- `start`: a work item in the person's personal space on a workflow that space already runs, as
  `subscriber:<email>`; it carries no delegation, so its run reads no restricted base.

An event written by someone else (its actor is not the addressee's own account on that instance) is matched
against `notify` and `propose` rules ONLY, whatever the table holds: `task` and `start` spend the person's
runner, their vendor subscription and their budget, and only their own gesture may do that. The same
refusal is made when a rule is written (422). A rule is capped per hour: past `limit_per_hour` routed
events in the last hour the event is `throttled` and does nothing.

A rule's reach failing (the subscription is gone, the gate refuses, the workflow is not in the space) is
journaled `refused` with a code, and nothing starts. The event's text is read here for `contains` and
never kept.
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Final

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ChatEvent
from tranibor_core import utcnow

from ..audit import record
from ..db.models import (
    AssistantInstallation,
    ChatEventRecord,
    EventRule,
    LinkedAccount,
    Organization,
    User,
    WorkItem,
)
from ..db.models import TaskSubscription as Subscription
from ..db.session import name_the_user
from ..errors import ApiError, not_found, unprocessable
from ..rbac import Principal
from ..schemas import WorkItemCreate
from ..schemas.event_rules import MAX_RULES, EventRuleCreate, EventRuleDto
from . import event_proposals
from .assistant_tasks import gate, start_run
from .definitions import active_workflow_named
from .initiator import initiator
from .personal_spaces import personal_space
from .tickets import create_work_item, start_work_item

if TYPE_CHECKING:
    from .chat_intake import Decision

logger = structlog.get_logger(__name__)

#: The actions only a person's own gesture may trigger (ADR 0273 §10).
OWN_ONLY: Final = frozenset({"task", "start"})
#: The keys a rule's `target` holds, by action; `required` ones must be non-empty text.
TARGETS: Final[dict[str, tuple[frozenset[str], frozenset[str]]]] = {
    "notify": (frozenset(), frozenset()),
    "propose": (frozenset({"project", "workflow", "fields"}), frozenset({"project", "workflow"})),
    "task": (frozenset({"installation", "task"}), frozenset({"installation", "task"})),
    "start": (frozenset({"workflow"}), frozenset({"workflow"})),
}
WINDOW: Final = timedelta(hours=1)


# ───────────────────────────── writing rules ─────────────────────────────


def check_rule(body: EventRuleCreate) -> None:
    """422 for a rule that could not be what the ADR allows: `task` or `start` for an event from anyone, a
    target that does not fit its action."""
    if body.action in OWN_ONLY and body.sender != "me":
        raise unprocessable(
            f"a rule with the action `{body.action}` matches the person's own events only (`from: me`): "
            "an event someone else wrote may only notify or propose"
        )
    allowed, required = TARGETS[body.action]
    if body.action == "propose":
        event_proposals.check_fields(body.target.get("fields"))
    if unknown := sorted(set(body.target) - allowed):
        raise unprocessable(f"the action `{body.action}` takes no target key `{unknown[0]}`")
    for key in sorted(required):
        value = body.target.get(key)
        if not isinstance(value, str) or not value.strip():
            raise unprocessable(f"the action `{body.action}` needs the target key `{key}`")


def _dto(row: EventRule, org: str) -> EventRuleDto:
    return EventRuleDto.model_validate(
        {**{c: getattr(row, c) for c in EventRuleDto.model_fields if c != "org"}, "org": org}
    )


async def rules_of(session: AsyncSession, org_id: str, user_id: str) -> list[EventRule]:
    """The person's rules in the order they are tried."""
    return list(
        (
            await session.execute(
                select(EventRule)
                .where(EventRule.org_id == org_id, EventRule.user_id == user_id)
                .order_by(EventRule.position, EventRule.created_at, EventRule.id)
            )
        ).scalars()
    )


async def list_rules(session: AsyncSession, principal: Principal, org: Organization) -> list[EventRuleDto]:
    return [_dto(row, org.slug) for row in await rules_of(session, org.id, principal.user_id)]


async def create_rule(
    session: AsyncSession, principal: Principal, org: Organization, body: EventRuleCreate
) -> EventRuleDto:
    check_rule(body)
    held = await rules_of(session, org.id, principal.user_id)
    if len(held) >= MAX_RULES:
        raise unprocessable(f"a person keeps at most {MAX_RULES} event rules in an organisation")
    position = body.position if body.position is not None else max((r.position for r in held), default=-1) + 1
    row = EventRule(
        org_id=org.id,
        user_id=principal.user_id,
        name=body.name,
        position=position,
        enabled=body.enabled,
        connectors=list(body.connectors),
        kinds=list(body.kinds),
        sender=body.sender,
        where=body.where.model_dump(),
        contains=body.contains,
        action=body.action,
        limit_per_hour=body.limit_per_hour,
        target=dict(body.target),
    )
    session.add(row)
    await session.flush()
    await record(
        session, principal, "event_rule.create", org_id=org.id, target_type="event_rule", target_id=row.id,
        action_of_rule=row.action, sender=row.sender,
    )  # fmt: skip
    await session.refresh(row)
    return _dto(row, org.slug)


async def delete_rule(session: AsyncSession, principal: Principal, rule_id: str) -> None:
    """The caller's own rule; another person's is a 404, as an unknown one is."""
    row = (
        await session.execute(
            select(EventRule).where(EventRule.id == rule_id, EventRule.user_id == principal.user_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Event rule", rule_id)
    await record(
        session, principal, "event_rule.delete", org_id=row.org_id, target_type="event_rule", target_id=row.id
    )
    await session.delete(row)


# ───────────────────────────── deciding ─────────────────────────────


@asynccontextmanager
async def as_the_member(session: AsyncSession, user_id: str) -> AsyncIterator[None]:
    """The door has no session of a person, and what a person owns (their rules, their task subscriptions,
    their personal space) is under a restrictive owner policy: for the length of the block the transaction
    names the addressee, as their own session would, then names nobody again."""
    await name_the_user(session, user_id)
    try:
        yield
        # What the block wrote (`last_refusal`, `last_run_at`) is under the owner policy: flushed after
        # nobody is named, its UPDATE matches no row (StaleDataError on PostgreSQL, a 500 at the door).
        await session.flush()
    finally:
        await name_the_user(session, None)


async def _own_id(session: AsyncSession, org_id: str, event: ChatEvent, user_id: str) -> str | None:
    """The id of the addressee's own VERIFIED account on the event's instance."""
    return (
        await session.execute(
            select(LinkedAccount.external_id).where(
                LinkedAccount.org_id == org_id,
                LinkedAccount.user_id == user_id,
                LinkedAccount.provider == event.source,
                LinkedAccount.base_url == event.instance,
                LinkedAccount.verified.is_(True),
            )
        )
    ).scalar_one_or_none()


def _written_by_the_person(event: ChatEvent, own_id: str | None) -> bool:
    """Whether the actor is the addressee's own account on this instance. An actor whose instance is not
    the event's (a guest of a shared channel, or unknown) is someone else."""
    return own_id is not None and event.actor.id == own_id and event.actor.instance == event.instance


def matches(rule: EventRule, event: ChatEvent, *, own: bool) -> bool:
    """Whether the rule's conditions hold for the event. A `me` rule needs the person's own gesture."""
    if rule.sender == "me" and not own:
        return False
    if rule.connectors and event.connector not in rule.connectors:
        return False
    if rule.kinds and event.kind not in rule.kinds:
        return False
    channels = list((rule.where or {}).get("channels") or [])
    if channels and event.where.channel not in channels:
        return False
    databases = list((rule.where or {}).get("databases") or [])
    if databases and event.where.database not in databases:
        return False
    return not (rule.contains and rule.contains.lower() not in (event.text or "").lower())


async def _routed_in_the_last_hour(session: AsyncSession, rule: EventRule, now: Any) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(ChatEventRecord)
                .where(
                    ChatEventRecord.org_id == rule.org_id,
                    ChatEventRecord.rule_id == rule.id,
                    ChatEventRecord.outcome == "routed",
                    ChatEventRecord.received_at > now - WINDOW,
                )
            )
        ).scalar_one()
    )


async def decide(
    session: AsyncSession, org_id: str, event: ChatEvent, user_id: str, *, now: Any = None
) -> Decision:
    """What the addressee's own rules make of this event (ADR 0273 §9 and §10)."""
    from .chat_intake import Decision  # lazy: the intake imports this module for `decide`

    now = now or utcnow()
    own_id = await _own_id(session, org_id, event, user_id)
    own = _written_by_the_person(event, own_id)
    async with as_the_member(session, user_id):
        rules = [r for r in await rules_of(session, org_id, user_id) if r.enabled]
        for rule in rules:
            if not own and rule.action in OWN_ONLY:
                continue  # someone else's event never starts work, whatever the table holds
            if not matches(rule, event, own=own):
                continue
            # The cap is a count of COMMITTED rows: without a lock two deliveries at once would both read
            # N-1 and both route. The rule's row serialises deliveries per rule until this transaction (which
            # also writes the `routed` journal row) commits; PostgreSQL re-reads after the wait.
            await session.execute(select(EventRule.id).where(EventRule.id == rule.id).with_for_update())
            if await _routed_in_the_last_hour(session, rule, now) >= rule.limit_per_hour:
                return Decision("throttled", rule.id)
            reason = await _act(session, rule, event, user_id)
            if reason is not None:
                return Decision("refused", rule.id, reason)
            return Decision("routed", rule.id)
    return Decision("no_rule")


async def _act(session: AsyncSession, rule: EventRule, event: ChatEvent, user_id: str) -> str | None:
    """Does what the rule says; the code of why it could not, or `None`. A failure never reaches
    the vendor."""
    if rule.action == "notify":
        return None
    org = await session.get(Organization, rule.org_id)
    user = await session.get(User, user_id)
    if org is None or user is None:
        return "gone"
    if rule.action == "propose":  # nothing starts: the person's pending list holds it (S89-67)
        return await event_proposals.file_proposal(session, rule, event, org, user)
    digest = hashlib.sha256(f"{event.connector}:{event.event_id}:{rule.id}".encode()).hexdigest()[:24]
    try:
        async with session.begin_nested():
            if rule.action == "task":
                return await _start_task(session, rule, org, user, digest)
            return await _start_item(session, rule, org, user, event, digest)
    except ApiError as failure:
        logger.info("event_rule.refused", rule=rule.id, status=failure.status_code)
        if rule.action == "task":  # the savepoint is rolled back: say it where the person reads
            await _tell_the_subscriber(
                session, rule, user_id, f"the rule `{rule.name}` could not start the task: {failure.detail}"
            )
        return "start_refused"


async def _subscription_of(
    session: AsyncSession, rule: EventRule, user_id: str, *, enabled_only: bool = True
) -> tuple[AssistantInstallation | None, Subscription | None]:
    """The installation a `task` rule names and the person's subscription to its task."""
    target = rule.target or {}
    row = (
        await session.execute(
            select(AssistantInstallation).where(
                AssistantInstallation.org_id == rule.org_id,
                AssistantInstallation.slug == target.get("installation"),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None, None
    query = select(Subscription).where(
        Subscription.installation_id == row.id,
        Subscription.user_id == user_id,
        Subscription.task == target.get("task"),
    )
    if enabled_only:
        query = query.where(Subscription.enabled.is_(True))
    return row, (await session.execute(query)).scalar_one_or_none()


async def _tell_the_subscriber(session: AsyncSession, rule: EventRule, user_id: str, text: str) -> None:
    """What the person reads of why their rule did nothing: the subscription's `last_refusal`, as for a
    window or an event of the task's own door."""
    _, subscription = await _subscription_of(session, rule, user_id, enabled_only=False)
    if subscription is not None:
        subscription.last_refusal = text[:500]


async def _start_task(
    session: AsyncSession, rule: EventRule, org: Organization, user: User, digest: str
) -> str | None:
    row, subscription = await _subscription_of(session, rule, user.id)
    if row is None or subscription is None:
        return "no_subscription"
    judged = await gate(session, subscription, utcnow())
    if judged is None or judged.declared is None:
        return "gate_refused"
    if judged.refusal is not None:
        subscription.last_refusal = judged.refusal  # what the person reads, as `task_events` does
        return "gate_refused"
    await start_run(
        session,
        organisation=org,
        row=row,
        user=judged.user,
        declared=judged.declared,
        key_suffix=f"chat-{digest}",
        trigger="trigger",
        object_key=digest,
        delegation_id=judged.delegation.id if judged.delegation is not None else None,
        subscription_id=subscription.id,
    )
    subscription.last_run_at = utcnow()
    subscription.last_refusal = None
    return None


async def _start_item(
    session: AsyncSession, rule: EventRule, org: Organization, user: User, event: ChatEvent, digest: str
) -> str | None:
    space = await personal_space(session, org, user)
    name = str((rule.target or {}).get("workflow"))
    if await active_workflow_named(session, space.id, name) is None:
        return "workflow_not_in_space"
    key = f"CHAT-{digest}"
    existing = (
        await session.execute(
            select(WorkItem).where(WorkItem.project_id == space.id, WorkItem.tracker_key == key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return None
    item = await create_work_item(
        session,
        Principal(user_id=user.id, email=user.email, display_name=user.display_name or ""),
        space,
        # A title that names the rule, never the event's text or its author.
        WorkItemCreate(title=f"{rule.name} ({event.source})"[:500], workflow=name, start=False),
        key=key,
        initiated_by=initiator("subscriber", user.email),
    )
    await start_work_item(space, item, session)
    return None


__all__ = ["OWN_ONLY", "check_rule", "create_rule", "decide", "delete_rule", "list_rules", "matches"]
