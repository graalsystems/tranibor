# SPDX-License-Identifier: Apache-2.0
"""The record of a deployment made by `gitops.sync` (ADR 0302, S58-30): what `getProjectDora` and the memory's
source `deployments` read, which the release train alone used to write (removed by ADR 0302).

One approved action is one deployment, whatever the number of applications it syncs. It is written when
`applications_healthy` rules on it: `succeeded` when every application runs what was approved and is healthy,
`failed` when the guarantee refused it. A deployment nobody waits for (no guarantee on its transition), or
whose wait ended by the transition's `timeout_hours`, is not recorded: nothing said how it went.

A `releases` row carries it, at `batch_no` 0: a train numbers its batches from 1 and reads a release back by
its number, so it never takes one of these for its own."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from tranibor_core.gates import JudgedRequest

#: The batch of a release no train carried.
NO_BATCH = 0
PRODUCTION = "prod"
SUCCEEDED, FAILED = "succeeded", "failed"
MERGE = "merge_pr"


def reference(action_id: str) -> str:
    """What names the deployment of an action in `deployments.cd_ref`: a verdict given again finds it."""
    return f"action:{action_id}"


def environment(workflow: Any, transition_id: str | None) -> str:
    """Where a transition deploys: `prod` when it leads to a production state, else the state's name, as an
    environment is written (`in_staging` is `in-staging`)."""
    from tranibor_contracts.workflow import is_production_state

    transition = next((t for t in workflow.transitions if t.key == transition_id), None)
    if transition is None:
        return PRODUCTION
    if is_production_state(transition.to, workflow.states.get(transition.to)):
        return PRODUCTION
    return str(transition.to).lower().replace("_", "-")[:32]


async def merged_at(session: Any, item: Any, workflow: Any) -> datetime | None:
    """When the work item's change was merged: the last time it took its merge transition, else the forge's
    last word (a pull request a person merged)."""
    from sqlalchemy import select
    from tranibor_api.db.models import Event, ReceivedEvent
    from tranibor_contracts import EventType, wire
    from tranibor_contracts.workflow import transition_effect

    from .names import DeliveryEvent

    merges = {t.to for t in workflow.transitions if transition_effect(t) == MERGE}
    if merges:
        moves = (
            await session.execute(
                select(Event)
                .where(
                    Event.work_item_id == item.id,
                    Event.type.in_(wire.event_type_twins(EventType.WORKITEM_STATE_CHANGED)),
                )
                .order_by(Event.ts.desc())
            )
        ).scalars()
        for move in moves:
            payload = move.payload or {}
            if payload.get("to") in merges:
                return move.ts  # type: ignore[no-any-return]
    received = await session.execute(
        select(ReceivedEvent.received_at)
        .where(
            ReceivedEvent.work_item_id == item.id,
            ReceivedEvent.event_type == str(DeliveryEvent.PR_MERGED),
        )
        .order_by(ReceivedEvent.received_at.desc())
        .limit(1)
    )
    return received.scalar_one_or_none()  # type: ignore[no-any-return]


def _approver(decisions: Any) -> str | None:
    """The last person who approved the action."""
    named = [str(d.get("by")) for d in decisions or [] if d.get("decision") == "approve" and d.get("by")]
    return named[-1][:200] if named else None


def _revision(applications: Sequence[Mapping[str, Any]]) -> str | None:
    """The revision deployed, when the applications share one."""
    found = {str(app.get("asked") or app.get("deployed") or "") for app in applications}
    return (found.pop()[:128] or None) if len(found) == 1 else None


async def record_deployment(judgment: JudgedRequest) -> None:
    """After a verdict of `applications_healthy`: the deployment it rules on, written once per action. A
    verdict read again keeps the row, and corrects it when it changed."""
    from sqlalchemy import select
    from tranibor_api.db.models import Action, Deployment, Release
    from tranibor_core import aware, utcnow
    from tranibor_orchestrator.activities.base import load_work_item, work_item_workflow

    from .gitops_sync import GATE

    facts = judgment.facts or {}
    outcome = next((o for o in judgment.outcomes if o.name == GATE), None)
    if outcome is None or outcome.pending or not facts.get("action_id"):
        return
    session = judgment.request.session
    action = await session.get(Action, facts["action_id"])
    if action is None:
        return
    status = SUCCEEDED if outcome.passed else FAILED
    applications = [dict(app) for app in facts.get("applications") or []]
    item = await load_work_item(session, judgment.request.work_item_id)
    notes = None if outcome.passed else str(outcome.detail or "")[:2000]
    verdict = {"go": outcome.passed, "reason": outcome.detail}
    found = (
        await session.execute(
            select(Deployment, Release)
            .join(Release, Deployment.release_id == Release.id)
            .where(Release.project_id == action.project_id, Deployment.cd_ref == reference(action.id))
        )
    ).first()
    if found is not None:
        deployment, release = found
        if deployment.status != status:
            now = utcnow()
            deployment.status, deployment.ended_at = status, now
            deployment.analysis = {"applications": applications}
            release.status, release.ended_at = ("done" if outcome.passed else FAILED), now
            release.verdict, release.notes = verdict, notes
        return
    workflow = await work_item_workflow(session, item)
    merged = aware(await merged_at(session, item, workflow))
    env = environment(workflow, (action.proposed_by or {}).get("transition"))
    started, ended = aware(facts.get("since")) or utcnow(), utcnow()
    release = Release(
        project_id=action.project_id,
        env=env,
        batch_no=NO_BATCH,
        status="done" if outcome.passed else FAILED,
        items=[
            {
                "work_item_key": item.tracker_key,
                "work_item_id": item.id,
                "sha": _revision(applications) or "",
                "pr_url": item.pr_url,
                "merged_at": merged.isoformat() if merged else None,
            }
        ],
        started_at=started,
        ended_at=ended,
        approved_by=_approver(action.decisions),
        verdict=verdict,
        notes=notes,
    )
    session.add(release)
    await session.flush()
    session.add(
        Deployment(
            release_id=release.id,
            env=env,
            revision=_revision(applications),
            cd_ref=reference(action.id),
            status=status,
            started_at=started,
            ended_at=ended,
            analysis={"applications": applications},
        )
    )
    await session.flush()
