# SPDX-License-Identifier: Apache-2.0
"""The reads of a task run's own agents (S63-13, S63-14, S63-16).

A task's workflow steps are ordinary runs of the personal space's work item (`documents.task`). When the
work item was started under a standing delegation (a scheduled or polled run), the agent's reads through the
broker are made as the person the need's identity says, judged by `assistant_delegations.guard_read` at each
call, and a write is refused (`write_under_delegation`: a task has no conversation to confirm it in). A run
the person started on demand reads under the session's identity (ADR 0137 point 2): a need bound in a
person's mode (`user_exchange`, `user_consent`) reads as the person whose space it is, from the token sealed
at their sign-in, exactly as their conversation does; it never falls back to the connector's own account.
A run nobody started by hand (`subscriber:`) with no delegation never reads as the owner, whatever the task
(#3404): see the recipe rule below, which applies to it too; what stops is then its subscription.
Every read of a task run, delegated or not, is a line of the reads journal naming the work item (and the
delegation), never the content.

A connector the installation binds to no need (an agent reaching it by its own grant) keeps the run's own
identity and is not judged here: only the needs of the installation are the delegation's.

A recipe's run (the `make` task's work item, ADR 0334 §3) reads as its owner when their gesture started it
(`person:`): a connector it reaches by no need is called as the owner in the person's mode Ask calls it in,
and in its own identity, with the owner's member secrets (ADR 0278), only when it declares no person's mode.
This is the one rule of a recipe's reads, whatever door the call came through (its job step's tool bridge,
S102-02, or any other step of its work item). A run nobody started by hand (`subscriber:`, a schedule)
reaches only what needs no person: a call in the connector's own identity to a server that asks no member
secret, or a call a valid delegation covers. Any other call is refused `identity_unavailable` before anything
leaves, never made under the connector's own identity, and the schedule that started the run stops, saying
which operation and why (`make_again.stop_for`).

A connector whose server requires the member's own token on every call (`member_secret`, ADR 0334 §10) is a
person's mode too: called in its own identity FOR the owner, their token on the call; a scheduled run reaches
it only under a delegation, whose person's token then travels. An operation an administrator granted to the
owner's automations (`automation_grants`, ADR 0334 §10) is called in the connector's own identity, by hand or
on the schedule: the grant, checked before the call (`recipe_tools.check_grant`), is the standing permission.

A run its schedule started also stays within the organisation's policy (S108-02, ADR 0356,
`scheduled_reads`): a read in the person's name that is `forbidden`, or of a connector kept off schedules, is
refused `forbidden_by_policy` or `connector_off_schedule` and the schedule stops.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.make import TASK as MAKE_TASK

from ..db.models import (
    AssistantInstallation,
    AssistantRead,
    AssistantToolBinding,
    Delegation,
    Project,
    Run,
    TaskSubscription,
    User,
    WorkItem,
)
from ..schemas.delegations import ScheduleRefusedRead
from . import assistant_delegations, member_secrets
from .apps import personal
from .assistant_delegations import DelegationRefused
from .assistant_memory import subjects_in
from .broker import BrokerTool
from .identity_exchange import SERVICE, UNAVAILABLE, USER_CONSENT, USER_EXCHANGE, Acting


class NobodyBehind(DelegationRefused):
    """A call of a recipe's run that nobody started by hand would need a person (ADR 0334 §3): refused
    `identity_unavailable`, answered 422 as the broker answers an identity it cannot have, and never made
    under the connector's own identity."""

    status = 422

    def __init__(self, message: str) -> None:
        super().__init__(UNAVAILABLE, message)


@dataclass(frozen=True, slots=True)
class TaskRun:
    """The task a run belongs to: its work item, its installation and the delegation it started under."""

    item: WorkItem
    installation: AssistantInstallation
    delegation: Delegation | None


async def task_run_of(session: AsyncSession, run: Run) -> TaskRun | None:
    """`None` for a run that is not a step of a task's work item."""
    item = await session.get(WorkItem, run.work_item_id) if run.work_item_id else None
    task = (item.documents or {}).get("task") if item is not None else None
    if item is None or not isinstance(task, dict) or not task.get("installation_id"):
        return None
    installation = await session.get(AssistantInstallation, str(task["installation_id"]))
    if installation is None:
        return None
    delegation_id = task.get("delegation_id")
    delegation = await session.get(Delegation, str(delegation_id)) if delegation_id else None
    return TaskRun(item, installation, delegation)


async def _binding(
    session: AsyncSession, installation_id: str, connector_id: str
) -> AssistantToolBinding | None:
    return (
        (
            await session.execute(
                select(AssistantToolBinding).where(
                    AssistantToolBinding.installation_id == installation_id,
                    AssistantToolBinding.connector_id == connector_id,
                    AssistantToolBinding.enabled.is_(True),
                )
            )
        )
        .scalars()
        .first()
    )


async def _the_person(
    session: AsyncSession, found: TaskRun, binding: AssistantToolBinding | None
) -> Acting | None:
    """Who an on-demand step reads as: the owner of the personal space the task runs in, when the need is
    bound in a person's mode; `None` (the connector's own identity) for a `service` need or a connector the
    installation binds to no need."""
    if binding is None or binding.identity not in (USER_EXCHANGE, USER_CONSENT):
        return None
    return await _owner_as(session, found, binding.identity)


async def _owner_as(session: AsyncSession, found: TaskRun, mode: str) -> Acting:
    """The owner of the personal space the task runs in, called in the person's `mode`."""
    project = await session.get(Project, found.item.project_id)
    owner = project.owner_user_id if project is not None else None
    user = await session.get(User, owner) if owner else None
    if mode == member_secrets.MEMBER_SECRET:
        # ADR 0334 §10: the connector's own identity FOR the owner, whose own token goes with the call.
        return Acting(
            SERVICE,
            org_id=found.installation.org_id,
            actor=f"assistant:{found.installation.assistant_name}",
            person=user.id if user is not None else "",
        )
    # No owner found: an empty person, whose exchange fails typed; never the connector's own account.
    return Acting(
        USER_CONSENT if mode == USER_CONSENT else USER_EXCHANGE,
        user_id=user.id if user is not None else "",
        subject=(user.oidc_sub or user.id) if user is not None else "",
        org_id=found.installation.org_id,
        actor=f"assistant:{found.installation.assistant_name}",
    )


# -- a recipe's run (ADR 0334 §3) ----------------------------------------------------------------------------


def is_recipe(found: TaskRun) -> bool:
    """Whether the task run is a recipe's: a work item of the `make` task (S97-08, S97-11)."""
    task = (found.item.documents or {}).get("task")
    return isinstance(task, dict) and task.get("task") == MAKE_TASK


async def started_by_hand(session: AsyncSession, found: TaskRun, run: Run) -> bool:
    """Whether a member's own gesture started the run (`person:`, `mcp:`): a schedule (`subscriber:`), a
    trigger or a machine did not, nor a person who is no longer a member of the organisation."""
    initiator = found.item.initiated_by or run.initiated_by
    person = await member_secrets.person_of_initiator(session, initiator, found.installation.org_id)
    return person is not None


async def _recipe_person(
    session: AsyncSession, found: TaskRun, binding: AssistantToolBinding | None, tool: BrokerTool
) -> Acting | None:
    """Who a recipe's call is made as when no delegation holds: a need's binding says it; a connector the
    recipe reaches by no need is called as the owner in the person's mode Ask calls it in (ADR 0277, ADR 0282:
    a recipe's script calls what its owner calls in Ask, as Ask calls it), and in its own identity only when
    it declares no person's mode (the owner's member secrets still travel with a call they started): never
    under an identity the connector does not declare. Whoever started the run, the mode is the same; who may
    use it is `_refuse_unattended`'s."""
    if binding is not None:
        return await _the_person(session, found, binding)
    mode = _recipe_mode(binding, tool)
    if mode is not None:
        return await _owner_as(session, found, mode)
    return None


def _recipe_mode(binding: AssistantToolBinding | None, tool: BrokerTool) -> str | None:
    """The person's mode a recipe's call of `tool` is made in, or None for the connector's own identity: the
    need's binding when there is one, else the mode Ask calls the connector in (`_recipe_person`)."""
    if binding is not None:
        return binding.identity if binding.identity in (USER_EXCHANGE, USER_CONSENT) else None
    from .ask_sources import reach_identity

    return reach_identity(tool.connector)


def _why_a_person(tool: BrokerTool, acting: Acting | None, *, delegated: bool) -> str | None:
    """Why a call with nobody behind it would need a person, or None when it needs none: a person's mode the
    run holds no delegation for (the member's own token, `member_secret`, included), or a server that asks
    each member for a secret of their own (ADR 0278) when the call is not made as a person."""
    return _why_of_mode(
        tool,
        acting.mode if acting is not None else None,
        delegated=delegated,
        person=acting is not None and bool(acting.person),
    )


def _why_of_mode(tool: BrokerTool, mode: str | None, *, delegated: bool, person: bool = False) -> str | None:
    if mode in (USER_EXCHANGE, USER_CONSENT):
        if delegated:
            return None
        return f"it reads as you (`{mode}`) and you gave no delegation that covers it"
    if member_secrets.identifies_the_person(tool.connector):
        if delegated and person:
            return None
        return (
            f"it reads with your own token (`{member_secrets.MEMBER_SECRET}`) and you gave no delegation "
            "that covers it"
        )
    if member_secrets.declared(tool.connector):
        return f"the server of `{tool.connector.name}` asks each member for a secret of their own"
    return None


async def unattended_why(session: AsyncSession, installation_id: str, tool: BrokerTool) -> str | None:
    """Why a recipe's run nobody started by hand could not read `tool`, or None when it can (ADR 0334 §3):
    the rule `acting_for_read` applies at the call, read ahead of it so that the console can say it when a
    schedule is set (S102-06). A schedule's run of a recipe starts under no delegation (`make_again`), so
    none is counted."""
    binding = await _binding(session, installation_id, tool.connector.id)
    return _why_of_mode(tool, _recipe_mode(binding, tool), delegated=False)


async def delegable_mode(session: AsyncSession, installation_id: str, tool: BrokerTool) -> str | None:
    """The person's mode a scheduled run's READ of `tool` needs a standing delegation for (S102-12, ADR 0338
    §2): `user_exchange`, `user_consent` or `member_secret`; None for a write, for a read that needs no person
    (`unattended_why` lets it through), and for one no delegation lets through either (a server that asks each
    member for a secret of their own, which a delegation does not carry)."""
    if tool.is_write:
        return None
    binding = await _binding(session, installation_id, tool.connector.id)
    mode = _recipe_mode(binding, tool)
    if _why_of_mode(tool, mode, delegated=False) is None:
        return None
    if _why_of_mode(tool, mode, delegated=True, person=True) is not None:
        return None
    return mode or member_secrets.MEMBER_SECRET


async def _refuse_unattended(
    session: AsyncSession, found: TaskRun, tool: BrokerTool, acting: Acting | None, *, delegated: bool
) -> None:
    """A run nobody started by hand reaches only what needs no person; otherwise `NobodyBehind`, before
    anything leaves, and what started the run stops, saying which operation and why: a recipe's schedule
    (`make_again.stop_for`), or a task's subscription (`_stop_subscription`)."""
    why = _why_a_person(tool, acting, delegated=delegated)
    if why is None:
        return
    recipe = is_recipe(found)
    # A read a delegation would let through (S102-12): its page offers the agreement.
    agreeable = _why_a_person(tool, acting, delegated=True) is None
    sentence = (
        f"a scheduled run cannot call `{tool.name}`: {why}, and nobody stands behind a scheduled run; "
        "it was not called under the connector's own account either. "
        + (
            (
                "Run it by hand, or agree to the reads on its page and set the schedule again"
                if agreeable
                else "Run it by hand, or set the schedule again once the recipe reaches only what needs "
                "no person"
            )
            if recipe
            else "Run it on demand, or agree to a standing delegation that covers it "
            "(POST /me/delegations) and subscribe again"
        )
    )
    if recipe:
        from .make_again import stop_for  # `make_again` reaches the task loop, which reaches the broker

        await stop_for(session, found.item, sentence)
    else:
        await _stop_subscription(session, found.item, sentence)
    raise NobodyBehind(sentence)


async def _stop_subscription(session: AsyncSession, item: WorkItem, sentence: str) -> bool:
    """The subscription that started a task's run stops and says why (`enabled` false, `last_refusal` the
    sentence the person reads). Only while it is on; False when the run has none (ADR 0137 amendment)."""
    task = (item.documents or {}).get("task")
    subscription_id = task.get("subscription_id") if isinstance(task, dict) else None
    sub = await session.get(TaskSubscription, str(subscription_id)) if subscription_id else None
    if sub is None or not sub.enabled:
        return False
    sub.enabled = False
    sub.last_refusal = sentence[:500]
    await session.flush()
    return True


async def _off_schedule(
    session: AsyncSession, item: WorkItem | None, tool: BrokerTool
) -> list[ScheduleRefusedRead]:
    from . import make_jobs, scheduled_reads

    again = make_jobs.again_of(item) if item is not None else None
    if item is None or again is None or again.by != make_jobs.ON_SCHEDULE:
        return []
    project = await session.get(Project, item.project_id)
    return await scheduled_reads.refused_reads(session, project, [tool.name]) if project else []


async def off_schedule(session: AsyncSession, run: Run, tool: BrokerTool) -> bool:
    """Whether `run`, started by its schedule, may not make this read: it is then refused by the read's own
    path (`acting_for_read`), never turned into a proposal by a rule that asks a person first."""
    item = await session.get(WorkItem, run.work_item_id) if run.work_item_id else None
    return bool(await _off_schedule(session, item, tool))


async def _refuse_off_schedule(session: AsyncSession, found: TaskRun, tool: BrokerTool) -> None:
    """A run its schedule started never makes, in the person's name, a read the organisation forbids or keeps
    off schedules (S108-02, ADR 0356 §1, §2), judged at each call, delegated or not: refused with its code
    before anything leaves, and the schedule stops saying why. A run by hand, `again` and `replay` included,
    is not concerned."""
    refused = await _off_schedule(session, found.item, tool)
    if not refused:
        return
    from . import scheduled_reads
    from .make_again import stop_for  # `make_again` reaches the task loop, which reaches the broker

    await stop_for(session, found.item, scheduled_reads.summary(refused))
    raise DelegationRefused(refused[0].code, refused[0].sentence)


async def acting_for_read(
    session: AsyncSession, run: Run, tool: BrokerTool, *, recipe: bool = False, granted: bool = False
) -> tuple[Acting | None, TaskRun | None, str]:
    """`(who the read is, the task run, the need)` of a run's read. Under a delegation the read is judged and
    made as the person; `DelegationRefused` says which rule refused it. Not a task: `(None, None, "")`, unless
    the caller knows the run a recipe's (`recipe`, its job step): a recipe whose task cannot be found has
    nobody behind it, and reads nothing rather than as the connector. `granted`: the caller checked an
    administrator's grant of this operation to the recipe's owner (ADR 0334 §10): the call is made in the
    connector's own identity, whoever started the run."""
    # A person's own app (ADR 0401): its connectors are read as its person or not at all.
    project = await session.get(Project, run.project_id)
    if project is not None and project.app_person_id is not None:
        acting = await personal.acting_for_run(
            session,
            project,
            run.work_item_id,
            tool.connector,
            tool.operation.name,
            write=tool.is_write,
        )
        if acting is not None:
            return acting, None, tool.connector.name
    found = await task_run_of(session, run)
    if granted and found is not None:
        return None, found, tool.connector.name
    if found is None:
        if recipe:
            raise NobodyBehind(
                f"`{tool.name}` is called as the person who runs the recipe, and this run's task is not "
                "found: it was not called under the connector's own account either"
            )
        return None, None, ""
    await _refuse_off_schedule(session, found, tool)
    binding = await _binding(session, found.installation.id, tool.connector.id)
    need = binding.need if binding is not None else tool.connector.name
    # A run nobody started by hand (`subscriber:`: ADR 0334 §3 for a recipe, ADR 0137 point 5 for any other
    # task, #3404) has no person behind it: it reads a person's mode only under a valid delegation, never as
    # the owner by default. A recipe is judged at each call, delegated or not; a task whose delegation is
    # valid is judged by `guard_read` below.
    recipe = recipe or is_recipe(found)
    unattended = not await started_by_hand(session, found, run)
    if found.delegation is None:  # on demand: the session's identity (ADR 0137 point 2)
        if not recipe:
            acting = await _the_person(session, found, binding)
            if unattended:
                await _refuse_unattended(session, found, tool, acting, delegated=False)
            return acting, found, need
        acting = await _recipe_person(session, found, binding, tool)
        if unattended:
            # An automation's scheduled run reads a person's mode under the delegation of its revision
            # (S102-12, ADR 0338 §2), judged at each call; without one, refused as before.
            from .automation_delegations import read_under

            under = await read_under(session, found, tool, acting)
            if under is not None:
                return under[0], replace(found, delegation=under[1]), need
            await _refuse_unattended(session, found, tool, acting, delegated=False)
        return acting, found, need
    if binding is None:
        raise DelegationRefused(
            "outside_agreement", f"`{tool.connector.name}` is not a need of the agreement"
        )
    acting = await assistant_delegations.guard_read(
        session,
        found.delegation,
        found.installation,
        need=need,
        access=tool.access,
        binding=binding,
        operation=tool.operation.name,
    )
    if member_secrets.identifies_the_person(tool.connector) and (
        acting is None or acting.mode not in (USER_EXCHANGE, USER_CONSENT)
    ):
        # ADR 0334 §10: the member's own token is the person's identity; under a valid delegation the
        # delegator's own token goes with the call, never nobody's.
        acting = Acting(
            SERVICE,
            org_id=found.installation.org_id,
            actor=acting.actor if acting is not None else None,
            person=found.delegation.user_id,
        )
    if unattended and recipe:
        await _refuse_unattended(session, found, tool, acting, delegated=True)
    return acting, found, need


async def refuse_write(session: AsyncSession, run: Run) -> None:
    """A write of a run started under a delegation is refused, whatever the tool."""
    found = await task_run_of(session, run)
    if found is not None and found.delegation is not None:
        raise DelegationRefused(
            "write_under_delegation",
            "a delegation is read-only and a task has no conversation to confirm a write in: "
            "the write is not made",
        )


async def journal_run_read(
    session: AsyncSession, found: TaskRun, need: str, tool: BrokerTool, result: dict[str, Any]
) -> None:
    """One line of the reads journal: the work item's key, the delegation, the subject the result carries."""
    subjects = subjects_in(result.get("structuredContent"))
    user_id = found.delegation.user_id if found.delegation is not None else None
    if user_id is None:
        project = await session.get(Project, found.item.project_id)
        user_id = project.owner_user_id if project is not None else None
    if user_id is None:
        return
    session.add(
        AssistantRead(
            org_id=found.installation.org_id,
            installation_id=found.installation.id,
            user_id=user_id,
            work_item_key=found.item.tracker_key,
            task=str(((found.item.documents or {}).get("task") or {}).get("task") or "") or None,
            need=need,
            operation=tool.operation.name,
            subject_type=subjects[0]["type"] if subjects else None,
            subject_key=subjects[0]["key"] if subjects else None,
            delegation_id=found.delegation.id if found.delegation is not None else None,
            at=utcnow(),
        )
    )
