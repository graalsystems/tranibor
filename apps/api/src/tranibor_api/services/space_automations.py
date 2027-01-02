# SPDX-License-Identifier: Apache-2.0
"""Everything that runs in a person's name, as one list, and their space as they see it (ADR 0348 §1 and §8,
S105-07).

Three kinds of row are kept in three places, each with its own switch, and this module reads them as one shape
(`SpaceAutomation`) without moving them:

- **recipe**: an artifact of the person's whose recipe runs on a schedule (`ArtifactSchedule`, ADR 0334 and
  0338; `make_again.run_due` fires it). Its id is `recipe:<artifact id>`: one schedule per artifact, and the
  id survives the schedule being taken off and set again. Its switch is the schedule's `enabled`; `stopped`
  says why it stopped by itself (its owner lost a right, an input is gone), and such a row is `stopped`. One
  an administrator suspended (ADR 0356 §4) is `stopped` too, saying so, and its owner neither switches nor
  deletes it (409 `automation_suspended`).
- **task**: the person's subscription to an assistant's task whose trigger fires without them: a schedule, a
  poll or an event (`TaskSubscription`, ADR 0137; `assistant_tasks.run_due`, `task_events`, an event rule's
  `task` action). An `on_demand`-only subscription is NOT listed: nothing of it runs in the person's name, it
  runs when they click, in their own session, and `run_now` does not read its switch, so a pause would promise
  what it cannot keep. Its switch is the subscription's `enabled`; a task its assistant no longer declares is
  `stopped`.
- **event_rule**: the person's own event rules (`EventRule`, ADR 0273 §9; `event_rules.decide` tries the
  enabled ones), every action of them: the console's `/me/event-rules` becomes rows of this list (ADR 0348,
  "What the person sees"). Its switch is the rule's `enabled`.

**Which runs are whose.** A run is a work item of the person's space, tied to its row by what started it: a
run an event rule started carries the digest of the event and the rule in its key (`CHAT-<digest>` for a
`start`, `TASK-<task>-<user>-chat-<digest>` for a `task`), found back from the journal of the rule's routed
events (`chat_events`); a recipe's run again keeps its artifact (`make_jobs.again_of`); a task's run keeps its
subscription (`documents.task.subscription_id`). The newest `SCANNED_RUNS` work items of the space are read
for it. A run is counted once, for the row that started it: a task run an event rule started is the rule's.

**The space's summary** says what the organisation's space policy decided (ADR 0348 §6): `month_cap` and
`space_policy` read it; `space_state` reads `spaces.state_of` (S105-09)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from tranibor_core import utcnow
from tranibor_core.cron import next_fire, sentence
from tranibor_core.production import is_personal
from tranibor_core.tool_ledger import IN_FLIGHT

from ..audit import record as audit
from ..config import get_settings
from ..db.models import (
    AgentSessionRecord,
    ArtifactSchedule,
    AssistantInstallation,
    ChatEventRecord,
    CostLedger,
    EventRule,
    Organization,
    Project,
    User,
    WorkItem,
)
from ..db.models import TaskSubscription as Subscription
from ..errors import ApiError, not_found
from ..rbac import Principal
from ..schemas.spaces import (
    MySpace,
    MySpaceCounts,
    MySpacePolicy,
    RunOutcome,
    SpaceAutomation,
    SpaceAutomationLastRun,
    SpaceAutomationState,
    SpaceMonth,
    SpaceNetwork,
    SpaceState,
)
from . import assistants, person_artifacts, spaces
from .organisations import organisation_by_slug
from .space_policy import policy_of
from .work_failure import died

RECIPE: Final = "recipe"
TASK: Final = "task"
EVENT_RULE: Final = "event_rule"
KINDS: Final = (RECIPE, TASK, EVENT_RULE)
#: The task triggers that fire without their person: what runs in their name.
FIRES_BY_ITSELF: Final = frozenset({"schedule", "poll", "trigger"})
#: The newest work items of a space read to tie runs to their rows.
SCANNED_RUNS: Final = 2000
#: The newest routed events of a person's rules read to tie a rule to its runs.
SCANNED_EVENTS: Final = 2000
#: The code of a pause or a resume of a row that cannot fire any more (409).
STOPPED_CODE: Final = "automation_stopped"
#: The code of a resume in a frozen space (409, ADR 0348 §10).
FROZEN_CODE: Final = spaces.SPACE_FROZEN

#: What an event's kind is called in a sentence.
_EVENT_KINDS: Final = {
    "mention": "a mention",
    "direct_message": "a direct message",
    "shortcut": "a shortcut",
    "assigned": "an assignment",
    "comment_mention": "a mention in a comment",
}


# -- the space -------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Owner:
    """Whose rows are read, in one organisation."""

    organisation: Organization
    user: User
    #: Who reads it: the person's own artifacts are read through `person_artifacts` with it (ADR 0295 §8).
    principal: Principal


@dataclass(frozen=True, slots=True)
class Space(Owner):
    """The caller's space in one organisation, with what it is read with."""

    project: Project


async def space_of(session: AsyncSession, principal: Principal, org: str) -> Space:
    """The caller's space in `org`, created on first use; 404 for an organisation they are not a member of
    (its existence is not told)."""
    if org not in principal.org_roles:
        raise not_found("Organisation", org)
    organisation = await organisation_by_slug(session, org)
    user = await session.get(User, principal.user_id)
    if user is None:
        raise not_found("Organisation", org)
    return Space(organisation, user, principal, await spaces.space_of(session, organisation, user))


async def space_state(session: AsyncSession, space: Project) -> SpaceState:
    """The space's state (ADR 0348 §10): `frozen` once its owner holds no membership of its organisation,
    the one definition `spaces.state_of` reads."""
    return await spaces.state_of(session, space)


async def month_cap(session: AsyncSession, space: Space) -> float | None:
    """The monthly cap per person of the organisation's space policy (ADR 0348 §6), the one a reservation
    reads (`space_policy.spend_rungs`); None for none."""
    return (await policy_of(session, space.project.org_id)).month_cap_usd


async def space_policy(session: AsyncSession, space: Space) -> MySpacePolicy:
    """What the organisation's space policy means for this space (ADR 0348 §6). The network and memory are
    read from the space's own policy, which the organisation's is derived into and which a run reads."""
    from .definitions import effective_policy
    from .space_policy import may_spend, search_reuse_in_effect

    decided = await policy_of(session, space.project.org_id)
    policy = await effective_policy(session, space.project.id)
    return MySpacePolicy(
        may_spend=await may_spend(session, space.project, decided),
        month_cap_usd=await month_cap(session, space),
        run_cap_usd=decided.run_cap_usd,
        network=SpaceNetwork(
            allow_domains=list(policy.sandbox.network.allow_domains),
            deny_domains=list(policy.sandbox.network.deny_domains),
        ),
        memory_enabled=policy.memory.enabled,
        # On a personal installation nothing is derived into the space's policy, whose owner edits it
        # (ADR 0242): the organisation's switch takes no runner back there, so it is not said to.
        personal_runner_allowed=decided.personal_runner_allowed or is_personal(get_settings().env),
        lent_subscription_allowed=decided.lent_subscription_allowed,
        search_may_reuse_queries=await search_reuse_in_effect(session, space.project.org_id),
        run_retention_days=decided.run_retention_days,
        discussion_retention_days=decided.discussion_retention_days,
    )


def month_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def month_spent(session: AsyncSession, space: Project, now: datetime) -> float:
    """What the space spent this calendar month (UTC): its discussions, tasks, automations and runs
    together."""
    spent = await session.execute(
        select(func.coalesce(func.sum(CostLedger.cost_usd), 0.0)).where(
            CostLedger.project_id == space.id,
            CostLedger.ts >= month_start(now),
            CostLedger.provider != IN_FLIGHT,
        )
    )
    return round(float(spent.scalar_one() or 0.0), 6)


# -- the rows --------------------------------------------------------------------------------------------


@dataclass(slots=True)
class _Row:
    """One row, before its runs are read."""

    id: str
    kind: str
    title: str
    trigger: str
    created_at: datetime
    enabled: bool
    open_path: str
    next_run_at: datetime | None = None
    stopped: str | None = None
    refusal: str | None = None


def _rule_sentence(rule: EventRule) -> str:
    """A rule in words: what it waits for, then what it does."""
    kinds = [_EVENT_KINDS.get(kind, kind) for kind in rule.kinds or []] or ["an event"]
    said = f"When {' or '.join(kinds)} from {'you' if rule.sender == 'me' else 'anyone'}"
    if rule.connectors:
        said += f" arrives on {', '.join(rule.connectors)}"
    if rule.contains:
        said += f' containing "{rule.contains}"'
    target = rule.target or {}
    if rule.action == "notify":
        return f"{said}: tell me"
    if rule.action == "propose":
        return f"{said}: propose `{target.get('workflow')}` in {target.get('project')}"
    if rule.action == "task":
        return f"{said}: run `{target.get('task')}` of {target.get('installation')}"
    return f"{said}: start `{target.get('workflow')}` in my space"


def _fires_next(cron: str, timezone: str, now: datetime) -> datetime | None:
    try:
        return next_fire(cron, now, timezone)
    except (ValueError, KeyError):
        return None


async def _recipes(session: AsyncSession, space: Owner, now: datetime) -> list[tuple[_Row, ArtifactSchedule]]:
    schedules = (
        (
            await session.execute(
                select(ArtifactSchedule).where(
                    ArtifactSchedule.org_id == space.organisation.id,
                    ArtifactSchedule.owner_user_id == space.user.id,
                )
            )
        )
        .scalars()
        .all()
    )
    titles = await person_artifacts.owned_titles(
        session, space.principal, [schedule.artifact_id for schedule in schedules]
    )
    rows: list[tuple[_Row, ArtifactSchedule]] = []
    for schedule in schedules:
        title = titles.get(schedule.artifact_id)
        if title is None:  # an artifact its owner no longer reads is not shown through its schedule
            continue
        held = schedule.suspended_at is not None  # by an administrator (ADR 0356 §4)
        running = schedule.enabled and not schedule.stopped and not held
        rows.append(
            (
                _Row(
                    id=f"{RECIPE}:{schedule.artifact_id}",
                    kind=RECIPE,
                    title=title,
                    trigger=sentence(schedule.cron, schedule.timezone),
                    created_at=schedule.created_at,
                    enabled=schedule.enabled,
                    open_path=f"/artifacts/{schedule.artifact_id}",
                    next_run_at=_fires_next(schedule.cron, schedule.timezone, now) if running else None,
                    stopped=f"an administrator suspended it: {schedule.suspended_reason}"
                    if held
                    else schedule.stopped,
                    refusal=schedule.last_refusal,
                ),
                schedule,
            )
        )
    return rows


def _task_sentence(trigger: dict[str, Any], declared: dict[str, Any] | None) -> str:
    kind = str(trigger.get("kind"))
    if kind == "trigger":
        return "When an event names you"
    timed = sentence(str(trigger.get("cron") or ""), str(trigger.get("timezone") or "UTC"))
    if kind == "poll":
        polled = next(
            (
                t
                for t in (declared or {}).get("triggers") or []
                if isinstance(t, dict) and t.get("kind") == "poll"
            ),
            {},
        )
        operation = polled.get("operation")
        return f"When `{operation}` finds something new, checked: {timed}" if operation else timed
    return timed


async def _tasks(session: AsyncSession, space: Owner, now: datetime) -> list[tuple[_Row, Subscription]]:
    # Imported here: what starts a task's run reaches the organisation's connectors (the broker), and the MCP
    # door that lists a space's automations never imports that (ADR 0105).
    from .assistant_tasks import task_declaration

    found = (
        await session.execute(
            select(Subscription, AssistantInstallation)
            .join(AssistantInstallation, AssistantInstallation.id == Subscription.installation_id)
            .where(Subscription.org_id == space.organisation.id, Subscription.user_id == space.user.id)
        )
    ).tuples()
    rows: list[tuple[_Row, Subscription]] = []
    manifests: dict[str, dict[str, Any] | None] = {}
    for sub, installation in found:
        trigger = dict(sub.trigger or {})
        if str(trigger.get("kind")) not in FIRES_BY_ITSELF:
            continue  # on demand only: it runs at its person's click, not in their name
        if installation.id not in manifests:
            manifests[installation.id] = await assistants.manifest(session, installation)
        document = manifests[installation.id]
        declared = task_declaration(document, sub.task) if document is not None else None
        stopped = None if declared is not None else "its assistant no longer declares this task"
        timed = str(trigger.get("kind")) in ("schedule", "poll")
        next_run = (
            _fires_next(str(trigger.get("cron")), str(trigger.get("timezone") or "UTC"), now)
            if timed and sub.enabled and stopped is None
            else None
        )
        rows.append(
            (
                _Row(
                    id=f"{TASK}:{sub.id}",
                    kind=TASK,
                    title=f"{sub.task} — {installation.assistant_name or installation.slug}",
                    trigger=_task_sentence(trigger, declared),
                    created_at=sub.created_at,
                    enabled=sub.enabled,
                    open_path=f"/assistants/{space.organisation.slug}/{installation.slug}?tab=tasks",
                    next_run_at=next_run,
                    stopped=stopped,
                    refusal=sub.last_refusal,
                ),
                sub,
            )
        )
    return rows


async def _rules(session: AsyncSession, space: Owner) -> list[tuple[_Row, EventRule]]:
    found = (
        await session.execute(
            select(EventRule).where(
                EventRule.org_id == space.organisation.id, EventRule.user_id == space.user.id
            )
        )
    ).scalars()
    return [
        (
            _Row(
                id=f"{EVENT_RULE}:{rule.id}",
                kind=EVENT_RULE,
                title=rule.name,
                trigger=_rule_sentence(rule),
                created_at=rule.created_at,
                enabled=rule.enabled,
                open_path="/me/event-rules",
            ),
            rule,
        )
        for rule in found
    ]


async def named_by(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> list[tuple[str, str, str, bool]]:
    """`(id, title, trigger in words, switched on)` of what runs in the person's name, the newest first, for
    `@` (S109-06). No space is created: a person without one has no row."""
    user = await session.get(User, principal.user_id)
    if user is None or organisation.slug not in principal.org_roles:
        return []
    owner = Owner(organisation, user, principal)
    rows = [row for row, _ in await _recipes(session, owner, utcnow())]
    rows += [row for row, _ in await _tasks(session, owner, utcnow())]
    rows += [row for row, _ in await _rules(session, owner)]
    rows.sort(key=lambda row: (row.created_at, row.id), reverse=True)
    return [(row.id, row.title, row.trigger, row.enabled) for row in rows]


# -- their runs ------------------------------------------------------------------------------------------


def chat_digest(connector: str, event_id: str, rule_id: str) -> str:
    """The digest an event rule's start carries in its work item's key (`event_rules._act`)."""
    return hashlib.sha256(f"{connector}:{event_id}:{rule_id}".encode()).hexdigest()[:24]


@dataclass(slots=True)
class Runs:
    """The space's runs tied to their rows: newest first, and the last fire of each rule."""

    items: list[WorkItem]
    owner: dict[str, str]
    fires: dict[str, ChatEventRecord]
    fired: dict[str, str]

    def of(self, automation_id: str) -> list[WorkItem]:
        return [item for item in self.items if self.owner.get(item.id) == automation_id]


async def runs_of(
    session: AsyncSession, space: Space, schedules: set[str], subscriptions: set[str], rules: set[str]
) -> Runs:
    """The newest `SCANNED_RUNS` work items of the space and the row each one is a run of (`owner`), with the
    newest fire of each rule (`fires`) and the work item an event's fire started (`fired`: event record id to
    work item id)."""
    from .make_jobs import again_of  # not at the top, as `_tasks` says

    records: list[ChatEventRecord] = []
    if rules:
        records = list(
            (
                await session.execute(
                    select(ChatEventRecord)
                    .where(
                        ChatEventRecord.org_id == space.organisation.id,
                        ChatEventRecord.rule_id.in_(rules),
                        ChatEventRecord.user_id == space.user.id,
                    )
                    .order_by(ChatEventRecord.received_at.desc())
                    .limit(SCANNED_EVENTS)
                )
            ).scalars()
        )
    digests = {
        chat_digest(record.connector, record.event_id, str(record.rule_id)): record
        for record in records
        if record.event_id and record.outcome == "routed"
    }
    fires: dict[str, ChatEventRecord] = {}
    for record in records:
        fires.setdefault(f"{EVENT_RULE}:{record.rule_id}", record)
    items = list(
        (
            await session.execute(
                select(WorkItem)
                .where(WorkItem.project_id == space.project.id)
                .options(defer(WorkItem.body_snapshot), defer(WorkItem.fields))
                .order_by(WorkItem.created_at.desc(), WorkItem.id.desc())
                .limit(SCANNED_RUNS)
            )
        ).scalars()
    )
    owner: dict[str, str] = {}
    fired: dict[str, str] = {}
    for item in items:
        key = item.tracker_key or ""
        digest = key.removeprefix("CHAT-") if key.startswith("CHAT-") else key.rpartition("-chat-")[2]
        fire = digests.get(digest) if digest and ("-chat-" in key or key.startswith("CHAT-")) else None
        if fire is not None:
            owner[item.id] = f"{EVENT_RULE}:{fire.rule_id}"
            fired.setdefault(fire.id, item.id)
            continue
        again = again_of(item)
        if again is not None and again.artifact in schedules:
            owner[item.id] = f"{RECIPE}:{again.artifact}"
            continue
        subscription = ((item.documents or {}).get("task") or {}).get("subscription_id")
        if isinstance(subscription, str) and subscription in subscriptions:
            owner[item.id] = f"{TASK}:{subscription}"
    return Runs(items, owner, fires, fired)


async def outcome_of(session: AsyncSession, item: WorkItem) -> RunOutcome:
    """How a run ended: `running` while open (`failed` once its interpreter died), else by its terminal
    state's outcome: a success `succeeded`, a refusal `failed`, a stop `stopped`."""
    if item.closed_at is None:
        return "failed" if died(item.failure) else "running"
    from .definitions import work_item_workflow, workflow_model

    try:
        state = workflow_model(await work_item_workflow(session, item)).states.get(item.state)
    except (ApiError, ValueError):
        state = None
    outcome = str(state.outcome) if state is not None and state.terminal else "cancelled"
    if outcome == "success":
        return "succeeded"
    if outcome == "declined" or died(item.failure):
        return "failed"
    return "stopped"


_FIRE_OUTCOMES: Final[dict[str, RunOutcome]] = {
    "routed": "succeeded",
    "refused": "failed",
    "throttled": "stopped",
}


async def _last_run(session: AsyncSession, row: _Row, runs: Runs) -> SpaceAutomationLastRun | None:
    if row.kind == EVENT_RULE:
        record = runs.fires.get(row.id)
        if record is None:
            return None
        item_id = runs.fired.get(record.id)
        item = next((i for i in runs.items if i.id == item_id), None) if item_id else None
        if item is not None:
            return SpaceAutomationLastRun(
                at=item.created_at, outcome=await outcome_of(session, item), work_item_id=item.id
            )
        return SpaceAutomationLastRun(
            at=record.received_at, outcome=_FIRE_OUTCOMES.get(record.outcome, "stopped"), work_item_id=None
        )
    mine = runs.of(row.id)
    if not mine:
        return None
    return SpaceAutomationLastRun(
        at=mine[0].created_at, outcome=await outcome_of(session, mine[0]), work_item_id=mine[0].id
    )


def _state(row: _Row, last: SpaceAutomationLastRun | None) -> tuple[SpaceAutomationState, str | None]:
    if row.stopped:
        return "stopped", row.stopped
    if not row.enabled:
        return "paused", None
    if row.refusal:
        return "failing", row.refusal
    if last is not None and last.outcome == "failed":
        return "failing", "its last run failed"
    return "active", None


async def _spent_by_item(
    session: AsyncSession, space: Space, ids: list[str], now: datetime
) -> dict[str, float]:
    if not ids:
        return {}
    rows = await session.execute(
        select(CostLedger.work_item_id, func.sum(CostLedger.cost_usd))
        .where(
            CostLedger.project_id == space.project.id,
            CostLedger.ts >= month_start(now),
            CostLedger.provider != IN_FLIGHT,
            CostLedger.work_item_id.in_(ids),
        )
        .group_by(CostLedger.work_item_id)
    )
    return {str(item_id): float(spent or 0.0) for item_id, spent in rows.tuples()}


@dataclass(slots=True)
class Listed:
    """Every row of the space and the runs they were read with."""

    automations: list[SpaceAutomation]
    runs: Runs


async def automations_of(session: AsyncSession, space: Space, *, now: datetime | None = None) -> Listed:
    """Every row of what runs in the person's name in their space, newest first."""
    now = now or utcnow()
    recipes = await _recipes(session, space, now)
    tasks = await _tasks(session, space, now)
    rules = await _rules(session, space)
    runs = await runs_of(
        session,
        space,
        {schedule.artifact_id for _, schedule in recipes},
        {sub.id for _, sub in tasks},
        {rule.id for _, rule in rules},
    )
    spent = await _spent_by_item(session, space, list(runs.owner), now)
    rows: list[_Row] = [row for row, _ in recipes] + [row for row, _ in tasks] + [row for row, _ in rules]
    rows.sort(key=lambda row: (row.created_at, row.id), reverse=True)
    automations: list[SpaceAutomation] = []
    for row in rows:
        last = await _last_run(session, row, runs)
        state, detail = _state(row, last)
        automations.append(
            SpaceAutomation(
                id=row.id,
                kind=cast(Any, row.kind),
                title=row.title,
                trigger=row.trigger,
                last_run=last,
                next_run_at=row.next_run_at if state not in ("paused", "stopped") else None,
                month_spent_usd=round(sum(spent.get(item.id, 0.0) for item in runs.of(row.id)), 6),
                state=state,
                state_detail=detail,
                open_path=row.open_path,
            )
        )
    return Listed(automations, runs)


# -- the gestures ----------------------------------------------------------------------------------------


def _parsed(automation_id: str) -> tuple[str, str]:
    kind, _, row_id = automation_id.partition(":")
    if kind not in KINDS or not row_id:
        raise not_found("Automation", automation_id)
    return kind, row_id


def _stopped(sentence_: str) -> ApiError:
    return ApiError(
        409,
        "Conflict",
        f"it cannot fire any more ({sentence_}): it can only be deleted",
        extra={"code": STOPPED_CODE},
    )


@dataclass(slots=True)
class _Held:
    kind: str
    schedule: ArtifactSchedule | None = None
    subscription: Subscription | None = None
    rule: EventRule | None = None


async def _held(session: AsyncSession, space: Space, automation_id: str) -> _Held:
    """The caller's own row; another person's, another organisation's and an unknown one are the same 404."""
    kind, row_id = _parsed(automation_id)
    missing = not_found("Automation", automation_id)
    if kind == RECIPE:
        schedule = (
            await session.execute(
                select(ArtifactSchedule).where(
                    ArtifactSchedule.artifact_id == row_id,
                    ArtifactSchedule.owner_user_id == space.user.id,
                    ArtifactSchedule.org_id == space.organisation.id,
                )
            )
        ).scalar_one_or_none()
        if schedule is None:
            raise missing
        return _Held(kind, schedule=schedule)
    if kind == TASK:
        sub = (
            await session.execute(
                select(Subscription).where(
                    Subscription.id == row_id,
                    Subscription.user_id == space.user.id,
                    Subscription.org_id == space.organisation.id,
                )
            )
        ).scalar_one_or_none()
        if sub is None or str((sub.trigger or {}).get("kind")) not in FIRES_BY_ITSELF:
            raise missing
        return _Held(kind, subscription=sub)
    rule = (
        await session.execute(
            select(EventRule).where(
                EventRule.id == row_id,
                EventRule.user_id == space.user.id,
                EventRule.org_id == space.organisation.id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise missing
    return _Held(kind, rule=rule)


async def _row(session: AsyncSession, space: Space, automation_id: str) -> SpaceAutomation:
    found = next(
        (one for one in (await automations_of(session, space)).automations if one.id == automation_id), None
    )
    if found is None:
        raise not_found("Automation", automation_id)
    return found


def _stamp(window: datetime) -> str:
    return window.astimezone(UTC).strftime("%Y%m%dT%H%MZ")


async def _switch(
    session: AsyncSession, principal: Principal, space: Space, automation_id: str, *, on: bool
) -> SpaceAutomation:
    """Writes the kind's own switch. Turned back on, a window that passed while it was off is taken as run: a
    missed fire is not caught up. Idempotent."""
    from .assistant_tasks import latest_window  # not at the top, as `_tasks` says
    from .make_again import refuse_suspended, turned_on

    held = await _held(session, space, automation_id)
    if held.schedule is not None:
        refuse_suspended(held.schedule)
    shown = await _row(session, space, automation_id)
    if shown.state == "stopped":
        raise _stopped(shown.state_detail or "what it needs is gone")
    if on and await space_state(session, space.project) == "frozen":
        raise ApiError(
            409, "Conflict", "your space is frozen: nothing of it runs", extra={"code": FROZEN_CODE}
        )
    now = utcnow()
    if held.schedule is not None:
        if held.schedule.enabled != on:
            held.schedule.enabled = on
            if on and (window := latest_window(held.schedule.cron, held.schedule.timezone, now)) is not None:
                held.schedule.last_window = _stamp(window)
            if on:
                await turned_on(session, held.schedule, now)
    elif held.subscription is not None:
        sub = held.subscription
        if sub.enabled != on:
            sub.enabled = on
            trigger = sub.trigger or {}
            if on and str(trigger.get("kind")) in ("schedule", "poll"):
                window = latest_window(str(trigger["cron"]), str(trigger.get("timezone") or "UTC"), now)
                if window is not None:
                    sub.last_window = _stamp(window)
    elif held.rule is not None:
        held.rule.enabled = on
    await session.flush()
    await audit(
        session,
        principal,
        "space_automation.resume" if on else "space_automation.pause",
        org_id=space.organisation.id,
        target_type="space_automation",
        target_id=automation_id,
    )
    return await _row(session, space, automation_id)


async def pause(
    session: AsyncSession, principal: Principal, space: Space, automation_id: str
) -> SpaceAutomation:
    return await _switch(session, principal, space, automation_id, on=False)


async def resume(
    session: AsyncSession, principal: Principal, space: Space, automation_id: str
) -> SpaceAutomation:
    return await _switch(session, principal, space, automation_id, on=True)


async def delete(session: AsyncSession, principal: Principal, space: Space, automation_id: str) -> None:
    """Removes the row the way its kind is removed: the schedule off its artifact (the artifact and its
    versions stay), the subscription with the delegation it held, the rule. Its past runs and their spend
    stay."""
    held = await _held(session, space, automation_id)
    if held.schedule is not None:
        from .make_again import take_off  # not at the top, as `_tasks` says

        await take_off(session, held.schedule)
    elif held.subscription is not None:
        sub = held.subscription
        if sub.delegation_id:
            from .assistant_delegations import revoke

            try:
                await revoke(session, principal, sub.delegation_id)
            except ApiError as gone:  # a delegation already erased: nothing left to revoke
                if gone.status_code != 404:
                    raise
        await session.delete(sub)
    elif held.rule is not None:
        await session.delete(held.rule)
    await session.flush()
    await audit(
        session,
        principal,
        "space_automation.delete",
        org_id=space.organisation.id,
        target_type="space_automation",
        target_id=automation_id,
    )


# -- the space as its owner sees it ----------------------------------------------------------------------


async def my_space(session: AsyncSession, principal: Principal, space: Space) -> MySpace:
    """`getMySpace`: its state, this month's spend against the cap, what it holds and its policy."""
    from .my_waiting import waiting_for

    now = utcnow()
    automations = (await automations_of(session, space, now=now)).automations
    discussions = await session.execute(
        select(func.count())
        .select_from(AgentSessionRecord)
        .where(
            AgentSessionRecord.kind == "conversation",
            AgentSessionRecord.user_id == space.user.id,
            AgentSessionRecord.org_id == space.organisation.id,
        )
    )
    runs_open = await session.execute(
        select(func.count())
        .select_from(WorkItem)
        .where(WorkItem.project_id == space.project.id, WorkItem.closed_at.is_(None))
    )
    waiting = await waiting_for(session, principal, org=space.organisation.slug, limit=1)
    return MySpace(
        id=space.project.id,
        org=space.organisation.slug,
        created_at=space.project.created_at,
        state=await space_state(session, space.project),
        month=SpaceMonth(
            period=month_start(now).strftime("%Y-%m"),
            spent_usd=await month_spent(session, space.project, now),
            cap_usd=await month_cap(session, space),
        ),
        counts=MySpaceCounts(
            discussions=int(discussions.scalar_one()),
            automations_active=sum(1 for one in automations if one.state == "active"),
            runs_open=int(runs_open.scalar_one()),
            waiting=waiting.count,
        ),
        policy=await space_policy(session, space),
    )


__all__ = [
    "EVENT_RULE",
    "FROZEN_CODE",
    "RECIPE",
    "STOPPED_CODE",
    "TASK",
    "Listed",
    "Runs",
    "Space",
    "automations_of",
    "chat_digest",
    "delete",
    "month_cap",
    "month_spent",
    "my_space",
    "pause",
    "resume",
    "space_of",
    "space_policy",
    "space_state",
]
