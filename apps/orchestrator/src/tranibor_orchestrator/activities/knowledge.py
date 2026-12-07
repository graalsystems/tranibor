# SPDX-License-Identifier: Apache-2.0
"""Syncing a knowledge source (S33-04, ADR 0051): the activity the `KnowledgeSync` loop runs.

Idempotent (ADR 0008): `sync_source` moves the source's cursor only once its changes are applied,
and applying them twice changes nothing twice. A source removed meanwhile answers `gone`, and the
loop stops.
"""

from __future__ import annotations

from typing import Any

from temporalio import activity
from temporalio.exceptions import ApplicationError


@activity.defn(name="sync_knowledge_source")
async def sync_knowledge_source(payload: dict[str, Any]) -> dict[str, Any]:
    """One pass: sync when the source's row says it is due (S39-19), and answer how long to sleep.

    `not_due` touches nothing: a worker restart or `continue_as_new` does not sync off-schedule.
    """
    from tranibor_api.db.models import KnowledgeSource
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import refresh
    from tranibor_api.knowledge.sync import sync_source

    org, source_id = str(payload["org"]), str(payload["source_id"])
    async with session_scope(orgs=[org]) as session:
        source = await session.get(KnowledgeSource, source_id)
        if source is None:
            return {"status": "gone"}
        decision = refresh.decide_pass(source, refresh.utcnow())
    if not decision.sync:
        return {"status": "not_due", "interval_seconds": decision.sleep_s}

    async def schedule_next() -> int:
        # Written on success and on failure alike, so the console's "next sync" stays true.
        now = refresh.utcnow()
        async with session_scope(orgs=[org]) as session:
            current = await session.get(KnowledgeSource, source_id)
            if current is None:
                return refresh.MIN_SLEEP_S
            current.next_sync_at = refresh.next_sync_after(current, now)
            return refresh.sleep_until(current.next_sync_at, now)

    try:
        result = await sync_source(org, source_id)
    except Exception:
        await schedule_next()
        raise
    if result.get("status") == "gone":
        return result
    return {**result, "interval_seconds": await schedule_next()}


# ------------------------------------------------------------------ distillation in passes (S42-10c)
#
# One activity per step of `tranibor_api.knowledge.distill`: each stores its result by digest, so a
# replayed or retried activity makes no second model call and publishes nothing twice (ADR 0008).


def _knowledge_steps() -> tuple[Any, Any]:
    """The API's distillation and audit steps (S88-09), imported on use. One import for every step that
    shares it (the orchestrator's imports of the API only go down, ADR 0099)."""
    from tranibor_api.knowledge import audit, distill

    return distill, audit


def _distill() -> Any:
    return _knowledge_steps()[0]


def _refused(error: Exception) -> ApplicationError:
    """A refusal is final: retrying a base that is too large or a budget that is spent changes nothing."""
    return ApplicationError(
        str(error), getattr(error, "code", "gateway"), type="DistillationError", non_retryable=True
    )


@activity.defn(name="plan_distillation")
async def plan_distillation(payload: dict[str, Any]) -> dict[str, Any]:
    steps = _distill()
    try:
        done: dict[str, Any] = await steps.step_plan(
            str(payload["org"]),
            str(payload["base_id"]),
            list(payload.get("exclude") or []),
            payload.get("max_usd"),
        )
    except steps.DistillationError as error:
        raise _refused(error) from error
    return done


@activity.defn(name="distill_part")
async def distill_part(payload: dict[str, Any]) -> dict[str, Any]:
    from tranibor_api.knowledge.distill import DistillationError, step_part

    try:
        return await step_part(
            str(payload["org"]),
            str(payload["base_id"]),
            int(payload["index"]),
            str(payload["digest"]),
            list(payload.get("exclude") or []),
            float(payload.get("spent_usd") or 0.0),
        )
    except DistillationError as error:
        raise _refused(error) from error


@activity.defn(name="submit_distillation_batch")
async def submit_distillation_batch(payload: dict[str, Any]) -> dict[str, Any]:
    """Submits the parts nobody has stored as one batch (S4-09, ADR 0190). Idempotent: the batch id is
    kept in the base's record, a retry or a replay finds it and submits nothing."""
    steps = _distill()
    try:
        done: dict[str, Any] = await steps.step_submit_batch(
            str(payload["org"]), str(payload["base_id"]), list(payload.get("exclude") or [])
        )
    except steps.DistillationError as error:
        raise _refused(error) from error
    return done


@activity.defn(name="collect_distillation_batch")
async def collect_distillation_batch(payload: dict[str, Any]) -> dict[str, Any]:
    """One poll of the batch; stores each answer by digest once it has ended (S4-09, ADR 0190)."""
    steps = _distill()
    try:
        done: dict[str, Any] = await steps.step_collect_batch(
            str(payload["org"]), str(payload["base_id"]), list(payload.get("exclude") or [])
        )
    except steps.DistillationError as error:
        raise _refused(error) from error
    return done


@activity.defn(name="reduce_distillation")
async def reduce_distillation(payload: dict[str, Any]) -> dict[str, Any]:
    from tranibor_api.knowledge.distill import DistillationError, step_reduce

    try:
        return await step_reduce(
            str(payload["org"]),
            str(payload["base_id"]),
            [str(d) for d in payload["digests"]],
            list(payload.get("exclude") or []),
            float(payload.get("spent_usd") or 0.0),
        )
    except DistillationError as error:
        raise _refused(error) from error


@activity.defn(name="publish_distillation")
async def publish_distillation(payload: dict[str, Any]) -> dict[str, Any]:
    from tranibor_api.knowledge.distill import DistillationError, step_publish

    try:
        return await step_publish(
            str(payload["org"]),
            str(payload["base_id"]),
            str(payload["digest"]),
            str(payload["requested_by"]),
            list(payload.get("exclude") or []),
            float(payload.get("spent_usd") or 0.0),
            int(payload.get("parts") or 1),
        )
    except DistillationError as error:
        raise _refused(error) from error


@activity.defn(name="fail_distillation")
async def fail_distillation(payload: dict[str, Any]) -> dict[str, Any]:
    from tranibor_api.knowledge.distill import step_fail

    return await step_fail(
        str(payload["org"]),
        str(payload["base_id"]),
        str(payload["code"]),
        str(payload["error"]),
        str(payload["requested_by"]),
        float(payload.get("spent_usd") or 0.0),
    )


# ------------------------------------------------------------------------- the audit (S88-09)
#
# One activity per step of `tranibor_api.knowledge.audit`: each answer is stored by the digest of what
# the judge read, so a retry or a replay makes no second call (ADR 0008, ADR 0246 §6).


def _audit() -> Any:
    return _knowledge_steps()[1]


@activity.defn(name="plan_audit")
async def plan_audit(payload: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = await _audit().step_plan(
        str(payload["org"]), str(payload["base_id"]), payload.get("max_usd")
    )
    return result


@activity.defn(name="submit_audit_batch")
async def submit_audit_batch(payload: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = await _audit().step_submit_batch(str(payload["org"]), str(payload["base_id"]))
    return result


@activity.defn(name="collect_audit_batch")
async def collect_audit_batch(payload: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = await _audit().step_collect_batch(str(payload["org"]), str(payload["base_id"]))
    return result


@activity.defn(name="judge_audit")
async def judge_audit(payload: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = await _audit().step_judge(
        str(payload["org"]),
        str(payload["base_id"]),
        float(payload.get("spent_usd") or 0.0),
        payload.get("max_usd"),
    )
    return result


@activity.defn(name="record_audit")
async def record_audit(payload: dict[str, Any]) -> dict[str, Any]:
    audit = _audit()
    result: dict[str, Any] = await audit.step_record(
        str(payload["org"]),
        str(payload["base_id"]),
        str(payload["requested_by"]),
        dict(payload["run"]),
        str(payload.get("model") or audit.judge_model()),
    )
    return result


@activity.defn(name="fail_audit")
async def fail_audit(payload: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = await _audit().step_fail(
        str(payload["org"]),
        str(payload["base_id"]),
        str(payload["error"]),
        str(payload["code"]),
        str(payload["requested_by"]),
    )
    return result
