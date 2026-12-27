# SPDX-License-Identifier: Apache-2.0
"""Local interpreter: the same decision logic, with no Temporal server.

It serves two honest purposes:
- `make demo`: show the full chain on a workstation, with no cluster;
- `choregos dev simulate`: replay a ticket to understand a workflow.

It does **not** have Temporal's guarantees (recovery after a crash, history, durable signals):
in production, `WorkflowInterpreter` is what runs.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from temporalio.exceptions import ApplicationError
from tranibor_contracts import StageResult, StageStatus, Workflow
from tranibor_core import GateOutcome, WorkflowEngine
from tranibor_core.decision_ledger import declares_a_confidence
from tranibor_core.dsl.measured import stage_outputs
from tranibor_core.dsl.when_values import when_values
from tranibor_core.step_effects import EFFECT_ACTIVITY

from .activities import decision as decision_activities
from .activities import findings as finding_activities
from .activities import gates as gate_activities
from .activities import publications as publication_activities
from .activities import stage as stage_activities
from .activities import tracker as tracker_activities
from .activities.agent_places import NO_PLACE_YET, ask_for_a_place
from .activities.interpretation import load_context, work_item_values
from .activities.stand_ins import RUN_ARTIFACTS
from .request_wording import approval_payload

Decider = Callable[[str, str], bool]
StateHook = Callable[[str], Awaitable[None]]


def _activity(name: str) -> Callable[[dict[str, Any]], Awaitable[Any]]:
    """The activity the workers register under `name`: the core's, an extension's (the worker seam: the
    `software-delivery` plugin's `open_pull_request`), or a core stand-in, as the interpreter would reach
    it by name."""
    from .extension_parts import all_activities
    from .queues import activity_name

    found: dict[str, Callable[[dict[str, Any]], Awaitable[Any]]] = {
        str(activity_name(fn)): fn for fn in all_activities()
    }
    if name not in found:
        raise LookupError(f"no worker registers the activity `{name}`: is its extension installed?")
    return found[name]


@dataclass
class Step:
    """A step played by the local interpreter, as it is told."""

    state: str
    transition: str
    kind: str
    outcome: str
    next_state: str
    cost_usd: float = 0.0
    run_id: str | None = None


@dataclass
class LocalRun:
    """The full trace of a simulation."""

    steps: list[Step] = field(default_factory=list)
    final_state: str = ""
    cost_usd: float = 0.0
    stopped_reason: str = ""

    def summary(self) -> str:
        lines = [f"{'#':>2}  {'state':<24} {'transition':<18} {'actor':<8} next"]
        for index, step in enumerate(self.steps, start=1):
            lines.append(
                f"{index:>2}  {step.state:<24} {step.transition:<18} {step.kind:<8} → {step.next_state}"
                + (f"  ({step.cost_usd:.2f} USD)" if step.cost_usd else "")
            )
        lines.append(f"\nfinal state: {self.final_state} · total cost: {self.cost_usd:.2f} USD")
        if self.stopped_reason:
            lines.append(f"stopped: {self.stopped_reason}")
        return "\n".join(lines)


async def run_local(
    project_id: str,
    work_item_id: str,
    *,
    approve: Decider | None = None,
    max_steps: int = 30,
    on_state: StateHook | None = None,
) -> LocalRun:
    """Run a ticket's workflow, calling the real activities."""
    context = await load_context({"project_id": project_id, "work_item_id": work_item_id})
    engine = WorkflowEngine(Workflow.model_validate(context["workflow"]))
    state = context.get("state") or engine.initial_state
    trace = LocalRun()
    attempts: dict[str, int] = {}
    last_outcome: str | None = None
    last_run: str | None = None  # `system` transitions evaluate their gates on this run
    last_outputs: dict[str, Any] | None = None  # what a transition's `when` reads (S48-01)
    last_stage: str | None = None  # the step that answered them (ADR 0331)
    accepted: dict[str, int] = {}  # the versions a step is accepted with, which it publishes (S95-12)
    ledger_run: str | None = None  # whose ledger records wait for the next transition (ADR 0121)
    approve = approve or (lambda _transition, _state: True)

    await tracker_activities.mirror_state(
        {"project_id": project_id, "work_item_id": work_item_id, "state": state, "reason": "started"}
    )
    if on_state is not None:
        await on_state(state)

    for _ in range(max_steps):
        if engine.is_terminal(state):
            break
        values = await _when_values(engine, work_item_id, state, last_stage, last_outputs)
        transition = engine.select_transition(state, last_outcome, values)
        last_outcome = None
        await _note_transition_taken(project_id, ledger_run, transition)
        ledger_run = None
        if transition is None:
            trace.stopped_reason = f"no transition from `{state}` (waiting for an external event)"
            break
        kind = engine.actor_kind(transition)
        key = transition.key
        attempt = attempts.get(key, 0)
        if transition.spawn is not None:
            # Treated as gates, a fan-out would pass without opening a child (S38-12): stop and say so.
            trace.stopped_reason = f"`{key}` opens child work items: the local mode does not run a fan-out"
            break

        if kind in ("agent", "job"):
            decision, cost, run_id, outputs, accepted = await _run_stage(
                project_id, work_item_id, engine, transition, attempt
            )
            attempts[key] = attempt + 1
            last_run = run_id
            last_outputs, last_stage = outputs, key
            trace.cost_usd += cost
            trace.steps.append(
                Step(state, key, kind, decision.reason, decision.next_state, cost_usd=cost, run_id=run_id)
            )
        elif kind == "decision":
            decision, cost, run_id, outputs = await _run_decision(
                project_id, work_item_id, engine, transition, attempt, last_outputs
            )
            attempts[key] = attempt + 1
            last_run = run_id
            # A failed decision keeps the outputs it read, and the step that wrote them.
            last_stage = key if outputs is not last_outputs else last_stage
            last_outputs = outputs
            trace.cost_usd += cost
            trace.steps.append(
                Step(state, key, kind, decision.reason, decision.next_state, cost_usd=cost, run_id=run_id)
            )
        elif kind == "human":
            # The request is really created: a comment on the ticket and a notification.
            human = engine.human_of(transition)
            request = await tracker_activities.create_human_request(
                {
                    "project_id": project_id,
                    "work_item_id": work_item_id,
                    "transition_id": key,
                    "kind": "approval",
                    "payload": approval_payload(engine.wf, transition),
                    "sla_hours": (human.sla_hours if human else 24),
                }
            )
            approved = approve(key, state)
            accepted = await publication_activities.versions_approved(work_item_id, transition)
            await tracker_activities.close_human_request(
                {
                    "request_id": request["request_id"],
                    "decided_by": "simulation",
                    "decision": {"approved": approved, "kind": "approval"},
                }
            )
            decision = engine.after_human(transition, approved, "simulated decision")
            trace.steps.append(Step(state, key, kind, decision.reason, decision.next_state))
        elif kind == "train":
            # A stored version's train (removed by ADR 0302): the interpreter hands the step to a person.
            trace.stopped_reason = f"the release train was removed: `{key}` waits for a person"
            break
        else:
            outcomes = await _gates(project_id, work_item_id, transition, last_run)
            if transition.to.startswith("pr_"):
                await _activity(EFFECT_ACTIVITY["open_pr"])(
                    {"project_id": project_id, "work_item_id": work_item_id}
                )
            decision = engine.after_gates(transition, outcomes, attempt)
            attempts[key] = attempt + 1
            trace.steps.append(Step(state, key, kind, decision.reason, decision.next_state))

        ledger_run = _recorded_run(kind, transition, decision, last_outputs, last_run)
        if decision.next_state == state and not decision.retried:
            trace.stopped_reason = f"blocked on `{state}`: {decision.reason}"
            break
        state = decision.next_state
        await tracker_activities.mirror_state(
            {
                "project_id": project_id,
                "work_item_id": work_item_id,
                "state": state,
                "reason": decision.reason,
            }
        )
        await tracker_activities.update_status_comment(
            {"project_id": project_id, "work_item_id": work_item_id}
        )
        if transition.publish and decision.accepted:
            await _publish_outputs(project_id, work_item_id, engine, transition, last_run, accepted)
        if on_state is not None:
            # Lets the outside world (CI, review, deployment) react to the state reached.
            await on_state(state)

    trace.final_state = state
    if engine.is_terminal(state):
        await tracker_activities.close_out({"project_id": project_id, "work_item_id": work_item_id})
    return trace


async def _publish_outputs(
    project_id: str,
    work_item_id: str,
    engine: WorkflowEngine,
    transition: Any,
    run_id: str | None,
    accepted: dict[str, int],
) -> None:
    """What the accepted step publishes, as the interpreter does (S95-12), without its retries: a failure is
    told on the ticket at the first."""
    for name, publication in transition.publish.items():
        published = {
            "project_id": project_id,
            "work_item_id": work_item_id,
            "run_id": run_id,
            "workflow": engine.wf.metadata.name,
            "workflow_version": engine.wf.metadata.version,
            "transition": transition.key,
            "name": name,
            "version": accepted.get(name),
            "publication": publication.model_dump(mode="json"),
            "key": str(uuid4()),
        }
        try:
            await publication_activities.publish_step_output(published)
        except Exception as error:  # the store, the database: never the step's failure
            await publication_activities.record_output_not_published({**published, "error": str(error)})


def _recorded_run(
    kind: str, transition: Any, decision: Any, outputs: dict[str, Any] | None, run_id: str | None
) -> str | None:
    """The run whose ledger records wait for the next transition, as the interpreter's (ADR 0121)."""
    if kind not in ("agent", "decision") or decision.escalated or decision.next_state != transition.to:
        return None
    return run_id if declares_a_confidence(outputs) else None


async def _note_transition_taken(project_id: str, run_id: str | None, transition: Any) -> None:
    """The state the transition selected after a recorded step leads to, on the step's records."""
    if run_id is not None and transition is not None:
        await decision_activities.note_transition_taken(
            {"project_id": project_id, "run_id": run_id, "transition": transition.to}
        )


async def _prepared_with_a_place(plan: dict[str, Any]) -> dict[str, Any]:
    """`prepare_stage`, once the run has a place under its organisation's limit (ADR 0379), as
    `workflows.places` waits for it: here nothing retries the ask but this loop."""
    prepared = await stage_activities.prepare_stage(plan)
    while prepared.get("waiting"):
        asked: dict[str, Any] = {}
        while not asked:
            try:
                asked = await ask_for_a_place({"run_id": prepared["run_id"]})
            except ApplicationError as no_place:
                if no_place.type != NO_PLACE_YET:
                    raise
                await asyncio.sleep(1)
        if asked.get("ended"):
            return {"run_id": prepared["run_id"], "ended": True}
        prepared = await stage_activities.prepare_stage(plan)
    return prepared


async def _run_stage(
    project_id: str, work_item_id: str, engine: WorkflowEngine, transition: Any, attempt: int
) -> tuple[Any, float, str, dict[str, Any] | None, dict[str, int]]:
    request = engine.run_request(transition)
    assert request, "an agent or a job"
    prepared = await _prepared_with_a_place(
        {
            "project_id": project_id,
            "work_item_id": work_item_id,
            "transition_id": transition.key,
            "from_state": transition.from_,
            "to_state": transition.to,
            "actor": transition.by or "",
            "attempt": attempt + 1,
            "outputs": list(transition.outputs),
            "optional_outputs": list(transition.optional_outputs),
            "inputs": list(transition.inputs),
            "output_types": dict(transition.output_types),
            **request,
        }
    )
    run_id = prepared["run_id"]
    if not prepared.get("ended"):
        await stage_activities.start_run(
            {"project_id": project_id, "work_item_id": work_item_id, "stage_input": prepared["stage_input"]}
        )
    awaited = await stage_activities.await_run(
        {"project_id": project_id, "run_id": run_id, "timeout_minutes": 1, "poll_seconds": 0.05}
    )
    result = StageResult.model_validate(awaited["result"])
    spend = await stage_activities.collect_spend({"project_id": project_id, "run_id": run_id})
    recorded = await stage_activities.record_run_outcome(
        {"project_id": project_id, "run_id": run_id, "result": awaited["result"]}
    )
    await _activity(RUN_ARTIFACTS)({"project_id": project_id, "work_item_id": work_item_id, "run_id": run_id})
    outcomes = await _gates(project_id, work_item_id, transition, run_id)
    await _emit_findings(project_id, work_item_id, run_id, result)
    decision = engine.after_stage(transition, result, attempt + 1, outcomes)
    if result.status is StageStatus.NEEDS_HUMAN:
        await tracker_activities.create_human_request(
            {
                "project_id": project_id,
                "work_item_id": work_item_id,
                "transition_id": transition.key,
                "kind": "question" if result.questions else "approval",
                "payload": {"summary": result.summary},
            }
        )
    return (
        decision,
        float(spend.get("cost_usd", 0.0)),
        run_id,
        stage_outputs(result),  # with what the runner measured on its commits (ADR 0329 §1)
        dict(recorded.get("outputs") or {}),
    )


async def _when_values(
    engine: WorkflowEngine,
    work_item_id: str,
    state: str,
    last_stage: str | None,
    last_outputs: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """What the `when` leaving `state` read, as the interpreter reads them (ADR 0331): the last stage's
    answer, and the work item's values of the names it does not hold."""
    needed = engine.item_values_needed(state, last_stage, last_outputs)
    if not needed:
        return last_outputs
    read = await work_item_values({"work_item_id": work_item_id, "names": needed})
    return when_values(last_outputs, read)


async def _run_decision(
    project_id: str,
    work_item_id: str,
    engine: WorkflowEngine,
    transition: Any,
    attempt: int,
    last_outputs: dict[str, Any] | None,
) -> tuple[Any, float, str, dict[str, Any] | None]:
    """A decision step (ADR 0121), as the interpreter plays it: one activity, its gates, `on_fail`.

    A failed decision keeps the outputs the step read, so that its next attempt is asked the same."""
    actor = engine.decision_of(transition)
    assert actor is not None, "a decision step without its decision actor"
    decided = await decision_activities.decide(
        decision_activities.decision_request(
            project_id=project_id,
            work_item_id=work_item_id,
            transition=transition,
            decision=actor,
            attempt=attempt + 1,
            last_outputs=last_outputs,
        )
    )
    result = StageResult.model_validate(decided["result"])
    outcomes = await _gates(project_id, work_item_id, transition, decided["run_id"])
    decision = engine.after_stage(transition, result, attempt + 1, outcomes)
    outputs = result.outputs.model_dump(mode="json", exclude_none=True) or None
    return (
        decision,
        float(decided.get("cost_usd", 0.0)),
        str(decided["run_id"]),
        outputs if result.status is StageStatus.DONE else last_outputs,
    )


async def _emit_findings(project_id: str, work_item_id: str, run_id: str, result: StageResult) -> None:
    """Trigger the triage of the run's findings.

    The rows are already recorded by `record_run_outcome` (or by the runner during the run); here
    the `FindingsTriage` workflow is simply played, which deduplicates them and creates the linked
    tickets.
    """
    if not result.findings:
        return
    from sqlalchemy import select
    from tranibor_api.db.models import Finding, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        slug = project.slug if project else project_id
        pending = (
            (
                await session.execute(
                    select(Finding).where(Finding.origin_run_id == run_id, Finding.status == "pending")
                )
            )
            .scalars()
            .all()
        )
        finding_ids = [row.id for row in pending]
    for finding_id in finding_ids:
        await finding_activities.triage_finding({"project_slug": slug, "finding_id": finding_id})


async def _gates(
    project_id: str, work_item_id: str, transition: Any, run_id: str | None
) -> list[GateOutcome]:
    if not transition.gates:
        return []
    raw = await gate_activities.evaluate_gates(
        {
            "project_id": project_id,
            "work_item_id": work_item_id,
            "run_id": run_id,
            # As the interpreter does: a bare `outputs_present` checks what the transition declares (#3515).
            "expected_outputs": list(transition.outputs),
            "gates": [{"name": g.name, "params": g.params} for g in transition.gates],
        }
    )
    return [
        GateOutcome(
            name=item["name"],
            passed=item["passed"],
            pending=item["pending"],
            detail=item["detail"],
            annotations=list(item.get("annotations", [])),
        )
        for item in raw
    ]
