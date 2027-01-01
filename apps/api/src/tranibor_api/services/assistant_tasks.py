# SPDX-License-Identifier: Apache-2.0
"""An assistant's tasks: subscriptions, schedules per subscriber, `poll`, runs (S63-13, ADR 0137).

A task is a workflow of the plugin run in the SUBSCRIBER's personal space: one work item per run
(`tracker: internal`), the subscriber as initiator, the task named in the work item's `documents.task`.
Nothing here changes a Temporal workflow: the scheduler is a periodic job of the API (`task_loop`) that
opens ordinary work items, the way a person's click does.

Who the initiator is follows the trigger (ADR 0273 §12, S89-59): a click (`on_demand`) is the person at the
door, `person:<email>`; a schedule, a poll or an event is the person's standing subscription, never the person
signed in, `subscriber:<email>`. Such a run names the person for a restricted read only while the delegation
in `documents.task.delegation_id` holds (`knowledge/on_behalf.py`).

- **schedule**: the cron is read in the subscriber's IANA time zone (`tranibor_core.cron`). The window is
  the last fire minute within `CATCH_UP` of the clock; it is CLAIMED by one conditional update of
  `last_window`, and the work item's key carries the window, so a second pass, a second replica or a
  retried run opens one work item (ADR 0008). A window missed for longer than `CATCH_UP` is skipped.
- **poll**: on its window, the declared read operation is called through the broker under the
  connector's own (service) identity; the run starts only when `when` holds, once per object
  (`idempotency` pointer): the keys seen are kept on the subscription and in the work item's key.
- **trigger** (S63-21): an event of ADR 0113 posted to the installation's task door names its subscriber
  by a JSON pointer; it starts the task in that person's personal space under the same gate as a window
  (`gate`: audience, delegation, budget) and the same `start_run`, once per event id
  (`services/task_events.py`). Nothing here polls: `run_due` ignores the kind.
- **on demand**: `run_now`, with the caller as initiator; no delegation is needed (the session's identity).
- **delegation**: a task with `delegation: read_only` can be subscribed, but its scheduled and polled runs
  are REFUSED with a reason unless the subscription's standing delegation (S63-14,
  `assistant_delegations`) is valid at the run's clock. A polled read under it is made as the person (the
  need's identity, the delegation's offline token or connected account) and journaled with the
  delegation's id. Its on-demand run needs none.
- **budget**: a run is refused when the subscriber's month, then the installation's month, is spent.
- **inputs, confirmation, delivery, cap** (S63-75, ADR 0239): a run started from a conversation takes `fields`
  (a question, the focus card the person's own turn captured, references to files), checked by the creation
  path of work items against the task workflow's `metadata.inputs`; it is the ONLY thing the run knows of the
  person's data (it never reads the platform as them). A task with `confirm: proposal` is not started by the
  model's `run_task` but proposed (`conversation_tasks`) and started by the person's confirmation. A run
  started from a conversation remembers it (`documents.task.conversation_id`) for the `conversation` delivery
  (`task_delivery`). `max_cost_usd` (task) and `policy.budget.per_task_run_usd` (assistant) are the run's own
  budget: the work item's `budget_usd`, which the budget ladder charges to the personal space and enforces.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core import parse_workflow, utcnow
from tranibor_core.cron import next_fire

from ..audit import record as audit
from ..db.models import (
    AssistantInstallation,
    AssistantRead,
    AssistantToolBinding,
    ConnectorOperation,
    Delegation,
    Membership,
    Organization,
    OrgConnector,
    User,
    WorkItem,
)
from ..db.models import TaskSubscription as Subscription
from ..decision_session import require_person_session
from ..errors import ApiError, conflict, not_found, unprocessable
from ..rbac import SYSTEM, Permission, Principal
from ..schemas import WorkItemCreate
from ..schemas.tasks import TaskSubscriptionPut
from . import (
    assistant_delegations,
    assistants,
    confidential,
    personal_notices,
    place_notices,
    plugin_files,
    space_policy,
)
from .assistant_access import caps_of, holds, month_spend
from .assistant_conversations import audience_installation
from .assistant_memory import subjects_in
from .broker import BrokerTool, call
from .definitions import active_workflow_named, policy_engine, publish_workflow
from .handed_files import HandedFile, hand_files
from .initiator import initiator
from .org_groups import groups_of
from .routing import validate_fields, with_defaults
from .spaces import space_of
from .task_poll import due_objects
from .tickets import create_work_item, start_work_item

log = structlog.get_logger("choregos.assistant_tasks")

#: How far back a window is still run: a loop that was late by a few passes runs the window it missed, one
#: that was down for longer skips it rather than run it late (as the schedules of workflows, S38-11).
CATCH_UP = timedelta(minutes=60)
#: The keys a poll remembers per subscription: the newest ones.
MAX_SEEN = 2000
INTERVAL_S = 60.0
#: The open runs of one task a click reads to find the one it joins: a space holds a handful at most.
OPEN_RUNS_READ = 20
#: The most the fields of one run weigh once serialised: a question, a card, file references, not a file.
MAX_FIELDS_BYTES = 64 * 1024

DELEGATION_REFUSAL = (
    "this task reads on the subscriber's behalf and has no standing delegation: agree to it "
    "(POST /me/delegations) for its scheduled runs, or run it on demand"
)
#: The one trigger a person starts at the door, in their own session (ADR 0137 §2).
ON_DEMAND = "on_demand"


def run_initiator(trigger: str, email: str) -> str:
    """Who a run of a task is started by: `person:<email>` for a click, `subscriber:<email>` for every
    trigger the person's standing subscription fires while they are away (ADR 0273 §12)."""
    return initiator("person" if trigger == ON_DEMAND else "subscriber", email)


# -- the manifest ------------------------------------------------------------------------------------------


def task_declaration(document: dict[str, Any], task: str) -> dict[str, Any] | None:
    return next(
        (t for t in document.get("tasks") or [] if isinstance(t, dict) and t.get("name") == task), None
    )


def trigger_declaration(task: dict[str, Any], kind: str) -> dict[str, Any] | None:
    return next(
        (t for t in task.get("triggers") or [] if isinstance(t, dict) and t.get("kind") == kind), None
    )


async def _task_of(
    session: AsyncSession, principal: Principal, org: str, slug: str, task: str
) -> tuple[Organization, AssistantInstallation, dict[str, Any], dict[str, Any]]:
    organisation, row = await audience_installation(session, principal, org, slug)
    document = await assistants.manifest(session, row)
    declared = task_declaration(document, task) if document is not None else None
    if document is None or declared is None:
        raise not_found("Task", task)
    return organisation, row, document, declared


# -- the clock ---------------------------------------------------------------------------------------------


def latest_window(cron: str, timezone: str, now: datetime) -> datetime | None:
    """The last fire minute (UTC) of `cron`, read in `timezone`, within `CATCH_UP` before `now`."""
    window: datetime | None = None
    moment = next_fire(cron, now - CATCH_UP - timedelta(minutes=1), timezone)
    while moment <= now:
        window = moment
        moment = next_fire(cron, moment, timezone)
    return window


def _stamp(window: datetime) -> str:
    return window.astimezone(UTC).strftime("%Y%m%dT%H%MZ")


# -- subscriptions -----------------------------------------------------------------------------------------


async def find(session: AsyncSession, user_id: str, installation_id: str, task: str) -> Subscription | None:
    return (
        await session.execute(
            select(Subscription).where(
                Subscription.user_id == user_id,
                Subscription.installation_id == installation_id,
                Subscription.task == task,
            )
        )
    ).scalar_one_or_none()


def _trigger_of(declared: dict[str, Any], body: TaskSubscriptionPut) -> dict[str, Any]:
    trigger = trigger_declaration(declared, body.kind)
    if trigger is None:
        kinds = sorted({str(t.get("kind")) for t in declared.get("triggers") or []})
        raise unprocessable(f"the task `{declared['name']}` has no `{body.kind}` trigger (it has: {kinds})")
    if body.kind in ("on_demand", "trigger"):
        if body.cron or body.timezone:
            raise unprocessable(f"a `{body.kind}` trigger has no cron and no time zone")
        return {"kind": body.kind}
    own_hour = bool(trigger.get("user_timezone"))
    cron = body.cron or str(trigger["cron"])
    if cron != trigger["cron"] and not (body.kind == "schedule" and own_hour):
        raise unprocessable("only a schedule that is read in the person's time zone may change its cron")
    if body.timezone and not own_hour:
        raise unprocessable("this trigger is not read in the person's time zone (`user_timezone`)")
    timezone = body.timezone or "UTC"
    try:
        next_fire(cron, utcnow(), timezone)
    except ValueError as error:
        raise unprocessable(str(error)) from error
    return {"kind": body.kind, "cron": cron, "timezone": timezone}


async def put_subscription(
    session: AsyncSession,
    principal: Principal,
    org: str,
    slug: str,
    task: str,
    body: TaskSubscriptionPut,
    *,
    now: datetime | None = None,
) -> tuple[Subscription, dict[str, Any]]:
    """Subscribe, or change the trigger, the time zone or the switch of the caller's subscription. A new
    or changed schedule starts at the window after `now`: it never runs a window that passed before."""
    now = now or utcnow()
    organisation, row, _, declared = await _task_of(session, principal, org, slug, task)
    trigger = _trigger_of(declared, body)
    sub = await find(session, principal.user_id, row.id, task)
    if sub is None:
        sub = Subscription(
            org_id=organisation.id,
            installation_id=row.id,
            user_id=principal.user_id,
            task=task,
            trigger=trigger,
            enabled=body.enabled,
            seen_keys=[],
        )
        session.add(sub)
    elif sub.trigger != trigger:
        sub.trigger = trigger
        sub.seen_keys = []
    sub.enabled = body.enabled
    sub.last_refusal = None
    if trigger["kind"] in ("schedule", "poll"):
        window = latest_window(trigger["cron"], trigger["timezone"], now)
        if window is not None and sub.last_window is None:
            sub.last_window = _stamp(window)
    await session.flush()
    await _trace(session, principal, row, "assistant.task.update", task)
    return sub, declared


async def _trace(
    session: AsyncSession, principal: Principal, row: AssistantInstallation, action: str, task: str
) -> None:
    """The person's own automation: which task of which assistant, never its inputs (ADR 0359)."""
    await audit(
        session,
        principal,
        action,
        org_id=row.org_id,
        target_type="assistant",
        target_id=row.id,
        task=task,
    )


async def get_subscription(
    session: AsyncSession, principal: Principal, org: str, slug: str, task: str
) -> tuple[Subscription, dict[str, Any]]:
    _, row, _, declared = await _task_of(session, principal, org, slug, task)
    sub = await find(session, principal.user_id, row.id, task)
    if sub is None:
        raise not_found("Task subscription", task)
    return sub, declared


async def delete_subscription(
    session: AsyncSession, principal: Principal, org: str, slug: str, task: str
) -> None:
    _, row, _, _ = await _task_of(session, principal, org, slug, task)
    sub, _ = await get_subscription(session, principal, org, slug, task)
    await session.delete(sub)
    await session.flush()
    await _trace(session, principal, row, "assistant.task.delete", task)


# -- starting a run ----------------------------------------------------------------------------------------


def _user_principal(user: User) -> Principal:
    return Principal(user_id=user.id, email=user.email, display_name=user.display_name or "")


async def over_budget(
    session: AsyncSession, row: AssistantInstallation, document: dict[str, Any], user_id: str
) -> str | None:
    """The subscriber's month, then the installation's (ADR 0137 point 1), then the space's (ADR 0348 §6)."""
    caps = caps_of(document, row)
    cap = caps.get("per_user_month_usd")
    if cap is not None and await month_spend(session, row.id, user_id) >= cap:
        return "the subscriber's monthly budget for this assistant is spent"
    cap = caps.get("per_installation_month_usd")
    if cap is not None and await month_spend(session, row.id) >= cap:
        return "the installation's monthly budget is spent"
    # The organisation's space policy (ADR 0348 §6): its audience, and the person's month across their space,
    # every installation and automation together.
    organisation = await session.get(Organization, row.org_id)
    user = await session.get(User, user_id)
    if organisation is None or user is None:
        return None
    return await space_policy.over_budget(session, await space_of(session, organisation, user))


async def _task_workflow(
    session: AsyncSession, row: AssistantInstallation, declared: dict[str, Any]
) -> tuple[Any, str]:
    """The task's workflow as the plugin ships it, parsed, and its text."""
    text = await plugin_files.plugin_text(session, row.org_id, row.plugin, str(declared["workflow"]))
    if text is None:
        raise conflict(f"the plugin `{row.plugin}` no longer ships `{declared['workflow']}`")
    workflow, report = parse_workflow(text, strict=False, recorded=True)
    if not report.valid:
        raise unprocessable(
            f"the workflow `{declared['workflow']}` of the task is invalid",
            [{"loc": [i.path or ""], "msg": i.message, "code": i.code} for i in report.errors],
        )
    return workflow, text


async def check_inputs(
    session: AsyncSession, row: AssistantInstallation, declared: dict[str, Any], fields: dict[str, Any] | None
) -> dict[str, Any]:
    """The inputs of a run, refused (422, with their path) unless the task workflow's `metadata.inputs`
    accepts them: the check the creation of the work item makes, run early so that a proposal is never made
    for inputs that could not start. Returns them."""
    inputs = _checked_fields(fields)
    workflow, _ = await _task_workflow(session, row, declared)
    inputs = with_defaults(workflow.metadata.inputs, inputs)
    validate_fields(workflow.metadata.inputs, inputs, workflow.metadata.name)
    return inputs


async def _publish_task_workflow(
    session: AsyncSession, row: AssistantInstallation, declared: dict[str, Any], space_id: str, space: Any
) -> tuple[str, Any]:
    """The task's workflow, published in the personal space when it is not there at that text; its name and
    parsed form."""
    workflow, text = await _task_workflow(session, row, declared)
    name = workflow.metadata.name
    current = await active_workflow_named(session, space_id, name)
    if current is None or current.yaml != text:
        await publish_workflow(
            session,
            SYSTEM,
            space,
            text,
            source="plugin",
            origin=f"plugin:{row.plugin}/{declared['workflow']}"[:200],
            recorded=True,
        )
    return name, workflow


async def _run_budget(
    session: AsyncSession, row: AssistantInstallation, declared: dict[str, Any], space_id: str, workflow: Any
) -> float | None:
    """The run's budget: `run_cap`, never wider than the workflow's `budget.ticket_usd` nor the space's
    policy (a budget given at launch may only tighten them, and a manifest must not make its task unstartable
    by naming a cap above what the space allows). `None`: no cap declared, the work item's budget is the
    workflow's, as before."""
    cap = run_cap(await assistants.manifest(session, row), row, declared)
    if cap is None:
        return None
    ceilings = [(await policy_engine(session, space_id)).budget_ticket(None)]
    if workflow.budget is not None and workflow.budget.ticket_usd is not None:
        ceilings.append(float(workflow.budget.ticket_usd))
    return min(cap, *ceilings)


def run_cap(
    document: dict[str, Any] | None, row: AssistantInstallation, declared: dict[str, Any]
) -> float | None:
    """The most one run of the task may spend: the tighter of the task's `max_cost_usd` and the assistant's
    `per_task_run_usd` (manifest, then the installation's overrides); `None` when neither is set."""
    found: list[float] = []
    value = declared.get("max_cost_usd")
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        found.append(float(value))
    shared = caps_of(document, row).get("per_task_run_usd")
    if shared is not None and shared > 0:
        found.append(shared)
    return min(found) if found else None


def _checked_fields(fields: dict[str, Any] | None) -> dict[str, Any]:
    if fields is None:
        return {}
    if not isinstance(fields, dict):
        raise unprocessable("the fields of a run are an object")
    if len(json.dumps(fields, ensure_ascii=False, default=str)) > MAX_FIELDS_BYTES:
        raise unprocessable(f"the fields of a run weigh at most {MAX_FIELDS_BYTES // 1024} kB")
    return dict(fields)


def _makes_a_recipe(row: AssistantInstallation, declared: dict[str, Any]) -> bool:
    """Whether the task is the house assistant's `make` (ADR 0309 §5): its fields may name tools."""
    from tranibor_core.make import TASK

    from .ask_install import PLUGIN

    return row.plugin == PLUGIN and declared.get("name") == TASK


async def start_run(  # noqa: PLR0913 - one run: who, what, why, keyword-only
    session: AsyncSession,
    *,
    organisation: Organization,
    row: AssistantInstallation,
    user: User,
    declared: dict[str, Any],
    key_suffix: str,
    trigger: str,
    object_key: str | None = None,
    title_suffix: str = "",
    delegation_id: str | None = None,
    fields: dict[str, Any] | None = None,
    conversation_id: str | None = None,
    handed: Sequence[HandedFile] = (),
    documents: dict[str, Any] | None = None,
    subscription_id: str | None = None,
) -> tuple[WorkItem, bool]:
    """One work item of the task in the subscriber's personal space; `(item, created)`. The key makes the run
    idempotent: the same window or the same object finds the work item it opened. Its initiator follows
    `trigger` (`run_initiator`).

    `fields` are the run's inputs (S63-75): the work item's fields, refused (422, with their path) unless the
    task workflow's `metadata.inputs` accepts them, the way the creation of any work item does.
    `conversation_id` is the discussion the run was started from, for the `conversation` delivery. The run's
    budget is `run_cap`, tightened to what the workflow and the space's policy allow.

    `handed` are files handed to the work item before it starts (ADR 0201), as a person's own hand would: the
    `make` task's discussion files (S97-08), which its job step reads. `documents` are kept beside `task` in
    the work item's documents (what the make handed, by discussion file).

    `subscription_id` names the subscription whose head the run's output is copied to once it ends in success
    (S103-01, ADR 0335): a run the subscription started, or one its subscriber started from the task's page;
    never one started from a discussion, which answers the discussion."""
    inputs = _checked_fields(fields)
    space = await space_of(session, organisation, user)
    if _makes_a_recipe(row, declared):
        # A recipe's `tools` (ADR 0334 §1): only reads its person may call in Ask, else 422 before anything.
        from .recipe_tools import check_at_start

        await check_at_start(session, space, user, inputs)
    name, workflow = await _publish_task_workflow(session, row, declared, space.id, space)
    task = str(declared["name"])
    key = f"TASK-{task}-{user.id[:8]}-{key_suffix}"[:255]
    existing = (
        await session.execute(
            select(WorkItem).where(WorkItem.project_id == space.id, WorkItem.tracker_key == key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False
    budget = await _run_budget(session, row, declared, space.id, workflow)
    try:
        async with session.begin_nested():
            item = await create_work_item(
                session,
                _user_principal(user),
                space,
                WorkItemCreate(
                    title=f"{task}{title_suffix}"[:500],
                    workflow=name,
                    labels=[f"task:{row.slug}:{task}"],
                    fields=inputs,
                    budget_usd=budget,
                    start=False,
                ),
                key=key,
                initiated_by=run_initiator(trigger, user.email),
            )
            item.documents = {
                **(item.documents or {}),
                "task": {
                    "installation": row.slug,
                    "installation_id": row.id,
                    "task": task,
                    "trigger": trigger,
                    "object": object_key,
                    "delegation_id": delegation_id,
                    "deliver": list(declared.get("deliver") or ["inbox"]),
                    # Which outputs are delivered (#1739); absent: every one.
                    **(
                        {"deliver_outputs": list(declared["deliver_outputs"])}
                        if declared.get("deliver_outputs")
                        else {}
                    ),
                    **({"conversation_id": conversation_id} if conversation_id else {}),
                    **({"subscription_id": subscription_id} if subscription_id else {}),
                },
                **(documents or {}),
            }
            await session.flush()
            if handed:
                from ..object_store import object_store

                await hand_files(
                    session, object_store(), _user_principal(user), space, item, workflow, list(handed)
                )
    except IntegrityError:
        raced = (
            await session.execute(
                select(WorkItem).where(WorkItem.project_id == space.id, WorkItem.tracker_key == key)
            )
        ).scalar_one_or_none()
        if raced is None:
            raise
        return raced, False
    await start_work_item(space, item, session)
    return item, True


async def open_run(
    session: AsyncSession, organisation: Organization, user_id: str, row: AssistantInstallation, task: str
) -> tuple[WorkItem, str] | None:
    """The open run of `task` in the person's space that a click joins (ADR 0348 §9), with the space's slug:
    the newest work item of the task that has not ended and was not started from a discussion. `None`: no
    such run, and the click starts one."""
    user = await session.get(User, user_id)
    if user is None:
        return None
    space = await space_of(session, organisation, user)
    candidates = (
        (
            await session.execute(
                select(WorkItem)
                .where(
                    WorkItem.project_id == space.id,
                    WorkItem.closed_at.is_(None),
                    WorkItem.documents["task"]["installation_id"].as_string() == row.id,
                    WorkItem.documents["task"]["task"].as_string() == task,
                )
                .order_by(WorkItem.created_at.desc())
                .limit(OPEN_RUNS_READ)
            )
        )
        .scalars()
        .all()
    )
    # A run started from a discussion answers that discussion, with its own inputs: a click never joins it.
    found = next(
        (item for item in candidates if not (item.documents or {})["task"].get("conversation_id")), None
    )
    return (found, space.slug) if found is not None else None


async def run_now(  # noqa: PLR0913 - one click: who, what, with which inputs, keyword-only
    session: AsyncSession,
    principal: Principal,
    org: str,
    slug: str,
    task: str,
    *,
    now: datetime | None = None,
    fields: dict[str, Any] | None = None,
    conversation_id: str | None = None,
    handed: Sequence[HandedFile] = (),
    documents: dict[str, Any] | None = None,
    join_open: bool = False,
) -> tuple[WorkItem, str]:
    """`POST …/tasks/{task}/run`: the caller starts the task, under the session's identity, with no
    delegation. Returns the work item and the project slug.

    `join_open` is the click on the task's own page (ADR 0348 §9): while a run of the task started outside
    a discussion is open in the caller's space (a click's, a schedule's, a poll's, an event's), that run is
    answered and nothing starts; `again=true` on the route asks for another. A run started from a
    discussion carries its own inputs and answers that discussion: it neither joins nor is joined.

    A task with `confirm: proposal` is started by the person's own gesture only (a session, never an API
    token), the confirmation of a proposal or their click: it spends on their behalf. `fields` and
    `conversation_id` are `start_run`'s (S63-75)."""
    now = now or utcnow()
    organisation, row, document, declared = await _task_of(session, principal, org, slug, task)
    if trigger_declaration(declared, "on_demand") is None:
        raise conflict(f"the task `{task}` has no `on_demand` trigger")
    if declared.get("confirm") == "proposal":
        require_person_session(principal, f"starting the task `{task}`")
    if join_open and not (fields or conversation_id or handed):
        joined = await open_run(session, organisation, principal.user_id, row, task)
        if joined is not None:
            return joined
    status, _ = await assistants.refresh(session, row)
    if status != assistants.READY:
        raise conflict(f"`{slug}` is {status}: its tasks cannot run until its readiness is complete")
    refused = await over_budget(session, row, document, principal.user_id)
    if refused:
        raise conflict(refused)
    user = await session.get(User, principal.user_id)
    if user is None:
        raise not_found("User", principal.user_id)
    sub = await find(session, user.id, row.id, task)
    item, _ = await start_run(
        session,
        organisation=organisation,
        row=row,
        user=user,
        declared=declared,
        key_suffix=f"manual-{_stamp(now)}-{utcnow().strftime('%S%f')}",
        trigger=ON_DEMAND,
        title_suffix=f" — {now:%Y-%m-%d %H:%M} UTC",
        fields=fields,
        conversation_id=conversation_id,
        handed=handed,
        documents=documents,
        # From the task's page, the subscriber's own run writes their subscription's head (ADR 0335 point 2).
        subscription_id=sub.id if sub is not None and conversation_id is None else None,
    )
    if sub is not None:
        sub.last_run_at = now
    space = await space_of(session, organisation, user)
    return item, space.slug


# -- the poll ----------------------------------------------------------------------------------------------


async def read_operation(
    session: AsyncSession,
    row: AssistantInstallation,
    operation: str,
    arguments: dict[str, Any],
    *,
    delegation: Delegation | None = None,
    now: datetime | None = None,
    journal_for: tuple[str, str] | None = None,
    lines: list[AssistantRead] | None = None,
) -> Any:
    """The structured result of a read operation `<need>__<operation>` the installation's need is bound to,
    called through the broker under the connector's own identity (`service`), or, under a standing
    delegation (S63-14), as the person the need's identity says. A delegated read is judged first
    (`assistant_delegations.guard_read`: a write is refused, `DelegationRefused`) and journaled with the
    delegation's id. `journal_for=(user_id, task)` also writes the line of the reads journal (S63-16): the
    poll's read has no work item yet, so the line names the task and the delegation; it is appended to
    `lines` so that the caller can add the work item once there is exactly one."""
    need, _, name = operation.partition("__")
    binding = (
        await session.execute(
            select(AssistantToolBinding).where(
                AssistantToolBinding.installation_id == row.id,
                AssistantToolBinding.need == need,
                AssistantToolBinding.enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    if binding is not None and name in (binding.disabled_operations or []):
        # OR-1210 (ADR 0281): switched off for this installation, whatever the connector's rule.
        raise ValueError(f"`{name}` of the need `{need}` is switched off for this assistant")
    connector = await session.get(OrgConnector, binding.connector_id) if binding is not None else None
    op = (
        (
            await session.execute(
                select(ConnectorOperation).where(
                    ConnectorOperation.connector_id == connector.id,
                    ConnectorOperation.name == name,
                    ConnectorOperation.policy == "allowed",
                )
            )
        ).scalar_one_or_none()
        if connector is not None
        else None
    )
    if connector is None or op is None or binding is None:
        raise ValueError(f"the need `{need}` is not bound to a connector that serves `{name}`")
    acting = None
    if delegation is not None:
        acting = await assistant_delegations.guard_read(
            session, delegation, row, need=need, access=op.access, binding=binding, operation=name, now=now
        )
    elif op.access != "read":
        raise ValueError(f"the need `{need}` is not bound to a connector that serves the read `{name}`")
    status, result = await call(
        session, BrokerTool(name=operation, connector=connector, operation=op), arguments, acting=acting
    )
    if delegation is not None and status == 200 and journal_for is None:
        await assistant_delegations.journal(
            session, delegation, need=need, operation=operation, result=result, now=now
        )
    if journal_for is not None and status == 200:
        found = subjects_in(result.get("structuredContent"))
        line = AssistantRead(
            org_id=row.org_id,
            installation_id=row.id,
            user_id=journal_for[0],
            task=journal_for[1],
            need=need,
            operation=operation,
            subject_type=found[0]["type"] if found else None,
            subject_key=found[0]["key"] if found else None,
            delegation_id=delegation.id if delegation is not None else None,
            at=now or utcnow(),
        )
        session.add(line)
        if lines is not None:
            lines.append(line)
    if status != 200:
        raise ValueError(f"`{operation}` answered {status}: {str(result.get('error') or result)[:200]}")
    structured = result.get("structuredContent")
    if structured is not None:
        return structured
    for part in result.get("content") or []:
        if isinstance(part, dict) and part.get("type") == "text":
            try:
                return json.loads(str(part.get("text")))
            except ValueError:
                return None
    return None


async def _poll(  # noqa: PLR0913 - one poll: who, what, when, under which delegation
    session: AsyncSession,
    sub: Subscription,
    organisation: Organization,
    row: AssistantInstallation,
    user: User,
    declared: dict[str, Any],
    window: datetime,
    *,
    delegation: Delegation | None = None,
    now: datetime | None = None,
) -> list[str]:
    """Call the poll's operation, test `when`, start one run per object not seen; the keys started."""
    poll = trigger_declaration(declared, "poll") or {}
    lines: list[AssistantRead] = []
    try:
        result = await read_operation(
            session,
            row,
            str(poll["operation"]),
            dict(poll.get("arguments") or {}),
            delegation=delegation,
            now=now,
            journal_for=(user.id, str(declared["name"])),
            lines=lines,
        )
    except ValueError as failure:
        sub.last_refusal = str(failure)[:500]
        return []
    due = due_objects(dict(poll.get("when") or {}), poll.get("idempotency"), result)
    seen = list(sub.seen_keys or [])
    started: list[str] = []
    items: list[WorkItem] = []
    for object_key in due:
        if object_key in seen:
            continue
        digest = object_key.removeprefix("sha256:")[:24]
        suffix = "obj-" + "".join(c if c.isalnum() else "-" for c in digest)[:48]
        item, _created = await start_run(
            session,
            organisation=organisation,
            row=row,
            user=user,
            declared=declared,
            key_suffix=suffix,
            trigger="poll",
            delegation_id=delegation.id if delegation is not None else None,
            object_key=object_key,
            title_suffix=f" — {object_key}"[:120],
            subscription_id=sub.id,
        )
        seen.append(object_key)
        started.append(object_key)
        items.append(item)
    if len(items) == 1:  # one read, one run: the line names the work item (several: the task and the poll)
        for line in lines:
            line.work_item_key = items[0].tracker_key
    sub.seen_keys = seen[-MAX_SEEN:]
    sub.last_refusal = None
    return started


# -- the scheduler -----------------------------------------------------------------------------------------


async def _claim(session: AsyncSession, sub: Subscription, window: datetime) -> bool:
    """Take the window for this pass: one conditional update, so two passes never both run it."""
    stamp = _stamp(window)
    claimed = await session.execute(
        update(Subscription)
        .where(
            Subscription.id == sub.id,
            (Subscription.last_window.is_(None)) | (Subscription.last_window != stamp),
        )
        .values(last_window=stamp)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(sub)
    return bool(claimed.rowcount)  # type: ignore[attr-defined]


async def _organisation_role(session: AsyncSession, organisation: Organization, user: User) -> Role | None:
    """The subscriber's role in the organisation itself, read from their membership now; `None` for a person
    who is not, or no longer, a member of it (a project role alone is not one)."""
    found = (
        await session.execute(
            select(Membership.role).where(
                Membership.org_id == organisation.id,
                Membership.user_id == user.id,
                Membership.project_id.is_(None),
            )
        )
    ).scalar_one_or_none()
    return Role(found) if found is not None else None


@dataclass(slots=True)
class Gate:
    """What a run of a subscription is judged on: the entities, the delegation, and why it is refused."""

    organisation: Organization
    row: AssistantInstallation
    user: User
    declared: dict[str, Any] | None
    delegation: Delegation | None
    refusal: str | None


async def gate(session: AsyncSession, sub: Subscription, now: datetime) -> Gate | None:
    """The rules every kind of run shares (a window, an object, an event): the task is still declared, the
    installation ready, the subscriber still in the audience, the delegation valid when the task needs
    one, then the budget. `None` when the organisation, the installation or the person is gone."""
    organisation = await session.get(Organization, sub.org_id)
    row = await session.get(AssistantInstallation, sub.installation_id)
    user = await session.get(User, sub.user_id)
    if organisation is None or row is None or user is None:
        return None
    document = await assistants.manifest(session, row)
    declared = task_declaration(document, sub.task) if document is not None else None
    refusal: str | None = None
    delegation: Delegation | None = None
    delegation_refusal: str | None = None
    if declared is not None and declared.get("delegation") == "read_only":
        # Judged first, whatever else refuses the run: a delegation that does not hold is marked at once.
        delegation = await session.get(Delegation, sub.delegation_id) if sub.delegation_id else None
        delegation_refusal = (
            DELEGATION_REFUSAL
            if delegation is None
            else await assistant_delegations.check(session, delegation, now=now)
        )
    if document is None or declared is None:
        refusal = "the task is no longer declared by the assistant"
    elif row.status != assistants.READY:
        refusal = f"the installation is {row.status}"
    elif (role := await _organisation_role(session, organisation, user)) is None:
        # A subscription outlives its subscriber's membership: the person who left is judged on what they
        # hold now, never on a role made up for the check (ADR 0348 §10).
        refusal = "the subscriber is no longer a member of the organisation"
    elif not holds(
        Principal(
            user_id=user.id,
            email=user.email,
            org_roles={organisation.slug: role},
            confidential=await confidential.marked(session, {organisation.id: organisation.slug}),
            groups=await groups_of(session, user),
        ),
        Permission.ASSISTANT_USE,
        organisation.slug,
        row,
    ):
        refusal = "the subscriber is no longer in the assistant's audience"
    elif delegation_refusal is not None:
        refusal = delegation_refusal
    if refusal is None and declared is not None and declared.get("confirm") == "proposal":
        # A task that spends on a person's behalf waits for that person's confirmation.
        refusal = (
            "the task requires a person's confirmation (`confirm: proposal`): it is not started by a trigger"
        )
    if refusal is None and document is not None and declared is not None:
        refusal = await over_budget(session, row, document, user.id)
    return Gate(organisation, row, user, declared, delegation, refusal)


async def _run_one(session: AsyncSession, sub: Subscription, now: datetime) -> str | None:
    """One subscription's pass; returns what it started (`schedule:<window>` or `poll:<key>`), or nothing."""
    kind = str(sub.trigger.get("kind"))
    if kind not in ("schedule", "poll"):
        return None
    window = latest_window(str(sub.trigger["cron"]), str(sub.trigger.get("timezone") or "UTC"), now)
    if window is None or sub.last_window == _stamp(window):
        return None
    judged = await gate(session, sub, now)
    if judged is None:
        return None
    organisation, row, user, declared = judged.organisation, judged.row, judged.user, judged.declared
    delegation, refusal = judged.delegation, judged.refusal
    if refusal is not None or declared is None:
        if await _claim(session, sub, window):
            sub.last_refusal = refusal
            log.info("task.refused", task=sub.task, reason=refusal)
        return None
    if not await _claim(session, sub, window):
        return None
    if kind == "poll":
        started = await _poll(
            session, sub, organisation, row, user, declared, window, delegation=delegation, now=now
        )
        if started:
            sub.last_run_at = now
        return f"poll:{','.join(started)}" if started else None
    await start_run(
        session,
        organisation=organisation,
        row=row,
        user=user,
        declared=declared,
        key_suffix=_stamp(window),
        trigger="schedule",
        title_suffix=f" — {window:%Y-%m-%d %H:%M} UTC",
        delegation_id=delegation.id if delegation is not None else None,
        subscription_id=sub.id,
    )
    sub.last_run_at = now
    sub.last_refusal = None
    return f"schedule:{_stamp(window)}"


async def run_due(session: AsyncSession, now: datetime | None = None) -> dict[str, str]:
    """One scheduler pass over every enabled subscription (the platform scope): `{subscription id: what it
    started}`. A subscription that fails is logged and left for the next pass, never the others."""
    now = now or utcnow()
    started: dict[str, str] = {}
    subs = (
        (
            await session.execute(
                select(Subscription).where(Subscription.enabled.is_(True)).order_by(Subscription.id)
            )
        )
        .scalars()
        .all()
    )
    for sub in subs:
        try:
            async with session.begin_nested():
                what = await _run_one(session, sub, now)
        except (ApiError, ValueError) as failure:
            log.warning("task.pass_failed", task=sub.task, error=str(failure)[:200])
            continue
        if what:
            started[sub.id] = what
    return started


async def task_loop(interval_s: float = INTERVAL_S) -> None:
    """Background task of the API: the scheduler pass (the task subscriptions, then the artifacts made again
    on their owners' schedules, S97-11), then the delivery pass, then the expiry of the recipes' batches of
    writes (ADR 0334 §4), then the sweep of a space's stale work items (ADR 0348 §9), each minute. A failed
    pass does not stop the API."""
    import asyncio

    from ..db.session import session_scope
    from . import (
        account_reminders,
        code_sessions,
        default_responsible,
        make_again,
        stale_runs,
        write_batches,
    )
    from .task_delivery import deliver_pending

    while True:
        try:
            async with session_scope(orgs="*") as session:
                await run_due(session)
            async with session_scope(orgs="*") as session:
                await make_again.run_due(session)
            async with session_scope(orgs="*") as session:
                await deliver_pending(session)
            async with session_scope(orgs="*") as session:
                await assistant_delegations.remind_expiring(session)
            async with session_scope(orgs="*") as session:
                # A recipe's batch of writes not confirmed in 7 days expires (ADR 0334 §4).
                await write_batches.expire_due(session)
            async with session_scope(orgs="*") as session:
                # A code session that stopped beating or passed its expiry ends: key and token revoked,
                # spend booked, its item released paused, its person told (ADR 0344 §6, S104-06).
                await code_sessions.expire_due(session)
            # A space's work item whose interpreter has not moved for a day is stopped, its owner told
            # (ADR 0348 §9, S105-08): at most once per ten minutes, a bounded batch per pass.
            await stale_runs.sweep_when_due()
            # An account whose source renews no token ends soon: its person is told once (S100-23).
            await account_reminders.sweep_when_due()
            # An open work item nobody holds is given by its project's rule, and an offer nobody accepted in
            # time goes to the project's tech lead (ADR 0403).
            await default_responsible.sweep_when_due()
            await personal_notices.run_pass()
            await place_notices.run_pass()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("task.loop_failed", error=str(error)[:200])
        await asyncio.sleep(interval_s)
