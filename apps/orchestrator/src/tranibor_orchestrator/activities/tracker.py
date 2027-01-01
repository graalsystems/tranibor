# SPDX-License-Identifier: Apache-2.0
"""Tracker activities: state mirror, status comment, board fields, human requests."""

from __future__ import annotations

import contextlib
from typing import Any

from sqlalchemy import or_, select, update
from temporalio import activity
from tranibor_api.db.models import Action, Deployment, Event, Finding, HumanRequest, Release, Run, WorkItem
from tranibor_api.logging import get_logger
from tranibor_api.services import (
    ForgeAssignees,
    WorkItemBirth,
    came_back_since,
    default_responsible,
    ended_actions,
    new_human_request,
    new_work_item,
    offer_tracker_assignee,
    pending_requests,
    persist_event,
    personal_notices,
    record_held_note,
    record_human_verdict,
    record_terminal_outcome,
    reopen_work_item,
    restart_payload,
    spaces,
    work_item_dependencies,
)
from tranibor_api.services.initiator import initiator
from tranibor_contracts import ActionStatus, EventType, HumanActor, HumanRequestKind, StageResult, wire
from tranibor_contracts.open_lists import STORED
from tranibor_contracts.workflow import is_production_state, transition_effect
from tranibor_core import (
    Message,
    TrackerStateMapping,
    WorkflowEngine,
    elapsed_seconds,
    matches_any,
    notice_events,
    utcnow,
)
from tranibor_core.domain import TRACKER_FIELD, TRIAL_STATE
from tranibor_core.gates import ALREADY_FIXED_GATE
from tranibor_core.restricted import WITHHELD, is_marked
from tranibor_core.temporal_connection import ORG_MEMO, organisation_scope

from ..config import get_settings
from ..markdown import STATUS_MARKER, StageLine, StatusComment, render_human_request
from .base import (
    console_base,
    db,
    load_work_item,
    project_bundle,
    project_key,
    tell_project,
    tracker_for,
    tracker_owns_items,
    work_item_workflow,
)
from .change_brief import BRIEF_KEY, change_brief
from .interpretation import FINISHED_RUNS, settle_finished_runs

logger = get_logger("choregos.tracker")

#: The delivery comment: one per work item, rewritten if needed, so a replayed close_out does not
#: post a second one.
DELIVERED_MARKER = wire.marker("delivered")
#: The comment that closes a work item already fixed on the default branch (S22-47): one, upserted.
ALREADY_FIXED_MARKER = wire.marker("already-fixed")


#: The reason the interpreter mirrors the state it (re)starts from: no decision is applied then.
STARTED_REASON = "started"
#: How a work item stopped outside a terminal state ended, for its decisions: dropped.
CANCELLED_OUTCOME = "cancelled"


def _via(bundle: Any) -> dict[str, Any]:
    """The tracker write an event stands for (ADR 0107 point 4): its connector type and account."""
    return {"via": bundle.tracker_via} if bundle.tracker_via else {}


def _state_label(state: Any, name: str | None) -> str | None:
    """The tracker label of a state: the one the workflow declares, else `tranibor:<state>` (ADR 0226,
    R9c). `None` for no state."""
    if state is not None and state.tracker is not None:
        return str(state.tracker.label) if state.tracker.label else None
    return wire.state_label(name) if name else None


def _stale_state_labels(label: str | None, previous: str | None) -> list[str]:
    """The state labels a state change removes beside the new one: the previous state's, so an issue never
    carries two states. Only the platform's state-label family is removed; a label a workflow names without
    that prefix is the workflow's own. A state that sets no label (its `tracker` names a status only)
    removes none, as before. Replayed, the same list: removing a label the issue no longer has changes
    nothing.

    Since 0.34.0 the former prefix is neither read as a state nor written (ADR 0226, R9c), but an issue whose
    last state change predates 0.30.0 still carries its state under it: the former form of the previous
    and of the new state's label is removed too (`wire.former_state_label`), and so is a previous label a
    workflow still declares under the former prefix. Removing a label is harmless; leaving it would show
    two states on the issue."""
    if not label:
        return []
    stale = {
        former for name in (label, previous) if name and (former := wire.former_state_label(name)) is not None
    }
    if previous and (wire.is_state_label(previous) or wire.is_former_state_label(previous)):
        stale.add(previous)
    return sorted(stale - {label})


@activity.defn(name="mirror_state")
async def mirror_state(payload: dict[str, Any]) -> dict[str, Any]:
    """Mirrors the workflow state in the tracker: the board column and the scoped label.

    Any other mirror than the start applies a decision (or an external move, a migration): the runs
    of the work item that are over have then had their outcome applied, and are marked decided
    (`runs.decided_at`, #552) in the same transaction as the state. A restarted interpreter reads
    back only a succeeded run not decided yet. Idempotent: a run already marked keeps its time.
    """
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        state_name = payload["state"]
        state = (await work_item_workflow(session, item)).states.get(state_name)
        if payload.get("reason") != STARTED_REASON:
            await session.execute(
                update(Run)
                .where(
                    Run.work_item_id == item.id,
                    Run.status.in_(FINISHED_RUNS),
                    Run.decided_at.is_(None),
                )
                .values(decided_at=utcnow())
            )
            # The same decision settles them (ADR 0326): what S101-03 measures from each run's `ended_at`.
            await settle_finished_runs(session, item.id)
        if state is not None and state.terminal and item.closed_at is None:
            item.closed_at = utcnow()
        # An escalation says where the work item resumes (S22-41): an interpreter started again
        # from the database reads it there (`escalation_context`).
        parked = {"parked": list(payload["parked"])} if payload.get("parked") else {}
        await _move_to(session, bundle, item, state_name, payload.get("reason", ""), parked)
        # Parked, the work item waits for a person and for no run: what a run asked is moot (#3492).
        await pending_requests.supersede_at_parking(session, item, await work_item_workflow(session, item))
        return {"state": state_name, "display": state.display if state else state_name}


async def _move_to(
    session: Any,
    bundle: Any,
    item: WorkItem,
    state_name: str,
    reason: str,
    extra: dict[str, Any] | None = None,
) -> None:
    """The work item takes `state_name`: the tracker's column and scoped label, and a `state_changed` event
    when the state changed. One path for the interpreter's mirror and for a stopped work item's end
    (`close_out`)."""
    states = (await work_item_workflow(session, item)).states
    state, previous = states.get(state_name), item.state
    item.state = state_name
    label = _state_label(state, state_name)
    mapping = TrackerStateMapping(
        status=(state.tracker.status if state and state.tracker else None),
        label=label,
        remove_labels=_stale_state_labels(label, _state_label(states.get(previous), previous)),
    )
    await tracker_for(bundle, item).set_state(item.tracker_key, mapping)
    if previous != state_name:
        await persist_event(
            session,
            EventType.WORKITEM_STATE_CHANGED,
            project_id=bundle.project.id,
            work_item_id=item.id,
            project_slug=bundle.slug,
            subject=item.tracker_key,
            **{"from": previous, "to": state_name, "reason": reason, **(extra or {})},
            **_via(bundle),
        )


#: The note a held task leaves in its person's inbox (`note_held_step`).
HELD_NOTE = "step_failed"


@activity.defn(name="note_held_step")
async def note_held_step(payload: dict[str, Any]) -> dict[str, Any]:
    """A failed step holds its work item where it started, paused (tranibor#2808): a work item that names an
    assistant's task (`documents.task`) leaves its person a `step_failed` note, which their inbox lists
    with the task's other deliveries: which step, why, and what the work item has cost. Nothing is retried.
    Any other work item says it in its state's reason, as before. Idempotent: the same note, the same
    revision."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        task = (item.documents or {}).get("task")
        if not isinstance(task, dict):
            return {"noted": False}
        name = str(task.get("task") or "task")
        why = str(payload.get("reason") or "no reason given")
        run = await session.get(Run, payload["run_id"]) if payload.get("run_id") else None
        # The summary of the step's own run only: a refusal before any run leaves an earlier step's last run.
        ours = run is not None and run.work_item_id == item.id and run.transition_id == payload["transition"]
        summary = str((run.result or {}).get("summary") or "") if ours and run is not None else ""
        if summary and summary not in why:
            why = f"{why}: {summary[:1000]}"
        text = (
            f"# The task `{name}` stopped\n\n"
            f"Its step `{payload['transition']}` failed, and it is not tried again: another attempt would "
            "meet the same failure.\n\n"
            f"**Why**: {why}\n\n"
            f"**Cost so far**: ${float(payload.get('cost_usd') or 0.0):.2f}\n\n"
            "Run the task again once the cause is fixed, or stop it."
        )
        row = await record_held_note(
            session,
            org_id=bundle.project.org_id,
            item=item,
            name=HELD_NOTE,
            text=text,
            transition=str(payload["transition"]),
        )
        return {"noted": True, "artifact": row.id, "version": row.version}


@activity.defn(name="record_status_comment_missed")
async def record_status_comment_missed(payload: dict[str, Any]) -> dict[str, Any]:
    """Publish that the tracker did not take the status comment once its retries were spent (S62-20).

    The work item goes on (S62-17); this event is what its timeline shows, so a person knows the board
    may lag until the next state rewrites the comment. It touches no tracker: only the database.
    """
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        missed = {"state": payload.get("state") or item.state, "error": str(payload.get("error") or "")[:500]}
        await persist_event(
            session,
            EventType.WORKITEM_STATUS_COMMENT_MISSED,
            project_id=bundle.project.id,
            work_item_id=item.id,
            project_slug=bundle.slug,
            subject=item.tracker_key,
            **missed,
        )
    return missed


@activity.defn(name="update_status_comment")
async def update_status_comment(payload: dict[str, Any]) -> dict[str, str]:
    """Rewrite the single status comment and the structured fields of the board (§4.3)."""
    settings = get_settings()
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        # The WORK ITEM's workflow (ADR 0031): the comment names the one it was born in.
        workflow = await work_item_workflow(session, item)
        runs = (
            (await session.execute(select(Run).where(Run.work_item_id == item.id).order_by(Run.created_at)))
            .scalars()
            .all()
        )
        requests = (
            (
                await session.execute(
                    select(HumanRequest)
                    .where(HumanRequest.work_item_id == item.id)
                    .order_by(HumanRequest.requested_at)
                )
            )
            .scalars()
            .all()
        )
        findings = (
            (await session.execute(select(Finding).where(Finding.origin_work_item_id == item.id)))
            .scalars()
            .all()
        )
        finding_labels: list[str] = []
        for finding in findings:
            created = (
                await session.get(WorkItem, finding.created_work_item_id)
                if finding.created_work_item_id
                else None
            )
            reference = created.tracker_key if created else finding.id[:8]
            finding_labels.append(f"{reference} ({finding.type}, {finding.severity})")

        lines: list[StageLine] = []
        events: list[tuple[Any, str]] = [(run, "run") for run in runs] + [(req, "human") for req in requests]
        events.sort(key=lambda pair: getattr(pair[0], "created_at", None) or pair[0].requested_at)
        for index, (entry, kind) in enumerate(events, start=1):
            if kind == "run":
                tokens = entry.tokens or {}
                state = (
                    workflow.states.get(entry.stage_input.get("transition", {}).get("to", ""))
                    if entry.stage_input
                    else None
                )
                duration = elapsed_seconds(entry.started_at, entry.ended_at)
                # A marked work item's run summaries stay in the console (ADR 0114 §6).
                summary = (entry.result or {}).get("summary", entry.status)
                outcome = entry.status if is_marked(item) else summary
                lines.append(
                    StageLine(
                        index=index,
                        label=state.display if state else entry.stage_role,
                        actor=f"agent {entry.stage_role}",
                        backend=entry.backend,
                        model=(entry.model or "").split("/")[-1],
                        tokens_in=int(tokens.get("tokens_in", 0)),
                        tokens_out=int(tokens.get("tokens_out", 0)),
                        tokens_cached=int(tokens.get("tokens_cached", 0)),
                        cost_eur=float(tokens.get("cost_eur", 0.0)),
                        duration_s=duration,
                        outcome=str(outcome)[:120],
                    )
                )
            else:
                decided = entry.decided_at
                duration = elapsed_seconds(entry.requested_at, decided)
                decision = (entry.decision or {}).get("approved")
                outcome = "waiting" if decided is None else ("approved" if decision else "sent back")
                lines.append(
                    StageLine(
                        index=index,
                        label={
                            "approval": "Approval",
                            "question": "Question",
                            "scope_change": "Scope",
                        }.get(entry.kind, entry.kind),
                        actor=entry.decided_by or "a person",
                        duration_s=duration,
                        outcome=outcome,
                    )
                )

        console = await console_base(bundle)
        totals = item.totals or {}
        engine = bundle.engine
        budget_usd = engine.budget_ticket(item.size)
        state = workflow.states.get(item.state)
        estimate = payload.get("estimate_eur")
        comment = StatusComment(
            workflow=workflow.metadata.name,
            workflow_version=workflow.metadata.version,
            size=item.size,
            risk=item.risk,
            state_display=state.display if state else item.state,
            budget_eur=round(budget_usd * settings.fx_usd_eur, 2),
            spent_eur=float(totals.get("cost_eur", 0.0)),
            pr_url=item.pr_url,
            run_url=f"{console}/p/{bundle.slug}/items/{item.id}",
            estimate_eur=estimate,
            over_estimate=bool(payload.get("over_estimate")),
            findings=finding_labels,
            memory_note=None if is_marked(item) else payload.get("memory_note"),
            lines=lines,
        )
        markdown = comment.render()
        await tracker_for(bundle, item).upsert_status_comment(item.tracker_key, markdown, STATUS_MARKER)
        await tracker_for(bundle, item).set_fields(
            item.tracker_key,
            {
                # A board from before S22-21 (`Coût (€)`, `Taille`, `Risque`) receives these values in
                # its French fields: the adapter writes into the one that exists.
                "Cost (€)": round(float(totals.get("cost_eur", 0.0)), 2),
                "Size": item.size or "",
                "Risk": item.risk or "",
                "Run": f"{console}/p/{bundle.slug}/items/{item.id}",
            },
        )
        return {"markdown": markdown}


def outside_the_scope(paths: list[str], allowed_paths: list[str]) -> list[str]:
    """The asked paths the work item's scope does not cover. A work item without allowed paths has no
    declared scope to read: every path is still asked, as before."""
    if not allowed_paths:
        return list(paths)
    return [path for path in paths if not matches_any(path, allowed_paths)]


def _merge_paths(row: HumanRequest, paths: list[str]) -> None:
    """The paths the stage's result asks for that the open request does not hold yet join it."""
    held = list((row.payload or {}).get("paths") or [])
    if missing := [path for path in paths if path not in held]:
        row.payload = {**(row.payload or {}), "paths": [*held, *missing]}


#: The requests whose verdict judges the decisions before them: a person approves or does the step. A pull
#: request's brief (S101-06) goes with either.
JUDGING_REQUESTS = frozenset({HumanRequestKind.APPROVAL.value, HumanRequestKind.TASK.value})


@activity.defn(name="create_human_request")
async def create_human_request(payload: dict[str, Any]) -> dict[str, Any]:
    """Create the human request, post it on the work item and notify; idempotent by transition.

    A `scope_change` asks only for the paths still outside the work item's scope: a path the API granted
    during the run (`scope.auto_grant_max_files`, or a person's approval) is in it already, and a person
    was asked to approve what was granted (#3262). Nothing left to ask: no request, `within_scope`."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        if payload["kind"] == HumanRequestKind.SCOPE_CHANGE.value:
            asked = dict(payload.get("payload") or {})
            missing = outside_the_scope(list(asked.get("paths") or []), list(item.allowed_paths or []))
            if not missing:
                return {"request_id": None, "within_scope": True}
            payload = {**payload, "payload": {**asked, "paths": missing}}
        # The oldest open request of this step and kind, never a failure when there are several (#3262):
        # the API filed one per `request_scope_change` until it merged them, and a work item with two such
        # rows failed this activity at every retry. The oldest, because it stays the same while rows are
        # added (a retried activity answers the same id, ADR 0008) and it is the one a person was told of.
        open_rows = list(
            (
                await session.execute(
                    select(HumanRequest)
                    .where(
                        HumanRequest.work_item_id == item.id,
                        HumanRequest.transition_id == payload.get("transition_id"),
                        HumanRequest.kind == payload["kind"],
                        HumanRequest.decided_at.is_(None),
                    )
                    .order_by(HumanRequest.requested_at.asc(), HumanRequest.id.asc())
                )
            ).scalars()
        )
        if open_rows:
            existing, *duplicates = open_rows
            if payload["kind"] == HumanRequestKind.SCOPE_CHANGE.value:
                for duplicate in duplicates:
                    _merge_paths(existing, list((duplicate.payload or {}).get("paths") or []))
                _merge_paths(existing, list(payload["payload"]["paths"]))
            _supersede(duplicates, existing.id)
            return {"request_id": existing.id, "reused": True}

        sla_hours = int(payload.get("sla_hours") or 24)
        payload = await _with_why_it_is_parked(session, item, payload)
        asked = dict(payload.get("payload") or {})
        if payload["kind"] in JUDGING_REQUESTS:
            # What the steps answered, for the person who approves a pull request (S101-06): read here, in the
            # activity's body, so a history replays with no new command. The tracker's comment, built from
            # `payload`, does not carry it. An approval or a task alike: a human step with a form asks a task
            # (LEARNING-187's `t-approve-pr`, with its form and attestation, carried no brief).
            brief = await change_brief(session, item, payload.get("transition_id"))
            if brief is not None:
                asked[BRIEF_KEY] = brief
        row = new_human_request(
            work_item_id=item.id,
            project_id=bundle.project.id,
            transition_id=payload.get("transition_id"),
            kind=payload["kind"],
            payload=asked,
            sla_hours=sla_hours,
        )
        session.add(row)
        await session.flush()

        # A marked work item's question is the run's content: the tracker gets the link (ADR 0114 §6).
        outward = (
            {"question": WITHHELD, "summary": WITHHELD, "justification": WITHHELD}
            if is_marked(item)
            else payload.get("payload", {})
        )
        console = await console_base(bundle)
        # The work item's own page: the console's home left the person to look for the request.
        page = f"{console}/p/{bundle.slug}/items/{item.id}"
        markdown = render_human_request(payload["kind"], outward, page, item.tracker_key)
        await tracker_for(bundle, item).comment(item.tracker_key, markdown)
        # A courtesy, not the request: the request exists (in the database) and can be read (comment, console,
        # API) without it. A row of the project's outbox is written beside it; nothing is sent from here.
        # `notified` goes in the event and in the return value: a silence shows instead of being guessed.
        notified = await tell_project(
            session,
            bundle,
            notice_events.DECISION_NEEDED,
            row.id,
            title=f"Tranibor — {payload['kind']} on {item.tracker_key}",
            line=item.title,
            path=f"items/{item.id}",
            severity="warning",
            item=item,
            request_id=row.id,
        )
        # The person it is addressed to is told in person (ADR 0246): a row of the outbox written beside the
        # request, in a savepoint, never sent from here. Its failure never reaches the act.
        await personal_notices.tell_the_step(session, item=item, row=row)
        await persist_event(
            session,
            EventType.WORKITEM_HUMAN_REQUESTED,
            project_id=bundle.project.id,
            work_item_id=item.id,
            project_slug=bundle.slug,
            subject=item.tracker_key,
            kind=payload["kind"],
            request_id=row.id,
            notified=notified,
            **_via(bundle),
        )
        return {"request_id": row.id, "reused": False, "notified": notified}


def _supersede(duplicates: list[HumanRequest], kept: str) -> None:
    """The newer open requests of a step the interpreter does not wait for, closed as superseded by the one it
    does. Left open, the console showed the newest by default, and a person's decision on it was dropped as
    stale (`_is_stale`): LEARNING-22 and LEARNING-41 waited on a request nobody was shown (2026-12-19)."""
    now = utcnow()
    for duplicate in duplicates:
        duplicate.decided_at = now
        duplicate.decided_by = "tranibor"
        duplicate.decision = {
            "approved": False,
            "superseded": f"a duplicate of request {kept}, which stays open",
        }


async def _with_why_it_is_parked(session: Any, item: WorkItem, payload: dict[str, Any]) -> dict[str, Any]:
    """The abandon step of a work item a step parked carries that step and why it failed (`parked`), so a
    person reads what happened before choosing between abandoning and sending it back, which replays it
    (LEARNING-53: "Approve the move to Abandoned?" was all the request said after two runs lost to an
    expired key). Any other request is returned as it is. Read here rather than by the interpreter: a
    history is not changed by what an activity reads."""
    if payload["kind"] != HumanRequestKind.APPROVAL.value or not payload.get("transition_id"):
        return payload
    workflow = await work_item_workflow(session, item)
    if not pending_requests.abandons_where_it_is_parked(workflow, item, payload["transition_id"]):
        return payload
    parked = await pending_requests.parked_stage(session, item, workflow)
    if parked is None:
        return payload
    return {**payload, "payload": {**dict(payload.get("payload") or {}), "parked": parked.payload()}}


@activity.defn(name="close_human_request")
async def close_human_request(payload: dict[str, Any]) -> dict[str, Any]:
    """Close the request and keep the reason for a refusal where the next agent reads it: a
    transition that declares `inputs: [human_feedback]` receives it. It used to be lost: the agent
    redid the same work without knowing why it was sent back. An approval erases it: it has served."""
    async with db() as session:
        # Locked: a decision the API is still committing is waited for, never written over (S112-66).
        row = (
            await session.get(HumanRequest, payload["request_id"], with_for_update=True)
            if payload.get("request_id")
            else None
        )
        if row is None:
            return {"closed": False}
        if row.decided_at is None:
            row.decided_at = utcnow()
            row.decided_by = payload.get("decided_by", "the platform")
            row.decision = payload.get("decision", {})
        # Even if the API closed it before the activity ran (the case of an answer), the
        # request leaves its reason or its answer where the next agent reads it.
        await _keep_the_reason(session, row, dict(payload.get("decision") or {}))
        await _judge_the_decisions(session, row, dict(payload.get("decision") or row.decision or {}))
        return {"closed": True}


async def _judge_the_decisions(session: Any, request: HumanRequest, decision: dict[str, Any]) -> None:
    """A human step's verdict on the decisions recorded before it was asked (ADR 0121 §6): sent back
    or rejected, they are overridden; approved or completed, they are not. Only a human step counts —
    an approval or a task on a transition a `human` actor carries. An escalation's approval, an answer
    to a question, a request closed because the work item resumed judge nothing. The first verdict
    after a decision is its verdict: a later one changes nothing (`record_human_verdict`)."""
    if decision.get("superseded") or request.kind not in JUDGING_REQUESTS or not request.transition_id:
        return
    item = await session.get(WorkItem, request.work_item_id)
    if item is None:
        return
    workflow = await work_item_workflow(session, item)
    step = next((t for t in workflow.transitions if t.key == request.transition_id), None)
    if step is None or not isinstance(workflow.actor_of(step), HumanActor):
        return
    await record_human_verdict(session, item.id, request.requested_at, bool(decision.get("approved")))


async def _keep_the_reason(session: Any, request: HumanRequest, decision: dict[str, Any]) -> None:
    item = await session.get(WorkItem, request.work_item_id)
    if item is None:
        return
    documents = dict(item.documents or {})
    answer = str(decision.get("answer") or "").strip()
    if decision.get("kind") == "question" and answer:
        # The answer goes to the agent that resumes (#313), whatever inputs it declares: it
        # settles the question that had stopped it, and used to be lost.
        question = str((request.payload or {}).get("question") or "").strip()
        documents["human_answer"] = f"Question: {question}\n\nAnswer: {answer}" if question else answer
        # Who answered and when (ADR 0223): the agent that resumes reads it with the answer.
        who = str(request.decided_by or "").strip()
        when = request.decided_at.isoformat(timespec="seconds") if request.decided_at else ""
        if who or when:
            documents["human_answer_by"] = f"Answered by {who or 'a person'}" + (
                f" at {when}" if when else ""
            )
        item.documents = documents
        return
    reason = str(decision.get("reason") or "").strip()
    if decision.get("approved"):
        documents.pop("human_feedback", None)
    elif reason:
        documents["human_feedback"] = reason
    else:
        return
    item.documents = documents


@activity.defn(name="notify")
async def notify(payload: dict[str, Any]) -> dict[str, Any]:
    """Best-effort notification (the 24 h reminder of a pending human request, #497).

    The interpreter runs it with `NO_RETRY`: raising here failed the whole WorkItem interpreter,
    which left the work item in `needs_human` with nobody to receive its decision. A reminder is
    a courtesy; the request it reminds of lives on without it."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item: WorkItem | None = None
        # The reminder of a request tells the person it waits for, in person, once (ADR 0246 §1).
        if payload.get("request_id"):
            request = await session.get(HumanRequest, payload["request_id"])
            item = await session.get(WorkItem, request.work_item_id) if request is not None else None
            if request is not None and item is not None and request.decided_at is None:
                await personal_notices.tell_the_step(
                    session, item=item, row=request, kind=personal_notices.HUMAN_STEP_REMINDER
                )
        message = Message.model_validate(payload["message"])
        request_id = str(payload.get("request_id") or "")
        sent = await tell_project(
            session,
            bundle,
            notice_events.DECISION_REMINDER,
            # A history written before ADR 0246 names no request: its title names the work item.
            (request_id or message.title)[:200],
            title=message.title,
            line=message.body,
            path=f"items/{item.id}" if item is not None else "",
            severity="warning",
            item=item,
            request_id=request_id or None,
        )
        return {"notified": sent}


@activity.defn(name="close_out")
async def close_out(payload: dict[str, Any]) -> dict[str, Any]:
    """End of a work item: terminal state mirrored, final comment, lesson written to memory."""
    from .children import notify_parent, parent_of

    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        if item.closed_at is None:
            item.closed_at = utcnow()
        # The interpreter ends outside a terminal state only on a stop: a stop is `cancelled`, whatever the
        # state it ends in says, and it delivered nothing.
        stopped = await _was_stopped(session, item)
        outcome = CANCELLED_OUTCOME if stopped else await _terminal_outcome(session, item)
        if stopped:
            await _end_the_stopped(session, bundle, item)
        item.pending_migration = None
        await record_terminal_outcome(session, item.id, outcome)
        await _close_open_requests(session, item)
        await ended_actions.end_with_the_work_item(session, bundle.project, item, outcome)
        # A child work item (S38-12) tells its parent once it is closed, after the commit below.
        settled = parent_of(item)
        await persist_event(
            session,
            EventType.WORKITEM_CLOSED,
            project_id=bundle.project.id,
            work_item_id=item.id,
            project_slug=bundle.slug,
            subject=item.tracker_key,
            state=item.state,
            cost_usd=float((item.totals or {}).get("cost_usd", 0.0)),
        )
        # A marked work item writes no shared memory: later runs would read it unchecked (ADR 0114 §3).
        if bundle.engine.memory_enabled() and not is_marked(item):
            from tranibor_core import Fact, Provenance

            runs = (await session.execute(select(Run).where(Run.work_item_id == item.id))).scalars().all()
            attempts = max((run.attempt for run in runs), default=1)
            lesson = (
                f"Work item {item.tracker_key} ({item.size or '?'}, risk {item.risk or '?'}) finished in "
                f"{len(runs)} runs, {attempts} attempt(s) at most, "
                f"{float((item.totals or {}).get('cost_usd', 0.0)):.2f} USD."
            )
            # A courtesy, as for a finding: the lesson must not hold the work item open. In production, on
            # 2026-12-05, the memory's embeddings answered 429 (no credits left at the model provider), the
            # write ended in a `ReadTimeout`, and every `close_out` failed: a stopped work item stayed
            # waiting for its approval and its tracker issue was never closed.
            try:
                await bundle.adapters.memory.write_fact(
                    bundle.slug,
                    Fact(
                        kind="ticket_summary",
                        subject=f"ticket_summary:{item.tracker_key}",
                        content=lesson,
                        external_id=f"workitem:{item.tracker_key}",
                        provenance=Provenance(source="orchestrator", work_item_key=item.tracker_key),
                    ),
                )
            # Deliberately broad: no memory failure may keep a work item from closing.
            except Exception as exc:
                activity.logger.warning(
                    "work item %s closed, its lesson NOT written to memory: %s", item.tracker_key, exc
                )
        # A stopped work item delivered nothing, whatever the state it ended in.
        tracker_closed = not stopped and (
            await _close_delivered_item(session, bundle, item)
            or await _close_already_fixed_item(session, bundle, item)
        )
        state = item.state
    if settled is not None:
        await notify_parent(settled)
    # What waited for it with a start asked starts, once committed (ADR 0308 §2).
    released = await release_waiting(payload["work_item_id"], outcome)
    return {"closed": True, "state": state, "tracker_closed": tracker_closed, **released}


async def release_waiting(work_item_id: str, outcome: str) -> dict[str, Any]:
    """The work items that waited for this closed one with a start asked are started or resumed, as the
    person who asked, once their last blocker is done; one that ended otherwise drops their start and tells
    their responsible person (ADR 0308 §2, `release_dependents`).

    In a transaction of its own, after the close committed: the Temporal side is sent BEFORE it commits, so a
    failure leaves the starts remembered and nothing is half made; a start is idempotent (a deterministic id,
    a duplicate refused), a resume of a running interpreter changes nothing. Never fails the close: a failure
    is logged, and the start stays asked."""
    try:
        async with db() as session:
            item = await load_work_item(session, work_item_id)
            released = await work_item_dependencies.release_dependents(session, item, outcome)
            if not released:
                return {}
            from temporalio.exceptions import WorkflowAlreadyStartedError

            client = activity.client()
            for start in released.starts:
                with contextlib.suppress(WorkflowAlreadyStartedError), organisation_scope(start["org_id"]):
                    await client.start_workflow(
                        "WorkflowInterpreter",
                        start["input"],
                        id=start["id"],
                        task_queue=activity.info().task_queue,
                        memo={ORG_MEMO: start["org_id"]},
                    )
            for resume in released.resumes:
                with organisation_scope(resume["org_id"]):
                    await client.get_workflow_handle(resume["id"]).signal("control", resume["control"])
            return {
                "started": [start["id"] for start in released.starts],
                "resumed": [resume["id"] for resume in released.resumes],
            }
    except Exception as error:  # deliberately broad: nothing that waits may keep a work item from closing
        logger.warning("waiting work items not released", work_item=work_item_id, error=str(error))
        return {"release_failed": str(error)[:300]}


async def _close_open_requests(session: Any, item: WorkItem) -> None:
    """An ended work item waits for nobody: the requests still open are closed as superseded (FON-319).

    The escalation's request outlived the abandon step decided after it: an abandoned work item kept
    an "Approve" on the board that could only answer 409 (its interpreter had completed). Idempotent:
    a replay finds nothing open. A superseded close judges no decision (`_judge_the_decisions`)."""
    await session.execute(
        update(HumanRequest)
        .where(HumanRequest.work_item_id == item.id, HumanRequest.decided_at.is_(None))
        .values(
            decided_at=utcnow(),
            decided_by="the platform",
            decision={"approved": False, "superseded": f"the work item ended in `{item.state}`"},
        )
    )


async def _was_stopped(session: Any, item: WorkItem) -> bool:
    """The work item ends on a stop: it stands outside a terminal state, or a replayed `close_out` (ADR 0008)
    already moved it to its end state, and its last state change says so (`STOPPED_REASON`)."""
    state = (await work_item_workflow(session, item)).states.get(item.state)
    if state is None or not state.terminal:
        return True
    last = (
        await session.execute(
            select(Event)
            .where(
                Event.work_item_id == item.id,
                Event.type == EventType.WORKITEM_STATE_CHANGED,
            )
            .order_by(Event.ts.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return last is not None and (last.payload or {}).get("reason") == STOPPED_REASON


#: The reason a stopped work item's move to its end state carries (ADR 0308 §6).
STOPPED_REASON = "stopped"


async def _end_the_stopped(session: Any, bundle: Any, item: WorkItem) -> None:
    """A work item stopped outside a terminal state takes the state a stopped work item ends in (ADR 0308 §6):
    its workflow's abandon state, else its first terminal state of outcome `cancelled`. Before, it kept the
    step it stopped in, and the board read a stopped work item as one still to do. A workflow that declares
    neither keeps the state; the API reads the closed work item as stopped. Mirrored as `mirror_state`
    mirrors a state, on the tracker and on the timeline. Idempotent: replayed, the work item is already
    there."""
    ended = WorkflowEngine(await work_item_workflow(session, item)).stopped_state()
    if ended is None or ended == item.state:
        return
    await _move_to(session, bundle, item, ended, STOPPED_REASON)


async def _terminal_outcome(session: Any, item: WorkItem) -> str:
    """How the work item ended, for its decisions (ADR 0121 §6): its terminal state's outcome, or
    `cancelled` when it was stopped outside a terminal state."""
    state = (await work_item_workflow(session, item)).states.get(item.state)
    if state is not None and state.terminal:
        return str(state.outcome)
    return CANCELLED_OUTCOME


async def _close_delivered_item(session: Any, bundle: Any, item: WorkItem) -> bool:
    """A delivered work item closes its tracker issue, with a comment naming its release (S22-28).

    Nothing ever closed the issue: `close_out` mirrored the terminal state (the *Done* column) and
    stopped there, and the pull request only says "Work item: ..." since a merge is not a delivery.
    Delivered means a terminal state other than the abandon state, reached by a work item that a
    release train deployed (`deployed_release`, set by `finish_release`, until ADR 0302 removed it) or that
    an action of its workflow took to production. A workflow that ends at its merge (S58-29) has nothing
    left to do either: its issue is closed as merged. The tracker is a courtesy
    here: a failure is logged and never fails the end of the work item."""
    workflow = await work_item_workflow(session, item)
    state = workflow.states.get(item.state)
    defaults = workflow.defaults.needs_human if workflow.defaults else None
    abandon = defaults.on_abandon if defaults else None
    if state is None or not state.terminal or item.state == abandon:
        return False
    title = "delivered"
    release_id = (item.documents or {}).get("deployed_release")
    if release_id:
        release = await session.get(Release, str(release_id))
        name = await _release_name(session, release) if release is not None else str(release_id)
        env = f" to `{release.env}`" if release is not None else ""
        how = f"Delivered{env} in release `{name}`"
    elif await _deployed_by_an_action(session, item, workflow):
        how = "Delivered to production"
    elif item.pr_url and _ends_at_its_merge(item, workflow):
        title, how = "done", f"{item.pr_url} is merged"
    else:
        return False
    text = f"{DELIVERED_MARKER}\n### Tranibor — {title}\n{how} and closed as **{state.display}**."
    try:
        await tracker_for(bundle, item).upsert_status_comment(item.tracker_key, text, DELIVERED_MARKER)
        await tracker_for(bundle, item).close_item(item.tracker_key)
    # Deliberately broad: no tracker failure may kill a work item that is already delivered.
    except Exception as exc:
        logger.warning("delivered work item NOT closed in the tracker", key=item.tracker_key, error=str(exc))
        return False
    return True


def _ends_at_its_merge(item: WorkItem, workflow: Any) -> bool:
    """Whether the state the work item ended in is the one its workflow merges into."""
    return any(t.to == item.state and transition_effect(t) == "merge_pr" for t in workflow.transitions)


async def _deployed_by_an_action(session: Any, item: WorkItem, workflow: Any) -> bool:
    """Whether, in this pass, an action of the workflow that leads to production was played to its end."""
    doors = {
        t.key
        for t in workflow.transitions
        if t.action and is_production_state(t.to, workflow.states.get(t.to))
    }
    if not doors:
        return False
    query = select(Action.proposed_by).where(
        Action.work_item_id == item.id, Action.status == ActionStatus.SUCCEEDED.value
    )
    if item.recurred_at is not None:
        query = query.where(Action.created_at >= item.recurred_at)
    return any(
        (proposed_by or {}).get("transition") in doors
        for proposed_by in (await session.execute(query)).scalars()
    )


async def _close_already_fixed_item(session: Any, bundle: Any, item: WorkItem) -> bool:
    """A work item whose fix was already on the default branch closes its tracker issue as completed,
    with a comment citing the measured evidence (S22-47, #539).

    It ended in the target of the workflow's "already fixed" exit — a `system` transition guarded by
    `already_fixed_proven`, which the interpreter takes only on that evidence. The comment cites the
    evidence of the work item's last run, the one the guarantee judged. As for a delivery, the
    tracker is a courtesy: a failure is logged and never fails the end of the work item."""
    workflow = await work_item_workflow(session, item)
    state = workflow.states.get(item.state)
    exits = [
        t
        for t in workflow.transitions
        if t.to == item.state and any(g.name == ALREADY_FIXED_GATE for g in t.gates)
    ]
    if state is None or not state.terminal or not exits:
        return False
    run = (
        (
            await session.execute(
                select(Run)
                .where(Run.work_item_id == item.id, Run.result.is_not(None))
                .order_by(Run.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    evidence = (
        StageResult.model_validate(run.result, context={STORED: True}).evidence if run is not None else None
    )
    tests = (
        f"- tests on the default branch: {evidence.value('tests_run')} run, "
        f"{evidence.value('tests_failed') or 0} failed;\n"
        if evidence is not None
        else ""
    )
    text = (
        f"{ALREADY_FIXED_MARKER}\n### Tranibor — already fixed\n"
        "The implementation changed nothing: the fix is already on the default branch. "
        "Evidence measured by the platform, not reported by the agent:\n"
        "- change: 0 files, 0 lines, no commit, no branch pushed;\n"
        f"{tests}"
        f"- run: `{run.id if run is not None else '?'}`.\n\n"
        f"Closed as **{state.display}**, with no pull request."
    )
    try:
        await tracker_for(bundle, item).upsert_status_comment(item.tracker_key, text, ALREADY_FIXED_MARKER)
        await tracker_for(bundle, item).close_item(item.tracker_key)
    # Deliberately broad: no tracker failure may kill a work item that is already settled.
    except Exception as exc:
        logger.warning(
            "already fixed work item NOT closed in the tracker", key=item.tracker_key, error=str(exc)
        )
        return False
    return True


async def _release_name(session: Any, release: Release) -> str:
    """The tag the promotion set (`R-2026.10.10-1`), else the batch number."""
    revision = (
        await session.execute(
            select(Deployment.revision)
            .where(Deployment.release_id == release.id, Deployment.revision.is_not(None))
            .order_by(Deployment.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    return str(revision) if revision else f"batch {release.batch_no}"


def _poll_may_start(tracker: Any, config: Any, data: Any) -> bool:
    """Whether the poll may open a work item the project does not hold yet (#1112).

    GitHub, GitLab and Jira already search for `agent-ready` and the start rules (S56-03). A server of the
    tracker profile (a plugin's, or the tool itself, ADR 0378) returns its own candidates (ServiceNow: its
    open queue), so the poll asks the item what the webhook asks the event: `agent-ready`, or a start rule
    that holds."""
    from tranibor_adapters.tracker.plugin import ProfileTracker

    if not isinstance(tracker, ProfileTracker):
        return True
    labels = {str(label) for label in data.labels if label}
    if "agent-ready" in labels:
        return True
    item_type = str(data.item_type) if data.item_type else None
    state = str(data.state) if data.state else None
    return any(rule.matches(labels, item_type, state) for rule in config.start_rules)


@activity.defn(name="reconcile_tracker")
async def reconcile_tracker(payload: dict[str, Any]) -> dict[str, Any]:
    """Catch-up for lost webhooks: the `agent-ready` work items nobody saw (S3-06).

    A webhook can get lost: failed delivery, unreachable platform, changed secret. The tracker is
    then the only source of truth: its candidates are read again and what is missing is created.
    The start goes through a deterministic identifier, so a work item already handled never starts
    a second time. An ENDED work item whose ticket the tracker says came back after the end (reopened,
    moved back to work) starts its new pass (C1), once: the pass is claimed in the database, so the
    next pass finds it running.
    """
    from ..train_client import start_workflow_once

    created: list[str] = []
    started: list[str] = []
    reopened: list[str] = []
    skipped: list[str] = []
    async with db() as session:
        bundle = await project_bundle(session, await project_key(session, payload))
        if bundle.project.status in {"archived", "suspended"}:
            # An archived project's loop is stopped, a suspended one starts nothing: should the
            # signal have missed, a pass still takes nothing on.
            return {"skipped": bundle.project.status, "created": [], "started": []}
        if tracker_owns_items(bundle.adapters.tracker):
            candidates = await bundle.adapters.tracker.list_candidates(bundle.config)
        else:
            # No outside: the candidates are the database's work items that have not finished.
            # Without this branch, `list_candidates` returned `[]` and a work item created by the
            # platform (a promoted finding, a request typed in the front end) was never discovered:
            # it stayed in its initial state forever.
            candidates = list(
                (
                    await session.execute(
                        select(WorkItem.tracker_key).where(
                            WorkItem.project_id == bundle.project.id,
                            WorkItem.closed_at.is_(None),
                            WorkItem.paused.is_(False),
                            # Filed with `start: false` and not started since: a person's gesture
                            # starts it (ADR 0201 §7), not the catch-up.
                            or_(WorkItem.start_held.is_(False), WorkItem.temporal_wf_id.is_not(None)),
                            # A trial's work item is the platform's own scaffolding for an agent
                            # trial: its workflow is `AgentTrial`, never an interpreter (#1781).
                            WorkItem.state != TRIAL_STATE,
                        )
                    )
                )
                .scalars()
                .all()
            )
        for key in candidates:
            item = (
                await session.execute(
                    select(WorkItem).where(
                        WorkItem.project_id == bundle.project.id, WorkItem.tracker_key == key
                    )
                )
            ).scalar_one_or_none()
            if item is None:
                data = await bundle.adapters.tracker.fetch_item(key)
                if not _poll_may_start(bundle.adapters.tracker, bundle.config, data):
                    skipped.append(key)
                    continue
                # Born in the workflow its labels or its type designate (ADR 0031).
                item = await new_work_item(
                    session,
                    bundle.project,
                    WorkItemBirth(
                        tracker_key=key,
                        title=data.title,
                        body=data.body,
                        url=data.url,
                        size=str(data.size) if data.size else None,
                        risk=str(data.risk) if data.risk else None,
                        labels=tuple(data.labels),
                        item_type=data.item_type,
                        reporter=data.author,
                        initiated_by=initiator("tracker", "sync"),
                        # Who filed it, its labels, its form's answers (S51-04): `fields.tracker`.
                        tracker=data.fields.get(TRACKER_FIELD),
                    ),
                )
                # Its forge assignee with a proven link is offered it, never given it (ADR 0247 §8).
                assignees = ForgeAssignees.of_item(data)
                if await offer_tracker_assignee(session, bundle.project, item, assignees) is None:
                    await default_responsible.give_by_default(session, bundle.project, item)
                created.append(key)
            elif item.state == TRIAL_STATE:
                # Whatever lists a trial's key (the database, a tracker), no interpreter runs on it.
                skipped.append(key)
                continue
            elif item.closed_at is not None:
                if await _restart_if_back(session, bundle, item):
                    reopened.append(key)
                continue
            state = (await work_item_workflow(session, item)).states.get(item.state)
            if item.paused or item.closed_at is not None or (state is not None and state.terminal):
                continue
            workflow_id = await _interpreter_to_start(bundle, item)
            if workflow_id is None:
                skipped.append(key)
                continue
            with organisation_scope(bundle.project.org_id):
                fresh = await start_workflow_once(
                    "WorkflowInterpreter",
                    workflow_id,
                    {
                        "project_id": bundle.project.id,
                        "project_slug": bundle.slug,
                        "work_item_id": item.id,
                        "tracker_key": key,
                    },
                )
            # Named even when another door started it: the id is this work item's either way.
            if item.temporal_wf_id is None:
                item.temporal_wf_id = workflow_id
            if fresh:
                started.append(key)
        if created or started or reopened:
            await persist_event(
                session,
                EventType.WORKITEM_CREATED,
                project_id=bundle.project.id,
                project_slug=bundle.slug,
                subject=bundle.slug,
                source="reconciliation",
                created=created,
                started=started,
                reopened=reopened,
            )
        idle = await _space_is_idle(session, bundle)
    return {
        "candidates": len(candidates),
        "created": created,
        "started": started,
        "reopened": reopened,
        "skipped": skipped,
        # A space's loop ends after two idle passes in a row (`TrackerReconciliation`, S105-19).
        **({"idle": True} if idle else {}),
        # A trigger fed by a connector may be a mailbox's: the loop then reads the mail too (S112-63).
        **({"mail": True} if any(t.connector for t in bundle.config.triggers) else {}),
    }


async def _interpreter_to_start(bundle: Any, item: WorkItem) -> str | None:
    """The interpreter the catch-up may start for an open work item, None when it may not."""
    from tranibor_api.temporal import interpreter_of

    # Held with no workflow: a person's gesture starts it (ADR 0201 §7), whatever lists it.
    if item.start_held and item.temporal_wf_id is None:
        return None
    stored = item.temporal_wf_id
    workflow_id = await interpreter_of(item, bundle.project, bundle.org_slug)
    if stored and item.temporal_wf_id is None:  # it stored another organisation's name
        return None
    return workflow_id


async def _space_is_idle(session: Any, bundle: Any) -> bool:
    """Whether the project is a member's space with nothing to catch up (S105-19, #3843): no schedule, and
    no open work item. A team project never is: its loop polls its tracker, whatever it holds."""
    if not spaces.is_space(bundle.project) or bundle.config.schedules:
        return False
    open_item = (
        await session.execute(
            select(WorkItem.id)
            .where(WorkItem.project_id == bundle.project.id, WorkItem.closed_at.is_(None))
            .limit(1)
        )
    ).first()
    return open_item is None


async def _restart_if_back(session: Any, bundle: Any, item: WorkItem) -> bool:
    """An ended work item among the candidates: its ticket is read again, and if it came back after the
    end (`came_back_since`), the pass is claimed and its interpreter started on the same id (C1)."""
    from ..train_client import restart_interpreter

    try:
        data = await bundle.adapters.tracker.fetch_item(item.tracker_key)
    # Deliberately broad: a ticket the tracker cannot answer for must not stop the catch-up of the others.
    except Exception as exc:
        logger.warning("ended work item's ticket not read again", key=item.tracker_key, error=str(exc)[:300])
        return False
    if not came_back_since(item, data, await work_item_workflow(session, item)):
        return False
    recurrence = await reopen_work_item(
        session, bundle.project, item, door="tracker:sync", reason="the tracker says the ticket came back"
    )
    if recurrence is None:
        return False
    from tranibor_api.temporal import interpreter_of

    workflow_id = await interpreter_of(item, bundle.project, bundle.org_slug)
    with organisation_scope(bundle.project.org_id):
        await restart_interpreter(workflow_id, restart_payload(bundle.project, item))
    item.temporal_wf_id = workflow_id
    return True
