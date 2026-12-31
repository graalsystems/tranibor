# SPDX-License-Identifier: Apache-2.0
"""Suspend a run's sandbox while a person answers its agent's question, then resume THAT run
(S35-03, ADR 0016, ADR 0053).

Without this, an answered question costs a second run: the stage replays from scratch, with a
new run, a new sandbox, a new clone, and the cost of everything the agent had already done.
With an executor that announces `suspend` and `resume` (`agent_sandbox`), the sandbox waits —
pod gone, workspace volume kept — and the same run goes on with the answer.

The wait is bounded by the policy's `sandbox.suspend_max_hours`, and the executor hands that
bound to the platform that runs the sandbox (the claim's `shutdownTime`): past it the sandbox
is deleted even if nothing here runs again, and the answer replays the stage as before.

Every activity here is idempotent (ADR 0008): replayed after a success, it does nothing twice.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import activity
from tranibor_api.db.models import GatewayKeyRow, Run
from tranibor_api.security import mint_run_token
from tranibor_core import ExecRef, utcnow
from tranibor_core.llm_guardrail import web_tools_metadata

from ..config import get_settings
from .answer_recap import answer_of, with_the_answer
from .base import db, followed_on_its_queue, load_work_item, project_bundle, without_secrets
from .injection_guard import guard_sources
from .placement import on_a_lent_subscription
from .run_key import key_ttl_seconds, mint_key, model_closed, revoke


def _ref(run: Run, namespace: str) -> ExecRef:
    return ExecRef(
        kind=run.executor_kind or "fake",
        name=run.executor_ref or run.id,
        namespace=namespace,
        run_id=run.id,
    )


def _namespace(slug: str) -> str:
    return str(get_settings().runner_namespace_pattern).format(slug=slug)


def _can_suspend(executor: Any) -> bool:
    return {"suspend", "resume"} <= set(getattr(executor, "capabilities", frozenset()))


@activity.defn(name="suspend_run")
async def suspend_run(payload: dict[str, Any]) -> dict[str, Any]:
    """Suspends the run's sandbox until the policy's bound. `suspended: False` when the
    executor cannot, the policy says 0, or there is nothing left to suspend."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        run = await session.get(Run, payload["run_id"])
        hours = float(bundle.policy.sandbox.suspend_max_hours)
        executor = bundle.adapters.executor
        if run is None or hours <= 0 or not _can_suspend(executor):
            return {"suspended": False, "max_hours": hours}
        until = utcnow() + timedelta(hours=hours)
        # The run keeps the status its result gave it: `RunStatus` has no `suspended`, and the
        # contract is not widened for a state the work item already shows (`needs_human`).
        suspend = getattr(executor, "suspend")  # noqa: B009 - not in the `Executor` protocol
        suspended = bool(await suspend(_ref(run, _namespace(bundle.slug)), until))
        return {"suspended": suspended, "max_hours": hours, "until": until.isoformat()}


@activity.defn(name="release_suspended_run")
async def release_suspended_run(payload: dict[str, Any]) -> dict[str, Any]:
    """The bound passed with no answer: the sandbox is destroyed, the answer will replay the
    stage. Deleting what is already gone is not an error."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        run = await session.get(Run, payload["run_id"])
        if run is None:
            return {"released": False}
        try:
            await bundle.adapters.executor.cancel(_ref(run, _namespace(bundle.slug)))
        except Exception as exc:  # the controller may have deleted it at the same instant
            activity.logger.warning("suspended sandbox not released: %s", exc)
        return {"released": True}


async def _model_refused(session: Any, bundle: Any, run: Run, work_item: str) -> bool:
    """Whether the run's model closed while its sandbox slept: disabled, its grant removed (ADR 0384), or
    refused by the data policy (ADR 0351). The sandbox is then destroyed and the stage replays: preparing or
    starting it meets the same refusal, and the work item waits for a person with the reason. A model the
    project has moved to since is what the replayed stage runs with. A lent subscription has no key of ours
    and its model is not the catalogue's to judge, here as at `start_run`."""
    model = (run.stage_input or {}).get("model") or {}
    if not model.get("litellm_model") or on_a_lent_subscription(run):
        return False
    refused = await model_closed(
        session,
        bundle,
        run,
        model_name=model["litellm_model"],
        provider_model=model.get("provider_model"),
        work_item=work_item,
        role=run.stage_role,
    )
    if refused is None:
        return False
    activity.logger.warning("suspended run %s not resumed: %s", run.id, refused)
    try:
        await bundle.adapters.executor.cancel(_ref(run, _namespace(bundle.slug)))
    except Exception as exc:  # its bound destroys it anyway: never a reason to resume it
        activity.logger.warning("suspended sandbox not released: %s", exc)
    return True


@activity.defn(name="resume_run")
async def resume_run(payload: dict[str, Any]) -> dict[str, Any]:
    """Resumes the suspended run with the answer; `resumed: False` → replay the stage.

    The run is reopened: its result is cleared (the runner reads its input again), the answer is
    put at the head of its prompt, a fresh run token and a fresh gateway key replace the ones
    that expired or were revoked during the wait. The wait may last days, so the model is judged again first,
    as before a run's first key (`_model_refused`). Its spend so far stays on the run; the next
    `collect_spend` adds the continuation to it instead of counting a second run.
    """
    answer_id = str(payload.get("answer_id") or "")
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        run = await session.get(Run, payload["run_id"])
        if run is None or not run.stage_input:
            return {"resumed": False}
        tokens = dict(run.tokens or {})
        if answer_id and tokens.get("resumed_for") == answer_id and run.result is None:
            budget = run.stage_input["budget"]
            return {"resumed": True, "budget": budget, **followed_on_its_queue()}  # replayed activity
        executor = bundle.adapters.executor
        if not _can_suspend(executor):
            return {"resumed": False}
        item = await load_work_item(session, run.work_item_id)
        if await _model_refused(session, bundle, run, item.tracker_key):
            return {"resumed": False}
        # The answer is third-party text like any other the agent reads (ADR 0223): the guard looks
        # at it BEFORE anything is resumed, as it did when the stage started (`block` stops here).
        if answer_of(item.documents or {}):
            await guard_sources(
                bundle,
                item,
                run.id,
                run.stage_role,
                {"document.human_answer": answer_of(item.documents or {})},
            )
        stage_input = dict(run.stage_input)
        budget = dict(stage_input["budget"])
        timeout_minutes = int(budget["max_minutes"]) + 10
        token = mint_run_token(
            run.id,
            project_slug=bundle.slug,
            work_item_key=item.tracker_key,
            ttl_minutes=timeout_minutes + 15,
        )
        until = utcnow() + timedelta(minutes=timeout_minutes)
        spent = float(run.cost_usd or 0.0)
        key = await mint_key(
            bundle,
            {
                "project": bundle.slug,
                "work_item": item.tracker_key,
                "run_id": run.id,
                "transition": run.transition_id,
                "resumed": int(tokens.get("resumed", 0)) + 1,
                **web_tools_metadata(
                    (stage_input.get("permissions") or {}).get("builtin_web_tools", True) is not False
                ),
            },
            budget_usd=max(float(budget["usd"]) - spent, 0.01),
            ttl_s=key_ttl_seconds(int(budget["max_minutes"])),
            models=[run.model] if run.model else [],
        )
        # The fresh key goes to the sandbox's Secret with the fresh token, never to the row (#523).
        resume = getattr(executor, "resume")  # noqa: B009 - not in the `Executor` protocol
        if not await resume(_ref(run, _namespace(bundle.slug)), token, until, gateway_key=key.key):
            await revoke(bundle, key.key_id)  # nothing will use it
            return {"resumed": False}
        session.add(
            GatewayKeyRow(
                key_id=key.key_id,
                run_id=run.id,
                project_id=bundle.project.id,
                budget_usd=max(float(budget["usd"]) - spent, 0.01),
                expires_at=key.expires_at,
            )
        )
        playbook = dict(stage_input.get("playbook") or {})
        if playbook.get("prompt") is not None and answer_of(item.documents or {}):
            playbook["prompt"] = with_the_answer(item.documents or {}, playbook["prompt"])
        stage_input["playbook"] = playbook
        # The runner reads its input again; its fresh token and key went to the sandbox's Secret
        # through `resume`, never here (#519, #523).
        run.stage_input = without_secrets(stage_input, keep_gateway_key=False)
        run.gateway_key_id = key.key_id
        run.result = None
        run.spend_collected = False
        run.ended_at = None
        run.status = "running"
        # It ends again: it gets another `run.finish` entry then, and its journal grows again (ADR 0358).
        run.finish_audited_at = run.compacted_at = run.detail_pruned_at = None
        run.tokens = {**tokens, "resumed": int(tokens.get("resumed", 0)) + 1, "resumed_for": answer_id}
        return {"resumed": True, "budget": budget, **followed_on_its_queue()}
