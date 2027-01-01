# SPDX-License-Identifier: Apache-2.0
"""Governed actions (ADR 0035): propose them, decide them, never execute them here.

An approved action leaves for Temporal (`ActionWorkflow`, `action-<id>`): the HTTP response leaves
the API before the slightest effect. The decision is guarded four ways:
- a recent HUMAN SESSION (`step_up_required` beyond the freshness asked for): an API token or an
  MCP client never decides (ADR 0030);
- the RANK: at least that of a requested approver;
- the SEPARATION OF DUTIES: whoever proposes does not decide, neither the human who proposed it nor
  the owner of the agent that proposed it, nor, outside a personal space, the owner of the personal
  runner that executed the proposing run (ADR 0248 §9);
- CONCURRENCY: the row is re-read locked, and the move to `approved` is a compare-and-set; of two
  simultaneous approvals, only one starts the action.

A personal installation's one person (ADR 0242 §3, `personal_installation.decides_alone`) meets alone what
the rule asks of other people: the separation of duties, the rule's group, an exclusion (ADR 0196 §2) and a
count above one; never the rank. Every decision and settlement that person takes needs a fresh
authentication (`require_fresh_alone`), whether or not the rule asked anything of another person, and the
decision entry and its audit row carry `sole_member: true` and what the rule asked when it did.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import not_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import RESPONSIBLE_TEMPLATE, ActionOrigin, ActionStatus, EventType, Role
from tranibor_core import utcnow
from tranibor_core.placement import outpost_of
from tranibor_core.temporal_connection import organisation_scope

from ..audit import record
from ..db.models import Action, ActionEffect, Agent, Outpost, Project, Run, User, WorkItem
from ..decision_session import holds_a_person_session, refusal
from ..errors import ApiError, conflict, forbidden, unprocessable
from ..freshness import authentication_age, require_fresh_authentication
from ..personal_installation import decided_alone, decides_alone, require_fresh_alone, the_sole_member
from ..rbac import Principal, rank_of
from ..schemas.actions import ActionCreate, ActionDto, ActionEffectDto, ActionSettlementBody, ApprovalSpec
from . import decision_permits
from .action_files import refuse_in_text, refuse_unsendable, versions_read
from .action_gate import target, why_open
from .action_identity import called_as_the_approver, refuse_without_an_account
from .action_outputs import outputs_for, resolve_files, versions_attached
from .action_schedule import date_of, refuse_the_date, scheduled
from .action_sends import cites_a_result
from .approver_facts import ApproverFacts, SoleMember, agent_slug, names_the_responsible
from .catalogue_rights import INSTANCE_KEY, connector_named, instance_meant
from .ended_actions import ended_reason
from .events import persist_event
from .human_groups import groups_for_org
from .offered_by_default import ONLY_BY_DEFAULT
from .spaces import UNDECIDABLE_IN_SPACE, capabilities
from .step_settings import settings_for_steps


def _rank_asked(rule: dict[str, Any]) -> int:
    """The rank an approval rule asks for. A rule may name a role under its former spelling
    (`developer`, ADR 0181 C1), which ranks as its successor; an unknown one asks for a project owner."""
    asked = rank_of(str(rule.get("role") or Role.PROJECT_OWNER))
    return asked if asked >= 0 else rank_of(Role.PROJECT_OWNER)


def rank(principal: Any, org: str, project: str) -> int:
    """The decider's rank on the project: an approver must have at least the rank asked for. In their own
    space a person decides as its owner, a project's owner's rank, whatever their organisation role (ADR 0348
    §4); nobody else holds a rank there."""
    role = principal.role_for(org, project)
    if role is Role.SPACE_OWNER:
        return rank_of(Role.PROJECT_OWNER)
    if role is None:
        return -1
    org_role = principal.org_roles.get(org)
    if f"{org}/{project}" in principal.confidential and org_role is not Role.ORG_ADMIN:
        org_role = None  # a confidential project: the project's role alone (ADR 0372 §2)
    return max(rank_of(role), rank_of(org_role))


#: What the justification of an action that would have left after a person's decision starts with, when none
#: released it (ADR 0391 point 7).
NO_DECISION_BEFORE = "No person decided right before this step"

#: The most an approval may exclude (`ApprovalSpec.excluded`, the schema's `maxItems`).
MAX_EXCLUDED = 10

#: The namespace of transition action ids: a work item, a transition and an attempt always give the
#: same one, so a replayed activity finds the action instead of creating another.
_TRANSITION_NAMESPACE = uuid.UUID("6f1c9a52-3b0e-4d7a-9e21-5c8b0d4f7a13")


def _on_whose_account(
    call: tuple[str, str] | None,
    policy: str,
    why: dict[str, str] | None,
    *,
    carries_a_file: bool,
    as_a_person: set[str],
    pressed: frozenset[tuple[str, str]],
    held: frozenset[tuple[str, str]],
) -> tuple[str, dict[str, str] | None, str]:
    """What the account a call `(connector id, operation)` is made with changes of its policy: the policy,
    the condition that says why, and what is added to the call's name."""
    if call is None or policy == "forbidden":
        return policy, why, ""
    if call in held:
        return "approval", why, ", which no press of the app released"
    if call in pressed and why is None and not carries_a_file:
        # The press of the person the call is made as, on what they were shown (ADR 0401).
        return "after_person", None, ""
    if policy in ("allowed", "after_person") and call[0] in as_a_person:
        # Its server answers a person only: the approver is who the call is made as (ADR 0385).
        return "approval", None, ", called as the person who approves"
    return policy, why, ""


async def action_policy(
    session: AsyncSession,
    project: Project,
    effects: list[dict[str, Any]],
    params: dict[str, Any],
    *,
    by_transition: bool = False,
    pressed: frozenset[tuple[str, str]] = frozenset(),
    held: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[str, list[str]]:
    """The strictest of the policies that its effects, and their compensations, demand for THIS
    project (ADR 0034), and what imposes it. `forbidden` refuses the action; `approval` asks for a
    person; `allowed`: the organisation's policy is enough. `after_person` is answered for a transition's
    action alone (`by_transition`, which `propose_for_transition` says and nothing else): elsewhere it is
    `approval`. `pressed`: the writes `(connector id, operation)` that the press of a personal app releases
    (ADR 0401): `after_person` unless forbidden or a level's condition matched. `held`: the writes of a
    personal app that no press releases: they wait for an approval, whatever the policy allows."""
    from ..effects import FILES, EffectRefused, effect_policy, is_as_written, render, sent_with
    from .connectors import RANK, outside_a_transition, policy_for_call, why_forbidden

    worst, reasons = "allowed", []
    refused: list[str] = []
    as_a_person = set(await called_as_the_approver(session, project, effects, params))  # by id
    compensations = [(dict(e["compensate"]), False) for e in effects if e.get("compensate")]
    for spec, written in [*((e, is_as_written(e)) for e in effects), *compensations]:
        name = str(spec.get("effect"))
        why: dict[str, str] | None = None
        cause: str | None = None
        chosen = str(spec[INSTANCE_KEY]) if spec.get(INSTANCE_KEY) else None
        if name == "connector.call":
            declared = dict(spec.get("with") or {})
            named = target(declared, params, written=written)
            if named is None:
                # Nobody could read which call they approve, and the call would be refused when it leaves.
                asked = f"{declared.get('connector')}/{declared.get('operation')}"
                refused.append(f"{asked}: forbidden ({why_open(declared)})")
                worst = "forbidden"
                continue
            connector, operation = named
            try:
                context = {"params": params, "effects": []}
                # A resolved file is data: rendered around it, as when the effect is played.
                call = (
                    declared if written else sent_with(spec, context) if spec.get(FILES)
                    else render(declared, context)
                )  # fmt: skip
            except EffectRefused:
                call = None
            if call is None or (not written and cites_a_result(declared.get("arguments"))):
                # An argument waits for what an earlier effect returns: a person decides, unless the project
                # forbids the operation whatever its arguments.
                policy, _none = await policy_for_call(
                    session, project, connector, operation, None, chosen=chosen
                )
                if policy == "forbidden":
                    cause = await why_forbidden(session, project, connector, operation, chosen=chosen)
                else:
                    policy = "approval"
            else:
                # The rendered arguments decide too (ADR 0250 §4): a transition that pays 5,000 waits for a
                # person as an agent's call would.
                arguments = call.get("arguments")
                policy, why = await policy_for_call(
                    session,
                    project,
                    connector,
                    operation,
                    arguments if isinstance(arguments, dict) else {},
                    chosen=chosen,
                    by_transition=by_transition,
                )
                if policy == "forbidden":
                    cause = await why_forbidden(session, project, connector, operation, chosen=chosen)
            subject = f"{connector}/{operation}"
            if spec.get(FILES) and policy == "allowed":
                # A file leaves the platform only when a person has read its name and its digest.
                policy, why = "approval", None
                subject += ", which carries a file"
            account = (
                await instance_meant(session, project, connector, chosen)
                if as_a_person or pressed or held
                else None
            )
            policy, why, said = _on_whose_account(
                (account.id, operation) if account is not None else None,
                policy,
                why,
                carries_a_file=bool(spec.get(FILES)),
                as_a_person=as_a_person,
                pressed=pressed,
                held=held,
            )
            subject += said
        else:
            policy, subject = effect_policy(name), name
            if not by_transition:
                policy = outside_a_transition(policy)
            if project.app_person_id is not None:
                # A person's own app plays `connector.call` and nothing else (ADR 0401).
                policy, cause = "forbidden", "a person's own app plays `connector.call` only"
        if policy != "allowed":
            said = f" ({why['level']}'s approval condition matched at {why['path']})" if why else ""
            reasons.append(f"{subject}: {policy}{said}" + (f" ({cause})" if cause else ""))
            if policy == "forbidden":
                refused.append(reasons[-1])
        if RANK[policy] > RANK[worst]:
            worst = policy
    # A refusal is told by what forbids it alone: the operations a person would only approve are not why.
    return worst, refused if worst == "forbidden" else reasons


#: Who decides a proposed action (`propose`): the rule's approvers, the policy when it allows every operation
#: the action calls, or its caller at once.
Decider = Literal["approvers", "policy", "caller"]


async def refuse_what_nobody_could_decide(
    session: AsyncSession, project: Project, approval: dict[str, Any], proposed_by: dict[str, Any]
) -> None:
    """A space's governed action is decided by its owner alone (ADR 0348 §4): nobody else reads it, the
    organisation's administrator included. What its rule asks that the owner can never meet would leave it
    waiting for good, so it is refused when it is proposed, saying what: a rank above a project owner's, more
    than one approver, its owner among those who may not decide it (excluded, or its proposer or the owner of
    the agent that proposed it, under the separation of duties). The installation's sole member meets alone
    what a rule asks of other people (ADR 0242 §3), never the rank. A team's project: nothing to refuse.

    An approver group is not judged here: the owner's groups are those of their last sign-in, read when
    they decide."""
    if capabilities(project).others_decide or project.owner_user_id is None:
        return
    owner = await session.get(User, project.owner_user_id)
    if owner is None:
        return
    approvers = approval.get("approvers") or [{"role": Role.PROJECT_OWNER.value, "min": 1}]
    asked: list[str] = []
    reachable = [a for a in approvers if _rank_asked(a) <= rank_of(Role.PROJECT_OWNER)]
    if not reachable:
        roles = sorted({str(a.get("role")) for a in approvers})
        asked.append(f"the rank of {' or '.join(roles)}")
    if await the_sole_member(session, project.org_id) != owner.id:
        me = owner.email.lower()
        minimum = max(int(a.get("min", 1)) for a in approvers)
        if minimum > 1:
            asked.append(f"{minimum} approvers")
        if me in {str(e).strip().lower() for e in approval.get("excluded") or []}:
            asked.append("someone other than the space's owner, whom it excludes")
        elif approval.get("separation_of_duties", True) and (
            (proposed_by.get("kind") == "user" and str(proposed_by.get("id", "")).lower() == me)
            or await _agent_owner(session, proposed_by, project.org_id) == me
        ):
            asked.append("someone other than the space's owner, who proposes it (separation of duties)")
    if asked:
        raise unprocessable(
            f"this action needs {'; '.join(asked)}, and in a member's space only its owner decides: "
            "run it from a team's project",
            extra={"code": UNDECIDABLE_IN_SPACE, "asked": asked},
        )


async def _naming_the_instance(
    session: AsyncSession,
    project: Project,
    effects: list[dict[str, Any]],
    params: dict[str, Any],
    instance: str | None,
) -> list[dict[str, Any]]:
    """The effects as they are stored: the key that names an instance is refused where anybody wrote it (422),
    and set by the platform on every `connector.call` and on the one that undoes it: the instance of a tool's
    action, else what the project calls by the written name now. What is approved is then one account."""
    from ..effects import FILES, is_as_written

    named: list[dict[str, Any]] = []
    for written in effects:
        spec, undo = dict(written), written.get("compensate")
        if INSTANCE_KEY in spec or (undo and INSTANCE_KEY in undo):
            raise unprocessable(f"`{INSTANCE_KEY}` is the platform's: an effect names its connector")
        if FILES in spec or (undo and FILES in undo):
            raise unprocessable(f"`{FILES}` is the platform's: an argument names its file, `{{ artifact }}`")
        if undo:
            spec["compensate"] = dict(undo)
        for call, as_data in ((spec, is_as_written(spec)), (spec.get("compensate"), False)):
            if call is None or call.get("effect") != "connector.call":
                continue
            meant = instance or await _meant_now(session, project, call, params, written=as_data)
            if meant is not None:
                call[INSTANCE_KEY] = meant
        named.append(spec)
    return named


async def _meant_now(
    session: AsyncSession, project: Project, call: dict[str, Any], params: dict[str, Any], *, written: bool
) -> str | None:
    """The id of what the project calls by the name this call writes. None when nothing answers to it, or
    when nobody can tell the name yet: `action_policy` refuses both."""
    named = target(dict(call.get("with") or {}), params, written=written)
    found = await connector_named(session, project, named[0]) if named is not None else None
    return found.id if found is not None else None


async def propose(  # noqa: PLR0913 - a proposal is these facts, keyword-only past the body
    session: AsyncSession,
    project: Project,
    body: ActionCreate,
    *,
    origin: str,
    proposed_by: dict[str, Any],
    principal: Any,
    run_id: str | None = None,
    action_id: str | None = None,
    decided_by: Decider = "approvers",
    instance: str | None = None,
    as_written: bool = False,
) -> Action:
    """Record an action awaiting a decision; its effects must be declared, and none may call what
    this project forbids itself: a doomed action is not presented. Nor is one a person must decide in a
    space whose rule its owner can never meet (`undecidable_in_space`). `decided_by` says who decides it: the
    rule's approvers; the policy when every operation it calls is allowed, else the approvers; or the caller,
    who approves it at once (a batch its owner confirmed). `instance`: the connector instance the effects'
    tool was chosen from. Every `connector.call` is stored naming its instance by id (ADR 0393).
    `as_written`: the effects are data, the call an agent wrote, and leave as they are judged here
    (`broker.tool_action` alone says so)."""
    from ..effects import AS_WRITTEN, EffectRefused, declared_effects
    from ..planned_effects import expand, is_planned, justified

    known = declared_effects()
    named = {e.effect for e in body.effects} | {
        str(e.compensate.get("effect")) for e in body.effects if e.compensate is not None
    }
    unknown = sorted(named - known)
    if unknown:
        raise unprocessable(f"unknown effects: {', '.join(unknown)} (known: {', '.join(sorted(known))})")
    effects = [e.model_dump(by_alias=True, exclude_none=True) for e in body.effects]
    if as_written:
        effects = [{**e, AS_WRITTEN: True} for e in effects]
    justification = body.justification
    if any(is_planned(name) for name in named):
        # What a planned effect comes down to is read now, so the person approves what will run (ADR 0302).
        # The action is only what the plan is made FOR (its work item, its parameters): it is not stored.
        planned_for = Action(
            id=action_id or str(uuid.uuid4()),
            org_id=project.org_id,
            project_id=project.id,
            work_item_id=body.work_item_id,
            run_id=run_id,
            origin=origin,
            kind=body.kind,
            title=body.title,
            params=body.params,
            effects=effects,
            proposed_by=proposed_by,
            decisions=[],
        )
        try:
            effects, plan = await expand(session, project, planned_for, effects)
        except EffectRefused as refused:
            raise unprocessable(str(refused)) from refused
        justification = justified(justification, plan)
    effects = await _naming_the_instance(session, project, effects, body.params, instance)
    try:
        proposed = Action(
            project_id=project.id,
            work_item_id=body.work_item_id,
            params=body.params,
        )
        effects = await resolve_files(session, proposed, effects)
    except EffectRefused as refused:
        raise unprocessable(str(refused)) from refused
    worst, reasons = await action_policy(session, project, effects, body.params)
    if worst == "forbidden":
        raise unprocessable(f"action forbidden in this project: {'; '.join(reasons)}")
    if decided_by == "approvers" or (decided_by == "policy" and worst != "allowed"):
        await refuse_what_nobody_could_decide(
            session, project, body.approval.model_dump(mode="json"), proposed_by
        )
    action = Action(
        **({"id": action_id} if action_id else {}),
        org_id=project.org_id,
        project_id=project.id,
        work_item_id=body.work_item_id,
        run_id=run_id,
        origin=origin,
        kind=body.kind,
        title=body.title,
        justification=justification,
        params=body.params,
        effects=effects,
        proposed_by=proposed_by,
        approval=body.approval.model_dump(mode="json"),
        decisions=[],
        status=ActionStatus.PENDING_APPROVAL.value,
    )
    session.add(action)
    await session.flush()
    await record(
        session,
        principal,
        "action.propose",
        org_id=project.org_id,
        target_type="action",
        target_id=action.id,
        kind=body.kind,
        origin=origin,
    )
    await persist_event(
        session,
        EventType.ACTION_PROPOSED,
        project_id=project.id,
        work_item_id=body.work_item_id,
        project_slug=project.slug,
        subject=action.id,
        kind=body.kind,
        title=body.title,
        proposed_by=proposed_by,
    )
    return action


async def propose_for_transition(
    session: AsyncSession,
    project: Project,
    item: WorkItem,
    spec: dict[str, Any],
    *,
    transition: str,
    attempt: int,
    workflow_id: str,
    decided_by_request: str | None = None,
) -> Action:
    """The action a SYSTEM transition proposes (S20-05), once per attempt.

    Its title, justification and parameters are rendered with the work item's fields and outputs. When each of
    the operations it calls is allowed to this project and the workflow demands no validation, the
    policy decides: it is born approved. Otherwise it waits for a person, like any other: the
    workflow can add a validation, never remove one.
    When the strictest of them is `after_person` (ADR 0391 point 7) and the transition asks no validation
    of its own, the person's decision that led to this step releases it, once (`decision_permits.take`);
    `decided_by_request` is the request of that decision, as the interpreter saw it. Without one, it waits.
    The title, the justification and the parameters may read what the steps wrote, `outputs.<name>` (ADR
    0380). A missing variable, an unknown effect, a forbidden operation: `EffectRefused` or 422.
    """
    from tranibor_contracts import TransitionAction

    from ..effects import render
    from ..rbac import SYSTEM
    from .apps import personal  # here: it refuses as a delegation does, whose module imports this one

    # A work item that came back (ADR 0125) counts this transition's attempts from one again: without its pass
    # in the key it was handed the action of the pass before, already played, and did nothing.
    key = f"{item.id}:{transition}:{attempt}" + (f":{item.recurrence}" if item.recurrence else "")
    identifier = str(uuid.uuid5(_TRANSITION_NAMESPACE, key))
    existing = await session.get(Action, identifier)
    if existing is not None:
        return existing
    action = TransitionAction.model_validate(spec)
    context = {
        "fields": dict(item.fields or {}),
        "work_item": {"id": item.id, "key": item.tracker_key, "title": item.title},
    }
    # What the steps wrote, for the title, the justification and the parameters alone (ADR 0380): who approves
    # comes from the fields, and the connector called from the workflow's text or the parameters.
    # What is set for the project (S112-75), for the same three alone, as data.
    written = {
        **context,
        "outputs": await outputs_for(session, item, action),
        "settings": await settings_for_steps(session, project),
    }
    body = ActionCreate(
        kind=action.kind,
        title=str(render(action.title, written))[:300],
        justification=str(render(action.justification, written)) if action.justification else None,
        params=dict(render(action.params, written)),
        effects=[e.model_dump(by_alias=True, exclude_none=True) for e in action.effects],
        approval=ApprovalSpec.model_validate(
            rendered_approval(
                action.approval.model_dump(),
                context,
                responsible=await responsible_email(session, item.id),
            )
        )
        if action.approval
        else ApprovalSpec(),
        work_item_id=item.id,
    )
    refuse_in_text(body.title, body.justification)
    await refuse_unsendable(
        session,
        project,
        item.id,
        [e.model_dump(by_alias=True, exclude_none=True) for e in body.effects],
        body.params,
    )
    proposed = await propose(
        session,
        project,
        body,
        origin=ActionOrigin.TRANSITION.value,
        proposed_by={
            "kind": "system",
            "id": "system",
            "via": "transition",
            "transition": transition,
            "workflow_id": workflow_id,
        },
        principal=SYSTEM,
        action_id=identifier,
        decided_by="policy" if action.approval is None else "approvers",
    )
    pressed: frozenset[tuple[str, str]] = frozenset()
    held: frozenset[tuple[str, str]] = frozenset()
    not_pressed: str | None = None
    if action.approval is None:
        pressed, held, not_pressed = await personal.released_calls(
            session, project, item, spec, decided_by_request
        )
    worst, _reasons = await action_policy(
        session,
        project,
        proposed.effects,
        proposed.params or {},
        by_transition=True,
        pressed=pressed,
        held=held,
    )
    if not_pressed and worst == "approval":
        said = proposed.justification
        proposed.justification = f"{not_pressed}. {said}" if said else not_pressed
    if action.approval is None and worst == "allowed":
        # Started by the activity that proposed it, once the row is written (orchestrator).
        await approved_by_policy(session, project, proposed)
    elif action.approval is None and worst == "after_person":
        permit = None
        files = {**versions_read([proposed.params, proposed.effects]), **versions_attached(proposed.effects)}
        if decided_by_request:
            permit = await decision_permits.take(
                session, item, decided_by_request, transition, proposed.id, files=files
            )
        if permit is not None:
            await _released_by_decision(session, project, proposed, permit, personal_app=bool(pressed))
        else:
            why = (
                f"{NO_DECISION_BEFORE}, on this version of the file it carries"
                if files
                else NO_DECISION_BEFORE
            )
            said = proposed.justification
            proposed.justification = f"{why}. {said}" if said else why
    return proposed


async def _released_by_decision(
    session: AsyncSession,
    project: Project,
    action: Action,
    permit: decision_permits.Permit,
    *,
    personal_app: bool = False,
) -> None:
    """The person's decision on the step before releases the action: it is born approved in their name, with
    the event and the audit line of a person's approval. `permit` on the decision is what the call is judged
    by as it leaves (`action_gate`): they decided on the step, they did not read the action."""
    from ..temporal import action_id as temporal_workflow_id

    action.status = ActionStatus.APPROVED.value
    action.temporal_wf_id = temporal_workflow_id(action.id)
    action.decisions = [
        {
            "by": permit.email,
            "decision": "approve",
            "reason": f"their decision on the step `{permit.step}`, right before this one",
            "at": permit.decided_at.isoformat(),
            "auth_age_seconds": None,
            "permit": {
                "request_id": permit.request_id,
                "step": permit.step,
                **({"personal": True} if personal_app else {}),
            },
        }
    ]
    await record(
        session,
        Principal(user_id=permit.user_id, email=permit.email),
        "action.decide",
        org_id=project.org_id,
        target_type="action",
        target_id=action.id,
        decision="approve",
        status=action.status,
        auth_age_seconds=None,
        request_id=permit.request_id,
        step=permit.step,
    )
    await persist_event(
        session,
        EventType.ACTION_DECIDED,
        project_id=project.id,
        work_item_id=action.work_item_id,
        project_slug=project.slug,
        subject=action.id,
        decision="approve",
        by=permit.email,
        status=action.status,
    )


async def responsible_email(
    session: AsyncSession, work_item_id: str | None, *, lock: bool = False
) -> str | None:
    """The address of whoever holds the work item, offered or accepted, lowercase (ADR 0247 §10), or
    `None` when nobody does (or the session does not read them). Someone the project's rule offered it to and
    who has not accepted is not one (ADR 0403): they did nothing on it, and are often its only approver.

    `lock` takes a shared row lock on the work item until the transaction ends: a hand-over writes that
    row, so it waits for a decision that read the holder instead of committing between the read and the
    decision's write (PostgreSQL; SQLite has a single writer)."""
    if not work_item_id:
        return None
    query = (
        select(User.email)
        .join(WorkItem, WorkItem.responsible_user_id == User.id)
        .where(WorkItem.id == work_item_id, not_(ONLY_BY_DEFAULT))
    )
    if lock:
        query = query.with_for_update(read=True, of=WorkItem)
    email = (await session.execute(query)).scalar_one_or_none()
    return str(email).strip().lower() if email else None


def rendered_approval(
    approval: dict[str, Any], context: dict[str, Any], *, responsible: str | None = None
) -> dict[str, Any]:
    """Who decides a workflow's action, from its work item (ADR 0196): an approver `group` written
    `{{ fields.x }}` names the group that field holds, and each `excluded` entry the person it holds,
    rendered with the context of the title and the params. A group that renders empty refuses the
    proposal — a rule nobody can satisfy, or one anybody could, is not presented; an exclusion that
    renders empty excludes nobody. A missing field is the render's own refusal.

    An exclusion that is exactly `{{ work_item.responsible }}` (ADR 0247 §10) keeps the template, and gains
    the address of the person holding the work item NOW (`responsible`, none when nobody does): the decision
    reads the template again, so both holders, at the proposal and at the decision, are excluded."""
    from ..effects import EffectRefused, render

    approvers = []
    for rule in approval.get("approvers") or []:
        group = rule.get("group")
        if isinstance(group, str) and "{{" in group:
            # The field itself must hold a group: `owners-` alone is not one.
            held = [
                str(render(expression, context)).strip() for expression in re.findall(r"\{\{.*?\}\}", group)
            ]
            value = str(render(group, context)).strip()
            if not all(held) or "{{" in value or "{%" in value:
                raise EffectRefused(f"the approver group `{group}` names no group here: nobody could approve")
            approvers.append({**rule, "group": value[:200]})
            continue
        approvers.append(rule)
    excluded: list[str] = []
    for entry in approval.get("excluded") or []:
        if entry.strip() == RESPONSIBLE_TEMPLATE:
            excluded.extend([responsible, RESPONSIBLE_TEMPLATE] if responsible else [RESPONSIBLE_TEMPLATE])
        else:
            excluded.append(str(render(entry, context)).strip()[:300])
    excluded = [entry for entry in excluded if entry]
    if len(excluded) > MAX_EXCLUDED:
        raise EffectRefused(
            f"the exclusion names more than {MAX_EXCLUDED} people once the responsible person is added"
        )
    return {**approval, "approvers": approvers, "excluded": excluded}


def start_once_committed(session: AsyncSession, action: Action, *, again: bool = False) -> None:
    """The approved action leaves for Temporal once its approval is COMMITTED, not before (ADR 0085).

    Started inside the transaction, a workflow outlived a commit that failed: it ran the effects of
    an approval nobody kept. The `approved` row is the outbox: if the start after the commit is lost
    (Temporal down, the process killed), `action_relay` finds the row and starts it again — under
    the same id, `action-<id>`, so never twice."""
    from ..db.session import after_commit
    from ..temporal import action_id as workflow_id_of
    from ..temporal import get_temporal

    action_id, org_id = action.id, action.org_id
    action.temporal_wf_id = workflow_id_of(action_id)

    async def start() -> None:
        gateway = get_temporal()
        # A settled action's first run completed (S65-26): only a restart reuses its id.
        begin = gateway.restart_action if again else gateway.start_action
        with organisation_scope(org_id):
            await begin(workflow_id_of(action_id), {"action_id": action_id})

    after_commit(session, start)


async def approved_by_policy(session: AsyncSession, project: Project, action: Action) -> None:
    """Each operation it calls is allowed to this project: the policy decides, the action is born
    approved, journalled, compensable, played by the `ActionWorkflow` like any other. Whoever starts
    it (a transition's activity, the broker) does so once the row is VISIBLE."""
    from ..temporal import action_id as temporal_workflow_id

    action.status = ActionStatus.APPROVED.value
    action.temporal_wf_id = temporal_workflow_id(action.id)
    action.decisions = [
        {
            "by": "policy",
            "decision": "approve",
            "reason": "every operation it calls is allowed for this project",
            "at": utcnow().isoformat(),
            "auth_age_seconds": None,
        }
    ]
    await persist_event(
        session,
        EventType.ACTION_DECIDED,
        project_id=project.id,
        work_item_id=action.work_item_id,
        project_slug=project.slug,
        subject=action.id,
        decision="approve",
        by="policy",
        status=action.status,
    )


async def _notify_work_item(session: AsyncSession, project: Project, action: Action) -> None:
    """A transition action settled outside its workflow (rejected here) wakes the work item that
    waits for it (`action_settled`); one that succeeds or fails does so from the `ActionWorkflow`. So does
    a tool's action that its run ended waiting for (ADR 0251 §3)."""
    from ..temporal import get_temporal, interpreter_of
    from .proposed_actions import awaited_by_its_run

    if action.work_item_id is None or (
        action.origin != ActionOrigin.TRANSITION.value and not await awaited_by_its_run(session, action)
    ):
        return

    target = (action.proposed_by or {}).get("workflow_id")
    if not target:
        item = await session.get(WorkItem, action.work_item_id)
        if item is None:
            return
        target = await interpreter_of(item, project)
    await get_temporal().signal(
        str(target), "action_settled", {"action_id": action.id, "status": action.status}
    )


async def signal_evidence(
    action_id: str, position: int, ok: bool, detail: str, *, doubt: bool = False
) -> None:
    """The seam of an EVIDENCE (S20-08): an effect asked to wait for it; what
    establishes it, a collector report or an outside event, hands it to the action.
    Favourable, the action resumes; unfavourable, it fails and what it had done is compensated;
    `doubt` (with `ok` false), nobody knows: it ends `in_doubt` and nothing is compensated."""
    from ..temporal import action_id as workflow_id_of
    from ..temporal import get_temporal

    await get_temporal().signal(
        # `evidence`: the English name of the signal (S34-02); the workflow still accepts `preuve`.
        workflow_id_of(action_id),
        "evidence",
        {"position": position, "ok": ok, "detail": detail, **({"doubt": True} if doubt else {})},
    )


async def _agent_owner(
    session: AsyncSession, proposed_by: dict[str, Any], org_id: str, facts: ApproverFacts | None = None
) -> str | None:
    slug = agent_slug(proposed_by)
    if slug is None:
        return None
    if facts is not None:
        return facts.agent_owners.get((org_id, slug))
    agent = (
        await session.execute(select(Agent).where(Agent.org_id == org_id, Agent.slug == slug))
    ).scalar_one_or_none()
    if agent is None or agent.owner_id is None:
        return None
    owner = await session.get(User, agent.owner_id)
    return owner.email.lower() if owner is not None else None


async def _excluded_now(
    session: AsyncSession, action: Action, approval: dict[str, Any], facts: ApproverFacts | None = None
) -> set[str]:
    """The addresses the action's `excluded` names, the responsible person's read again now (ADR 0247 §10):
    the holder at the proposal is already in the list, a hand-over since adds the holder of this moment."""
    excluded = {str(e).strip().lower() for e in approval.get("excluded") or []}
    if names_the_responsible(approval):
        excluded.discard(RESPONSIBLE_TEMPLATE.lower())
        if facts is None:
            holder = await responsible_email(session, action.work_item_id, lock=True)
        else:
            holder = facts.responsibles.get(action.work_item_id or "")
        if holder:
            excluded.add(holder)
    return excluded


async def _one_of_its_approvers(
    session: AsyncSession,
    project: Project,
    org_slug: str,
    action: Action,
    principal: Any,
    gesture: str,
    verb: str,
    facts: ApproverFacts | None = None,
) -> list[str]:
    """The rank, the groups and the separation of duties of the action's rule: who may approve it, and
    who may settle it once it is in doubt (S65-26). `gesture` and `verb` name the refusal.

    Returns what the rule asked of other people that the installation's sole member met alone (ADR 0242
    §3): `excluded`, `group:<name>`, `separation_of_duties`. Empty for anyone else, and whenever the
    person met the rule as written; when it is not, the caller records it. The fresh authentication is the
    caller's (`_fresh_enough`), asked of the sole member whether or not this list is empty.

    `facts`: what a list read for all its actions at once (`approver_facts`); a decision gives none and
    reads its own action's, the work item's row locked."""
    approval = action.approval or {}
    approvers = approval.get("approvers") or [{"role": "project_owner", "min": 1}]
    met_alone: list[str] = []
    alone = facts.alone if facts is not None else SoleMember(session, principal)

    async def by_themself() -> bool:
        """Read once, and only where the rule would refuse: outside the posture, one row's read."""
        return await alone.decides(project.org_id)

    # Named by the action itself (ADR 0196): the person it concerns, who asked for it. Before the
    # rank, so an organisation administrator is no exception; the sole member is (ADR 0242 §3).
    excluded = await _excluded_now(session, action, approval, facts)
    if principal.email.lower() in excluded:
        if not await by_themself():
            raise forbidden(
                f"{gesture} this action is not yours: it names you among those who may not decide it "
                "(the person it concerns, or who asked for it)"
            )
        met_alone.append("excluded")
    my_rank = rank(principal, org_slug, project.slug)
    high_enough = [a for a in approvers if my_rank >= _rank_asked(a)]
    if not high_enough:
        raise forbidden(f"{gesture} this action needs an approver's rank")
    # A group named by the rule (ADR 0052) is a second condition, not an alternative: a project owner
    # outside `netops-approvers` does not approve a firewall rule. The groups are the identity
    # provider's, as of the decider's last sign-in through it.
    my_groups = groups_for_org(principal.groups, org_slug)
    # A rule written `{project}-maintainers` (a workflow's action, S59-11) names this project's group.
    from tranibor_core.dsl.groups import group_for

    def group_of(rule: dict[str, Any]) -> str:
        return group_for(str(rule["group"]), project.slug)

    if not any(not a.get("group") or group_of(a) in my_groups for a in high_enough):
        groups = sorted({group_of(a) for a in high_enough if a.get("group")})
        if not await by_themself():
            raise forbidden(
                f"{gesture} this action needs membership of the group {' or '.join(groups)} "
                "(identity-provider groups, as of your last sign-in)"
            )
        met_alone.append(f"group:{' or '.join(groups)}")
    if approval.get("separation_of_duties", True):
        proposed_by = action.proposed_by or {}
        me = principal.email.lower()
        if (proposed_by.get("kind") == "user" and str(proposed_by.get("id", "")).lower() == me) or (
            await _agent_owner(session, proposed_by, project.org_id, facts)
        ) == me:
            if not await by_themself():
                raise unprocessable(
                    "separation of duties: whoever proposes (or owns the agent that proposes) "
                    f"does not {verb}"
                )
            met_alone.append("separation_of_duties")
        elif await _runner_of_the_proposal_is(session, project, action, principal, facts):
            # The person whose own machine produced the proposal made its facts (ADR 0248 §9).
            if not await by_themself():
                raise unprocessable(
                    "separation of duties: whoever ran the step on their own runner that proposed this "
                    f"action does not {verb}"
                )
            met_alone.append("separation_of_duties")
    return met_alone


async def _runner_of_the_proposal_is(
    session: AsyncSession,
    project: Project,
    action: Action,
    principal: Any,
    facts: ApproverFacts | None = None,
) -> bool:
    """Whether `principal` owns the personal runner that executed the run which proposed `action` (ADR 0248
    §9). Never in a personal space, whose runs are its owner's own work (ADR 0240 §8) and which nobody else
    reads; a run placed on the platform, or none, names no runner."""
    if action.run_id is None or not capabilities(project).separation_of_duties:
        return False
    if facts is not None:
        return facts.runner_owners.get(action.run_id) == str(principal.user_id)
    executed_at = (
        await session.execute(select(Run.executed_at).where(Run.id == action.run_id))
    ).scalar_one_or_none()
    outpost_id = outpost_of(executed_at)
    if outpost_id is None:
        return False
    owner = (
        await session.execute(select(Outpost.owner_user_id).where(Outpost.id == outpost_id))
    ).scalar_one_or_none()
    return owner is not None and str(owner) == str(principal.user_id)


def _fresh_enough(principal: Any, freshness: Any, *, alone: bool, asked: bool, gesture: str) -> int | None:
    """The age of the decider's authentication, refused (401 `step_up_required`) when it is too old.

    `freshness` is the rule's `step_up_minutes` (`None`: the rule demands no recent authentication, which an
    extension's policy can say); `asked`: whether the rule asks it of this gesture (an approval, a
    settlement). The installation's sole member deciding in their own session (`alone`) is always asked,
    whatever the gesture and whether or not the rule asked anything of another person (ADR 0242 §3): the
    rule's minutes, or 10 when it names none. Freshness is what stands in for the second person."""
    if alone:
        return require_fresh_alone(principal, None if freshness is None else int(freshness), gesture=gesture)
    if asked and freshness is not None:
        return require_fresh_authentication(principal, int(freshness))
    return authentication_age(principal)


def _refuse_the_gesture(
    principal: Any, decision: str, reason: str | None, arguments: dict[str, Any] | None
) -> None:
    """What no action needs to be read for: who decides, and what goes with an approval or a rejection."""
    if not holds_a_person_session(principal) or principal.authenticated_at is None:
        # An API token, an MCP client: they propose, they do not decide (ADR 0030, ADR 0154 §7).
        raise refusal("deciding a governed action")
    if decision == "reject" and not (reason or "").strip():
        raise unprocessable("a rejection must say why")
    if arguments is not None and decision != "approve":
        raise unprocessable("only an approval changes the arguments; a rejection says why")


async def decide(  # noqa: PLR0913 - a decision is these facts
    session: AsyncSession,
    project: Project,
    org_slug: str,
    action_id: str,
    decision: str,
    reason: str | None,
    principal: Any,
    arguments: dict[str, Any] | None = None,
    send_at: datetime | None = None,
) -> Action:
    """A person's decision on a pending action, or their rejection of one approved for a later date (ADR 0398:
    `send_at` on an approval) that has not left yet. `arguments`: an approval with the call changed (ADR 0251
    §5): the changer's approval counts as one, and only approvals given since the last change count."""
    from .changed_arguments import changed_call, since_the_last_change

    _refuse_the_gesture(principal, decision, reason, arguments)
    action = (
        await session.execute(
            select(Action).where(Action.id == action_id, Action.project_id == project.id).with_for_update()
        )
    ).scalar_one_or_none()
    if action is None:
        raise ApiError(404, "Action not found", action_id)
    was, withdrawn = action.status, decision == "reject" and scheduled(action)
    if was != ActionStatus.PENDING_APPROVAL.value and not withdrawn:
        raise conflict(f"the action is already {action.status}")
    if send_at is not None:
        refuse_the_date(action, decision, send_at, utcnow())
    approval = action.approval or {}
    approvers = approval.get("approvers") or [{"role": "project_owner", "min": 1}]
    met_alone = await _one_of_its_approvers(
        session, project, org_slug, action, principal, "deciding", "decide"
    )
    if decision == "approve" and (over := await ended_reason(session, action)):
        raise conflict(f"this action can no longer be approved: {over}. Nothing was sent; you may reject it")
    standing = since_the_last_change(action.decisions or [])
    if not withdrawn and any(d.get("by", "").lower() == principal.email.lower() for d in standing):
        raise conflict("you have already decided this action")
    # The sole member (ADR 0242 §3): read once, unless a waiver above has already said so.
    alone = bool(met_alone) or await decides_alone(session, project.org_id, principal)
    minimum = max(int(a.get("min", 1)) for a in approvers)
    if decision == "approve" and minimum > 1 and alone:
        # Nobody else will ever approve (ADR 0242 §3): the one person's approval is the count.
        met_alone.append(f"approvers:{minimum}")
        minimum = 1
    changes: dict[str, Any] = {}
    values: dict[str, Any] = {}
    if arguments is not None:
        changes, values["effects"], values["params"] = await changed_call(
            session, project, action, arguments, minimum
        )
    # `step_up_minutes` absent (`None`): the rule demands no recent authentication, which an
    # extension's policy can say; an action proposed by the API always has one. The sole member always
    # needs one, whatever the decision: an approval or a rejection, waived or not.
    age = _fresh_enough(
        principal,
        approval.get("step_up_minutes", 10),
        alone=alone,
        asked=decision == "approve",
        gesture="deciding this action",
    )
    entry = {
        "by": principal.email,
        "decision": decision,
        "reason": reason,
        "at": utcnow().isoformat(),
        "auth_age_seconds": age,
        **({"send_at": send_at.isoformat()} if send_at is not None else {}),
        **decided_alone(met_alone),
        **changes,
    }
    decisions = [*(action.decisions or []), entry]
    approved = {d["by"].lower() for d in since_the_last_change(decisions) if d.get("decision") == "approve"}
    new_status = (
        ActionStatus.REJECTED.value
        if decision == "reject"
        else ActionStatus.APPROVED.value
        if len(approved) >= minimum
        else ActionStatus.PENDING_APPROVAL.value
    )
    if new_status == ActionStatus.APPROVED.value and not action.imported:
        values["send_at"] = date_of(since_the_last_change(decisions))
        # What answers a person only is called as whoever releases the action (ADR 0385): no account there, no
        # decision, rather than an action that fails once approved.
        await refuse_without_an_account(
            session,
            project,
            principal.user_id,
            action,
            values.get("effects", action.effects or []),
            values.get("params", action.params or {}),
            until=values["send_at"],
        )
    # Compare-and-set: the row only moves while it is still pending. On PostgreSQL the read's lock
    # already serialises; elsewhere this is what guards against the second decider, and a rejection against
    # the departure of an action whose date has come.
    done = await session.execute(
        update(Action)
        .where(Action.id == action.id, Action.status == was)
        .values(decisions=decisions, status=new_status, updated_at=utcnow(), **values)
        .execution_options(synchronize_session=False)
    )
    if done.rowcount != 1:  # type: ignore[attr-defined]
        raise conflict("another decision has just been made")
    await session.refresh(action)
    await record(
        session,
        principal,
        "action.decide",
        org_id=project.org_id,
        target_type="action",
        target_id=action.id,
        decision=decision,
        status=new_status,
        auth_age_seconds=age,
        **decided_alone(met_alone),
        **({"changed_arguments": sorted(_changed_keys(changes))} if changes else {}),
        **({"send_at": action.send_at.isoformat()} if action.send_at is not None else {}),
    )
    await persist_event(
        session,
        EventType.ACTION_DECIDED,
        project_id=project.id,
        work_item_id=action.work_item_id,
        project_slug=project.slug,
        subject=action.id,
        decision=decision,
        by=principal.email,
        status=new_status,
    )
    if action.imported:
        # Proposed by a demonstration history import (ADR 0216, point 14): no workflow runs its work item and
        # nothing it would write outside the platform is played. The decision is recorded, audited, and that
        # is all: no `ActionWorkflow`, no signal to an interpreter that does not exist.
        return action
    if new_status == ActionStatus.APPROVED.value:
        if action.send_at is None:
            start_once_committed(session, action)  # one with a date is the relay's, once it has come
    elif new_status == ActionStatus.REJECTED.value:
        await _notify_work_item(session, project, action)
    return action


def _changed_keys(changes: dict[str, Any]) -> set[str]:
    """The top-level arguments a change touched, for the audit line (the values stay on the action)."""
    new, old = changes["arguments"], changes["replaces"]
    return {k for k in {*new, *old} if new.get(k) != old.get(k)}


async def dto(session: AsyncSession, action: Action, *, in_list: bool = False) -> ActionDto:
    """The action as the API answers it; a list leaves out `sends`, the texts of every action at once."""
    from .action_sends import sent_by

    journal = list(
        (
            await session.execute(
                select(ActionEffect)
                .where(ActionEffect.action_id == action.id)
                .order_by(ActionEffect.position)
            )
        ).scalars()
    )
    result = ActionDto.model_validate(action)
    if not in_list:
        result.sends = sent_by(action.effects or [], action.params or {}, journal)
    result.journal = [ActionEffectDto.model_validate(e) for e in journal]
    # The last one: an action can end in doubt again, at a later effect.
    result.settlement = next(
        (e.settlement for e in reversed(result.journal) if e.settlement is not None), None
    )
    project = await session.get(Project, action.project_id)
    result.project_slug = project.slug if project is not None else None
    if action.status == ActionStatus.PENDING_APPROVAL.value and project is not None:
        called = await called_as_the_approver(
            session,
            project,
            action.effects or [],
            action.params or {},
            origin=action.origin,
            proposed_by=action.proposed_by,
        )
        result.called_as_approver = sorted({c.name for c in called.values()})
    return result


#: The 409 codes of a settlement (`settleAction`).
NOT_IN_DOUBT = "action_not_in_doubt"
ALREADY_SETTLED = "action_already_settled"
#: The most a stated result may weigh, as JSON.
SETTLED_RESULT_MAX_BYTES = 16 * 1024


async def settle(
    session: AsyncSession,
    project: Project,
    org_slug: str,
    action_id: str,
    body: ActionSettlementBody,
    principal: Any,
) -> Action:
    """A person records what they found of an action in doubt (S65-26, ADR 0149 §5).

    The write was sent through an outpost and its answer never came: the platform does nothing more
    by itself. Whoever may approve the action may settle it, under the same four guards (a human
    session, an approver's rank and group, a recent authentication, the separation of duties): what
    they record decides whether the rest of an approved action runs, or what it did is undone.

    - `made`: the effect is `done`, with the result they state; the action is `approved` again and
      its `ActionWorkflow` runs once more (`start_once_committed`, a restart of the same id): the
      effects already done are
      answered from the journal, the ones after it are played, and a later failure compensates as
      for any action, the settled effect included.
    - `not_made`: the effect is `not_made`, an effect `execute_effect` never attempts again; the
      action is `approved` again and its workflow meets that refusal at once: what was done before
      it is compensated backwards and the action ends `failed`.

    The doubt's evidence moves with the settlement onto the effect's row. Nothing runs here: the
    workflow leaves after the commit, and the relay starts it if that start is lost."""
    import json

    from tranibor_contracts import SettlementOutcome

    if not holds_a_person_session(principal) or principal.authenticated_at is None:
        raise refusal("settling an action in doubt")
    outcome = SettlementOutcome(body.outcome)
    if outcome is SettlementOutcome.NOT_MADE and body.result is not None:
        raise unprocessable(
            "a write that was not made returned nothing: `result` goes with `made` only",
            errors=[{"loc": ["body", "result"], "msg": "with `made` only", "code": "result_with_not_made"}],
        )
    if body.result is not None and len(json.dumps(body.result, default=str)) > SETTLED_RESULT_MAX_BYTES:
        raise unprocessable(
            f"the stated result weighs more than {SETTLED_RESULT_MAX_BYTES // 1024} KiB as JSON",
            errors=[{"loc": ["body", "result"], "msg": "too large", "code": "result_too_large"}],
        )
    action = (
        await session.execute(
            select(Action).where(Action.id == action_id, Action.project_id == project.id).with_for_update()
        )
    ).scalar_one_or_none()
    if action is None:
        raise ApiError(404, "Action not found", action_id)
    # Guarded before anything is said of the action's state: a second request is guarded as the first.
    met_alone = await _one_of_its_approvers(
        session, project, org_slug, action, principal, "settling", "settle"
    )
    # The sole member settles freshly signed in, whether or not the rule asked anything of another person.
    age = _fresh_enough(
        principal,
        (action.approval or {}).get("step_up_minutes", 10),
        alone=bool(met_alone) or await decides_alone(session, project.org_id, principal),
        asked=True,
        gesture="settling this action",
    )
    effects = list(
        (
            await session.execute(
                select(ActionEffect)
                .where(ActionEffect.action_id == action.id)
                .order_by(ActionEffect.position)
                .with_for_update()
            )
        ).scalars()
    )
    doubted = next((e for e in effects if e.status == ActionStatus.IN_DOUBT.value), None)
    in_doubt = action.status == ActionStatus.IN_DOUBT.value and doubted is not None
    # An action sends more than once: an effect settled before says nothing of the one in doubt now.
    settled = next((e for e in reversed(effects) if e.settlement is not None), None)
    if settled is not None and not in_doubt:
        # Settled already: the same outcome again changes nothing (a second click, a retried request);
        # the other one is a conflict a person resolves, never a second settlement.
        if (settled.settlement or {}).get("outcome") == outcome.value:
            return action
        raise conflict(
            f"this action was already settled `{(settled.settlement or {}).get('outcome')}` by "
            f"{(settled.settlement or {}).get('by')}",
            extra={"code": ALREADY_SETTLED},
        )
    if doubted is None or not in_doubt:
        raise conflict(f"the action is {action.status}, not in doubt", extra={"code": NOT_IN_DOUBT})
    found = {
        "outcome": outcome.value,
        "by": principal.email,
        "note": body.note,
        "result": body.result if outcome is SettlementOutcome.MADE else None,
        "auth_age_seconds": age,
        **decided_alone(met_alone),
    }
    await _settled(session, project, action, doubted, principal, found)
    return action


class NotClosedYet(Exception):  # noqa: N818 - not a refusal: ask again
    """The action has not closed yet: a proof recorded now would be lost. The caller asks again."""


async def settle_by_evidence(
    session: AsyncSession, action_id: str, position: int, *, made: bool, by: str, detail: str
) -> Literal["settled", "already_settled", "not_in_doubt"]:
    """A proof that comes late settles the doubt of an effect that waited for it (ADR 0394 §6), under
    the platform's own principal, `by` naming what proves (`phone:<device>`).

    `made`: the effect is `done` with what it had answered, and the action resumes after it; else it is
    `not_made`, and what came before is compensated. Only the row of `position`, and only an awaited
    doubt: one the sender itself raised is a person's. A settlement already recorded wins: the late proof
    is written to the audit and changes nothing. `NotClosedYet` while the action is still running."""
    from ..rbac import SYSTEM

    action = (
        await session.execute(select(Action).where(Action.id == action_id).with_for_update())
    ).scalar_one_or_none()
    if action is None:
        raise ApiError(404, "Action not found", action_id)
    effect = (
        await session.execute(
            select(ActionEffect)
            .where(ActionEffect.action_id == action_id, ActionEffect.position == position)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if effect is None:
        return "not_in_doubt"
    if effect.settlement is not None:
        await record(
            session,
            SYSTEM,
            "action.evidence_late",
            org_id=action.org_id,
            target_type="action",
            target_id=action.id,
            position=position,
            by=by,
            made=made,
            detail=detail,
            settled=(effect.settlement or {}).get("outcome"),
        )
        return "already_settled"
    if effect.status != ActionStatus.IN_DOUBT.value:
        waiting = (action.result or {}).get("waiting") or {}
        if action.status == ActionStatus.AWAITING_EVIDENCE.value and waiting.get("position") == position:
            raise NotClosedYet(f"the action {action_id} still waits for the evidence of effect {position}")
        return "not_in_doubt"
    sent = (effect.result or {}).get("in_doubt") or []
    if not any(entry.get("awaited") for entry in sent):
        return "not_in_doubt"
    if action.status != ActionStatus.IN_DOUBT.value:
        raise NotClosedYet(f"the action {action_id} is {action.status}: it has not closed in doubt yet")
    project = await session.get(Project, action.project_id)
    assert project is not None  # an action's project outlives it (foreign key)
    proven = {
        "outcome": "made" if made else "not_made",
        "by": by,
        "note": detail or "settled by its evidence",
        "result": None,
        "auth_age_seconds": None,
    }
    await _settled(session, project, action, effect, SYSTEM, proven)
    return "settled"


async def _settled(
    session: AsyncSession,
    project: Project,
    action: Action,
    doubted: ActionEffect,
    principal: Any,
    found: dict[str, Any],
) -> None:
    """What a settlement writes, whoever settles: the caller has decided that they may, and holds the
    action's and the effect's rows locked. `found` is what was found: `outcome`, `by`, `note`, `result`
    (stated, `made` only), `auth_age_seconds`, and the sole member's marks."""
    outcome, by, note, result = found["outcome"], found["by"], found["note"], found["result"]
    auth_age_seconds = found["auth_age_seconds"]
    alone = {key: found[key] for key in ("sole_member", "rule_asked") if key in found}
    made = outcome == "made"
    now = utcnow()
    answered = dict((doubted.result or {}).get("answered") or {})
    record_of_it = {
        "position": doubted.position,
        "at": now.isoformat(),
        "in_doubt": list((doubted.result or {}).get("in_doubt") or []),
        **found,
    }
    doubted.settlement = record_of_it
    doubted.finished_at = now
    if made:
        # What the effect had answered before the doubt, then what was read where it was sent.
        doubted.status, doubted.result, doubted.error = "done", {**answered, **(result or {})}, None
    else:
        doubted.status, doubted.result = "not_made", None
        doubted.error = f"not made, as {by} recorded: {note}"[:2000]
    # Compare-and-set, as a decision: of two settlements at once only one moves the action.
    moved = await session.execute(
        update(Action)
        .where(Action.id == action.id, Action.status == ActionStatus.IN_DOUBT.value)
        # Its date has come and gone: `approved` again, it is not one that waits to leave (ADR 0398).
        .values(
            status=ActionStatus.APPROVED.value, error=None, finished_at=None, send_at=None, updated_at=now
        )
        .execution_options(synchronize_session=False)
    )
    if moved.rowcount != 1:  # type: ignore[attr-defined]
        raise conflict("another settlement has just been made", extra={"code": ALREADY_SETTLED})
    await session.refresh(action)
    await record(
        session,
        principal,
        "action.settle",
        org_id=project.org_id,
        target_type="action",
        target_id=action.id,
        outcome=outcome,
        position=doubted.position,
        auth_age_seconds=auth_age_seconds,
        # A person is the entry's actor; what proves is nobody's account, so it is named.
        **({"by": by} if principal.kind == "system" else {}),
        **alone,
    )
    await persist_event(
        session,
        EventType.ACTION_SETTLED,
        project_id=project.id,
        work_item_id=action.work_item_id,
        project_slug=project.slug,
        subject=action.id,
        outcome=outcome,
        position=doubted.position,
        by=by,
    )
    start_once_committed(session, action, again=True)
