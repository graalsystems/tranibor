# SPDX-License-Identifier: Apache-2.0
"""A person's decision on a step: the rules `postDecision` runs, in one place for every route that takes
one (ADR 0392).

`decide` makes NONE of the three checks that say who is asking: its caller does. They are that the work
item was loaded for this person (`work_item_access.load`), that the credential is the person's own
(`decision_session.require_person_session`) and that they hold `item:decide` on the project (or what
stands for it on the caller's door). A route that skips one lets a reader, or a token, decide.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Control, EventType, HumanDecision, HumanRequestKind, Workflow
from tranibor_core import WorkflowEngine, utcnow
from tranibor_core.dsl.groups import group_for
from tranibor_core.plugins import app_cards
from tranibor_core.run_closure import run_is_closed

from ..audit import record
from ..config import Settings
from ..db.models import HumanRequest, Project, Run, WorkItem
from ..errors import ApiError, conflict, forbidden, unprocessable
from ..extensions import GestureRequest, check_gesture
from ..logging import get_logger
from ..personal_installation import decided_alone, decides_alone, require_fresh_alone
from ..rbac import Principal
from ..schemas import DecisionRequest
from ..temporal import InterpreterNotRunningError, deliver_control, deliver_decision, get_temporal
from . import decision_permits
from .capabilities import GRANTED, REFUSED, asks_for_exact_host, grant
from .decision_drafts import compared
from .definitions import work_item_workflow, workflow_model
from .events import persist_event
from .human_assignee import (
    StepAssignee,
    assignee_of_the_request,
    refusal,
    sla_passed,
    step_verdict,
)
from .pending_requests import (
    ParkedStage,
    already_answered_here,
    is_parking_request,
    parked_stage,
    pending_request,
    sends_back_to_the_parked_stage,
    supersede_parking_requests,
)
from .project_policy_hosts import add_host, require_policy_write
from .routing import refuse_reserved_fields, validate_fields
from .scope_grants import grant_approved_scope_change
from .work_item_controls import grant_top_up
from .work_item_repository import apply_repository_change
from .workflow_publications import approved_versions

logger = get_logger("tranibor.work_items")

#: The code of the 409 a decision on a request already decided answers: a caller tells it from the others.
ALREADY_DECIDED = "already_decided"

#: Where a decision was taken: the closed list of the contract.
Channel = Literal["web", "tracker", "slack", "cli", "api", "board", "app"]


async def decide(  # noqa: PLR0913 — who decides, on what, and the two things a door may say otherwise
    session: AsyncSession,
    principal: Principal,
    item: WorkItem,
    project: Project,
    org_slug: str,
    body: DecisionRequest,
    *,
    settings: Settings,
    channel: Channel = "web",
    answers_for: frozenset[str] | None = None,
    audit_extra: Mapping[str, Any] | None = None,
) -> HumanRequest:
    """Record the decision, pass it to the workflow, and close the human request, which is returned.

    The caller has made the three checks (see the module): this function makes none of them. `answers_for`
    `None` is the step's own rule (`step_verdict`); a set stands for the person's groups (ADR 0392 point 6),
    entries as a manifest writes them (`owner`, `{project}-owner`): no override, no sole member, and a step
    addressed to nobody is refused. `settings` is the door's: no rule below reads it yet. `audit_extra` is
    what the door adds to the `workitem.decision` row (an app: who drew the screen)."""
    workflow = workflow_model(await work_item_workflow(session, item))
    request_row = await _request_to_decide(session, item, workflow, body.request_id)
    assignee, met_alone = await _who_answers(
        session, principal, item, project, org_slug, request_row, answers_for
    )
    # The transition the decision takes (ADR 0320): a policy on a transition judges the one taken.
    # A send-back or an answer names no transition: it follows the request's own (ADR 0320).
    offered = _offered(request_row, body.transition_id if body.kind in {"approve", "complete"} else None)
    taken = offered.get("transition_id") or request_row.transition_id
    await check_gesture(
        session,
        GestureRequest(
            "workitem.decision",
            org_slug,
            principal,
            {
                "project": project.slug,
                "work_item": item.tracker_key,
                "transition_id": taken,
                "request_kind": request_row.kind,
                "request_payload": request_row.payload,
                "decision": body.kind,
            },
        ),
    )

    replays = _replays_with(workflow, item, request_row, body)
    # The abandon step of a work item a failed step parked, sent back: that step replays (LEARNING-53).
    sent_back_to = (
        await sends_back_to_the_parked_stage(session, workflow, item, request_row)
        if body.kind == "reject"
        else None
    )
    # A choice says what it is (ADR 0320): a task's choice is completed, an approval's approved.
    is_task = (offered.get("kind") or request_row.kind) == HumanRequestKind.TASK.value
    is_capability = request_row.kind == HumanRequestKind.CAPABILITY.value
    if is_capability and body.kind not in {"approve", "reject"}:
        raise unprocessable("a capability request is approved or rejected (`approve`, `reject`)")
    opens_a_host = is_capability and body.kind == "approve" and asks_for_exact_host(request_row.payload or {})
    if opens_a_host:
        # Approving opens the host in the policy: the right that edits it, before anything is written.
        await require_policy_write(session, principal, project, org_slug)
    if body.kind == "complete" and not is_task:
        raise unprocessable("only a task is completed (`complete`); here: approve, reject or answer")
    if is_task and body.kind not in {"complete", "reject"}:
        raise unprocessable("a task is completed (`complete`, with its values) or sent back (`reject`)")
    values, attested_sentence = (
        await _complete_the_task(session, project, item, offered, body)
        if body.kind == "complete"
        else ({}, None)
    )

    kind_map = {
        "approve": HumanRequestKind.APPROVAL,
        "reject": HumanRequestKind.APPROVAL,
        "answer": HumanRequestKind.QUESTION,
        "scope_change": HumanRequestKind.SCOPE_CHANGE,
        "complete": HumanRequestKind.TASK,
    }
    decision = HumanDecision(
        request_id=request_row.id,
        # Named only when the person took another transition than the request's own (ADR 0320).
        transition_id=taken if taken != request_row.transition_id else None,
        kind=_decided_kind(request_row, is_task, kind_map[body.kind]),
        approved=body.kind in {"approve", "scope_change", "complete"} if body.kind != "reject" else False,
        answer=body.answer,
        granted_paths=body.granted_paths,
        reason=body.reason,
        values=values,
        attestation=attested_sentence,
        decided_by=principal.email,
        channel=channel,
    )
    if decision.approved and request_row.kind == HumanRequestKind.SCOPE_CHANGE.value:
        # The approved paths join the work item's scope before the stage replays or the decision travels:
        # the next run writes under them instead of asking for them again (#3262). The policy's
        # `deny_paths` is read again here, whatever the request's payload says.
        decision.granted_paths = await grant_approved_scope_change(session, project, item, request_row)
    if decision.approved:
        # What they approve, before anything else is written: the step publishes these versions (S95-12).
        decision.outputs = await approved_versions(session, item, taken)
    request_row.decided_at = utcnow()
    request_row.decided_by = principal.email
    # The interpreter receives the decision as the contract writes it; the row keeps the mark beside it.
    request_row.decision = {
        **decision.model_dump(mode="json"),
        **decided_alone(met_alone),
        **decision_permits.signed(principal),
    }
    # Written, and its row locked, before the interpreter hears of it: `close_human_request` waits for this
    # transaction instead of writing what the signal carries over it.
    await session.flush()

    # A work item a demonstration history imported has no workflow (ADR 0216): its decision is recorded
    # and audited, and passed to nothing — no interpreter is signalled, so no agent runs and nothing is
    # written outside the platform. The column is the import's alone to set; a payload is not trusted.
    imported = {"imported": True} if item.imported else {}
    if is_capability:
        # No stage waits on it: the run went on, told `pending`. The approval is a grant for that run, and
        # for an exact host it also opens the host in the project's policy and replays the parked step.
        await _decide_capability(
            session, principal, project, item, request_row, decision, workflow, opens_a_host=opens_a_host
        )
    elif not item.imported:
        try:
            if sent_back_to is not None:
                await _replay_instead_of_abandoning(session, principal, project, item, sent_back_to, body)
            elif replays is None:
                await deliver_decision(item, project, decision)
            else:
                await _replay_the_parked_stage(
                    session, principal, project, item, request_row, replays, channel=channel
                )
        except InterpreterNotRunningError as gone:
            # The request transaction rolls back: the request stays pending, and the same request is
            # answered once the interpreter runs again. Restarting it here would undo a `stop`, and would
            # not restart one that completed (ALLOW_DUPLICATE_FAILED_ONLY) while saying it had.
            raise await interpreter_not_running(gone, "this decision") from gone
    await persist_event(
        session,
        EventType.WORKITEM_HUMAN_DECIDED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        kind=body.kind,
        by=principal.email,
        **({"fields": sorted(values), "attestation": attested_sentence} if is_task else {}),
        **({"transition_id": decision.transition_id} if decision.transition_id else {}),
        **imported,
    )
    # Whether the person decided what their client drafted (ADR 0163 point 7): how often a draft is taken.
    drafted = compared(request_row.draft, body.kind, body.model_dump(mode="json"))
    await record(
        session,
        principal,
        "workitem.decision",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        kind=body.kind,
        **({"draft": drafted} if drafted else {}),
        # The person the template resolved to when the request was answered (ADR 0247 §9).
        **(
            {"resolved_responsible": assignee.user}
            if assignee and assignee.responsible and assignee.user
            else {}
        ),
        **imported,
        **decided_alone(met_alone),
        **(audit_extra or {}),
    )
    return request_row


async def _who_answers(
    session: AsyncSession,
    principal: Principal,
    item: WorkItem,
    project: Project,
    org_slug: str,
    request_row: HumanRequest,
    answers_for: frozenset[str] | None,
) -> tuple[StepAssignee | None, list[str]]:
    """Who the step is addressed to, and what a personal installation's one person met alone; 403 for a
    person who may not answer it."""
    # A step addressed to a group is answered by a member of it (ADR 0044, ADR 0052), one addressed to
    # a person by that person, the group joining once the SLA has passed (ADR 0153): the rank above is
    # necessary, not sufficient. An organisation administrator may override — audited, never silent.
    # A personal installation's one person answers a group's step as its member, and the decision says so;
    # every step they answer, addressed to a group, to them or to nobody, is answered freshly signed in
    # (ADR 0242 §3).
    assignee = await assignee_of_the_request(session, item, request_row)
    after_sla = sla_passed(request_row)
    if answers_for is not None:
        require_answers_for(principal, assignee, answers_for, project, after_sla=after_sla)
        return assignee, []
    verdict, met_alone = await step_verdict(
        session, principal, org_slug, project.org_id, assignee, after_sla=after_sla
    )
    if verdict == "refused" and assignee is not None:
        raise forbidden(refusal(assignee, after_sla=after_sla))
    if met_alone or await decides_alone(session, project.org_id, principal):
        require_fresh_alone(principal, None, gesture="answering this step")
    if verdict == "override" and assignee is not None:
        await record(
            session,
            principal,
            "workitem.decision.group_override",
            org_id=project.org_id,
            target_type="work_item",
            target_id=item.id,
            group=assignee.group,
            transition=request_row.transition_id,
            **({"user": assignee.user} if assignee.user else {}),
            **({"reassigned": True} if assignee.reassigned else {}),
        )
    return assignee, met_alone


def require_answers_for(
    principal: Principal,
    assignee: StepAssignee | None,
    answers_for: frozenset[str],
    project: Project,
    *,
    after_sla: bool,
) -> None:
    """403 unless the step names this person, or its group is one of `answers_for`. The set replaces the
    person's groups and nothing else: a step that asks a person first still keeps its group for after the
    SLA (ADR 0153)."""
    if assignee is None:
        raise forbidden("this step is addressed to nobody: a role answers only a step of one of its groups")
    if app_cards.may_answer(
        assignee.user,
        assignee.group,
        email=principal.email,
        answers_for={group_for(group, project.slug) for group in answers_for},
        after_sla=after_sla,
    ):
        return
    raise forbidden(refusal(assignee, after_sla=after_sla))


async def _complete_the_task(
    session: Any, project: Project, item: WorkItem, payload: dict[str, Any], body: DecisionRequest
) -> tuple[dict[str, Any], str | None]:
    """A task done (S20-06): its values validated by ITS form — nothing that is not in it —,
    the attestation when it asks for one, then the values poured into the ticket's fields,
    validated in turn by the pinned workflow. The decision keeps them, with the attested sentence exactly
    as it was shown: that is the proof. `payload` is the request's, or the choice the decision names (ADR
    0320): its own form and attestation."""
    import jsonschema

    form = dict(payload.get("form") or {})
    outside = sorted(set(body.values) - set(form.get("properties") or {}))
    if outside:
        raise unprocessable(f"not in the task's form: {', '.join(outside)}")
    errors = sorted(
        jsonschema.Draft202012Validator(form).iter_errors(body.values), key=lambda e: list(e.path)
    )
    if errors:
        raise unprocessable(
            "the task is not filled in", [{"loc": ["values", *e.path], "msg": e.message} for e in errors]
        )
    attest = payload.get("attest")
    if attest and not body.attested:
        raise unprocessable(f"the task asks you to attest: “{attest}”")
    workflow = workflow_model(await work_item_workflow(session, item))
    refuse_reserved_fields(body.values)
    await apply_repository_change(session, project, item, body.values)
    field_values = {**(item.fields or {}), **body.values}
    validate_fields(workflow.metadata.inputs, field_values, workflow.metadata.name)
    item.fields = field_values
    return dict(body.values), (str(attest) if attest else None)


def _offered(request_row: HumanRequest, transition_id: str | None) -> dict[str, Any]:
    """What the decision answers: the choice it names among those the request offers (ADR 0320, #2110), with
    its own form and attestation; the request's own payload when it names none, or names the request's own
    transition on a request that offers no choice. 422 for a transition the request does not offer."""
    payload = dict(request_row.payload or {})
    choices = [dict(c) for c in payload.get("choices") or [] if isinstance(c, dict)]
    if not transition_id or (not choices and transition_id == request_row.transition_id):
        return payload
    chosen = next((c for c in choices if c.get("transition_id") == transition_id), None)
    if chosen is None:
        offered = ", ".join(str(c.get("transition_id")) for c in choices) or str(request_row.transition_id)
        raise unprocessable(f"this request does not offer `{transition_id}`: {offered}")
    return chosen


async def _request_to_decide(
    session: AsyncSession, item: WorkItem, workflow: Workflow, request_id: str | None
) -> HumanRequest:
    """The request a decision answers: the one it names, or the one the console shows."""
    if request_id:
        # The request is one of THIS work item's: a decision never answers (and closes) another item's
        # request, which that item's interpreter would not receive (S67-15).
        named = select(HumanRequest).where(
            HumanRequest.id == request_id, HumanRequest.work_item_id == item.id
        )
        row = (await session.execute(named)).scalar_one_or_none()
    else:
        # Never the abandon step while another request is open (FON-319): see `pending_requests`.
        row = await pending_request(session, item, workflow)
    if row is None:
        raise conflict("no human request is pending on this work item")
    # Locked, and read again: of two decisions taken at once, from two doors or by two people, the second
    # waits, then reads that the request is decided. One decision reaches the workflow.
    row = (
        await session.execute(
            select(HumanRequest)
            .where(HumanRequest.id == row.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    if row.decided_at is not None:
        raise conflict("this request has already been decided", extra={"code": ALREADY_DECIDED})
    if (earlier := await already_answered_here(session, workflow, item, row)) is not None:
        raise conflict(
            f"{earlier.decided_by or 'someone'} already decided another request of this work item at "
            f"{earlier.decided_at:%H:%M:%S} UTC, and the work item is acting on it: this request no longer "
            "applies. Wait for the work item to move, then decide what it asks next."
        )
    return row


def _replays_with(
    workflow: Workflow, item: WorkItem, request_row: HumanRequest, body: DecisionRequest
) -> str | None:
    """The words an approval or a send-back gives the step that parked the work item, which replays with
    them (empty: it just replays); None when the decision goes to the workflow as it is."""
    if body.kind not in {"approve", "reject"} or not is_parking_request(workflow, item, request_row):
        return None
    words = (body.reason or body.answer or "").strip()
    if not words and request_row.kind == HumanRequestKind.QUESTION.value:
        raise unprocessable("a question is answered with a text (`answer`), not approved or sent back empty")
    return words


async def _replay_the_parked_stage(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    request_row: HumanRequest,
    words: str,
    *,
    channel: Channel,
) -> None:
    """A person approved or sent back what the step that parked the work item asked: the step replays
    (FON-319, FON-346).

    Their words go to the interpreter as the answer to the request: the agent that resumes reads them,
    whatever inputs its step declares. Without a word, an approval is "Replay the stage". Either way the
    interpreter closes the abandon step left open and gives the stage one more attempt. Sent as an approval,
    the interpreter ignored it as stale (#1795), and the only button that did something abandoned the work
    item. An escalation's spent budget is refused here, as for "Replay the stage": the replay would be
    refused its key at once and park the work item again."""
    if request_row.kind != HumanRequestKind.QUESTION.value:
        await grant_top_up(session, principal, project, item, None)
    if words:
        answer = HumanDecision(
            request_id=request_row.id,
            kind=HumanRequestKind.QUESTION,
            approved=True,
            answer=words,
            decided_by=principal.email,
            channel=channel,
        )
        await deliver_decision(item, project, answer)
        return
    replay = Control(action="rerun_stage", reason="the escalation was approved", by=principal.email)
    await deliver_control(item, project, replay)


async def _replay_instead_of_abandoning(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    parked: ParkedStage,
    body: DecisionRequest,
) -> None:
    """The abandon step of a parked work item, sent back: not abandoned, the step that parked it replays
    (LEARNING-53). Before, the send-back went to the workflow as it is: no `on_reject`, the work item stayed
    where it stood and the same abandon step was asked again, so "Approve" was the only gesture that did
    anything.

    It goes as "Replay the stage" does (`rerun_stage`): a control, never an approval-shaped answer, so an
    interpreter that cannot resume (nothing parked it, as far as it knows) forgets it instead of abandoning.
    The reason, if one was typed, is put where the replayed step's agent reads a person's answer, at the
    head of its prompt (`human_answer`). A spent budget is refused here, as for "Replay the stage"."""
    await grant_top_up(session, principal, project, item, None)
    words = (body.reason or "").strip()
    if words:
        documents = dict(item.documents or {})
        documents["human_answer"] = (
            f"The step {parked.display} failed and the work item was not abandoned: it was sent back to that "
            f"step.\n\nWhy it failed: {parked.summary or parked.reason or 'not recorded'}\n\n"
            f"What the person said: {words}"
        )
        documents["human_answer_by"] = (
            f"Sent back by {principal.email} at {utcnow().isoformat(timespec='seconds')}"
        )
        item.documents = documents
    await supersede_parking_requests(session, item, principal.email)
    replay = Control(action="rerun_stage", reason="the abandon was sent back", by=principal.email)
    await deliver_control(item, project, replay)


def _decided_kind(request_row: HumanRequest, is_task: bool, mapped: HumanRequestKind) -> HumanRequestKind:
    if is_task:
        return HumanRequestKind.TASK
    return HumanRequestKind.CAPABILITY if request_row.kind == HumanRequestKind.CAPABILITY.value else mapped


async def _decide_capability(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    request_row: HumanRequest,
    decision: HumanDecision,
    workflow: Workflow,
    *,
    opens_a_host: bool,
) -> None:
    """A person's answer to a capability request: a grant for the run, or a refusal; audited either way.

    An exact host approved is also opened in the project's policy (TRANIBOR-48) and, when the step that
    asked is the one the work item is parked by, that step runs again."""
    payload = request_row.payload or {}
    opened: dict[str, Any] | None = None
    replay = False
    if opens_a_host:
        replay = await _waits_for_this_request(session, item, request_row, workflow)
        if replay:
            # Read-only: a spent budget answers 409 before anything is written, not after the host is open.
            await grant_top_up(session, principal, project, item, None)
        run_id = payload.get("run_id")
        run = await session.get(Run, str(run_id)) if run_id else None
        host = str(payload["name"])
        result = await add_host(session, principal, project, host, run=run, request_id=request_row.id)
        opened = {
            "scope": "project",
            "host": host,
            "policy_version": result.policy_version,
            "already_open": result.already_open,
        }
        request_row.decision = {**(request_row.decision or {}), "opened": opened, "replayed": replay}
        if run is not None and not run_is_closed(run):
            await grant(session, request_row, project, principal.email)
    elif decision.approved:
        await grant(session, request_row, project, principal.email)
    await record(
        session,
        principal,
        GRANTED if decision.approved else REFUSED,
        org_id=project.org_id,
        target_type="run",
        target_id=payload.get("run_id"),
        kind=payload.get("kind"),
        name=payload.get("name"),
        request_id=request_row.id,
        **({"opens": "project"} if opened else {}),
        **({"reason": decision.reason} if decision.reason else {}),
    )
    if replay and opened is not None:
        await _replay_with_the_host(session, principal, project, item, request_row, str(opened["host"]))


async def _waits_for_this_request(
    session: AsyncSession, item: WorkItem, request_row: HumanRequest, workflow: Workflow
) -> bool:
    """The work item stands parked by the very step that asked: replaying it is what the person wants."""
    if item.imported or item.state != WorkflowEngine(workflow).question_state():
        return False
    parked = await parked_stage(session, item, workflow)
    return parked is not None and parked.transition == request_row.transition_id


async def _replay_with_the_host(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    request_row: HumanRequest,
    host: str,
) -> None:
    """The host is open: tell the agent that replays, close the question of the parked step, commit, and only
    then deliver `rerun_stage`. The replayed run prepares in its own session: it must read the policy version
    written here, which an open transaction would hide from it (TRANIBOR-48, AC13). The abandon step's request
    is left to the interpreter, which closes it when it handles the replay."""
    documents = dict(item.documents or {})
    documents["human_answer"] = (
        f"A person opened the host `{host}` for this project's network after your request: the step runs "
        "again and can reach it."
    )
    documents["human_answer_by"] = (
        f"Approved by {principal.email} at {utcnow().isoformat(timespec='seconds')}"
    )
    item.documents = documents
    await supersede_parking_requests(session, item, principal.email)
    await session.commit()
    try:
        await deliver_control(
            item, project, Control(action="rerun_stage", reason="the host was opened", by=principal.email)
        )
    except InterpreterNotRunningError as gone:
        # The host stays open and the request stays decided: the person approved it, and a policy version is
        # restored by `PUT` or an earlier version. Only the replay did not happen, and the answer says so.
        request_row.decision = {**(request_row.decision or {}), "replayed": False}
        await session.commit()
        error = await interpreter_not_running(gone, "the replay of the step")
        detail = f"{error.detail}; the host is open: replay the stage when it runs"
        raise ApiError(
            error.status_code,
            error.title,
            detail,
            errors=[{"code": "interpreter_not_running", "msg": detail}],
        ) from gone


async def interpreter_not_running(gone: InterpreterNotRunningError, what: str) -> ApiError:
    """409, not 500, when the interpreter a signal is for has ended (#679): the cause, and what to do."""
    state = await get_temporal().describe(gone.workflow_id)
    logger.warning(
        "signal to an interpreter that is not running",
        workflow_id=gone.workflow_id,
        status=state.status if state else None,
        error=gone.cause,
    )
    if state is not None and state.status == "COMPLETED":
        detail = (
            f"the interpreter of this work item has completed: nothing received {what}, and a completed "
            "interpreter is not started again under the same id, so this work item no longer waits for it"
        )
    else:
        how = f"its last run is {state.status}" if state is not None else "Temporal has no run of it"
        detail = (
            f"the interpreter of this work item is not running ({how}): nothing received {what}; send the "
            f"action `mark_agent_ready` to start it again, then send {what} again"
        )
    return ApiError(
        status.HTTP_409_CONFLICT,
        "Interpreter not running",
        detail,
        errors=[{"code": "interpreter_not_running", "msg": detail}],
    )
