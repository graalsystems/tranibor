# SPDX-License-Identifier: Apache-2.0
"""A run's gateway key: reserved, minted for the run's Secret, released however the run ends (#523).

- `prepare_stage` decides the budget and reserves the key's cap (`reserve_key`): a `gateway_keys`
  row named `reserved:<run_id>`, counted by `open_reservations` like a key, so that no other run
  takes that money before the key exists.
- `start_run` mints the key (`mint_run_key`) and hands it to the executor, which puts it in the
  run's Secret next to the run token; the runner reads it from `TRANIBOR_RUN_GATEWAY_KEY`. The
  reservation row becomes the key's row. The key itself is never written to `runs.stage_input`
  and never travels in a Temporal payload.
- `release_run_key` revokes it, closes the reservation and scrubs any copy left on the row (a
  run prepared before #523), and revokes the forge token minted for the run, if any
  (`release_run_git_token`, #1289).
  `collect_spend` calls it at the end of every run that gets there; `cancel_run` and a dying
  interpreter (`record_workflow_failure`) get there too.

A run placed on its work owner's own subscription has none of this (ADR 0264 §3, S89-19):
`prepare_stage` reserves nothing, `start_run` mints nothing, and `release_run_key` finds nothing
to revoke or close.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, NamedTuple

import structlog
from sqlalchemy import func, select
from tranibor_adapters.base import llm_guard_plan
from tranibor_adapters.errors import ConfigurationError
from tranibor_api.db.models import GatewayKeyRow, Run, RunEvent
from tranibor_api.services.data_class_check import run_refusal
from tranibor_contracts import Budget, StageInput
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.llm_guardrail import GUARD_METADATA_KEY, GUARD_REDACT, web_tools_metadata
from tranibor_core.permissions import Level, model_refusal
from tranibor_core.run_journal import GIT_TOKEN_MINTED, GIT_TOKEN_REVOKED

from .base import without_secrets

logger = structlog.get_logger("choregos.run_key")

#: What a reservation's `key_id` starts with: no gateway knows it, nothing is revoked there.
RESERVED_PREFIX = "reserved:"


def reservation_id(run_id: str) -> str:
    return f"{RESERVED_PREFIX}{run_id}"


def key_ttl_seconds(max_minutes: int) -> int:
    """How long a run's key lives: its stage budget, plus 30 minutes."""
    return (int(max_minutes) + 30) * 60


#: What a queued run's key must still have beyond its step's budget, or it is minted again.
KEY_MARGIN_MINUTES = 15


def key_outlives_the_step(expires_at: datetime | None, max_minutes: int, now: datetime) -> bool:
    """Whether a key admitted now would still be alive at the end of its step (no expiry: it would)."""
    # The column is naive (UTC) on some databases: compared as UTC, never as local time.
    expiry = aware(expires_at)
    return expiry is None or expiry - now >= timedelta(minutes=int(max_minutes) + KEY_MARGIN_MINUTES)


async def _key_row(session: Any, key_id: str) -> GatewayKeyRow | None:
    row: GatewayKeyRow | None = (
        await session.execute(select(GatewayKeyRow).where(GatewayKeyRow.key_id == key_id))
    ).scalar_one_or_none()
    return row


async def reserve_key(session: Any, bundle: Any, run_id: str, budget: Budget) -> None:
    """Reserves the run's cap before its key exists. Replayable: the row is found by its id."""
    expires_at = utcnow() + timedelta(seconds=key_ttl_seconds(budget.max_minutes))
    row = await _key_row(session, reservation_id(run_id))
    if row is None:
        session.add(
            GatewayKeyRow(
                key_id=reservation_id(run_id),
                run_id=run_id,
                project_id=bundle.project.id,
                budget_usd=budget.usd,
                expires_at=expires_at,
            )
        )
        return
    row.run_id = run_id
    row.budget_usd = budget.usd
    row.expires_at = expires_at
    row.revoked = False


async def mint_key(
    bundle: Any, metadata: dict[str, Any], *, budget_usd: float, ttl_s: int, models: list[str]
) -> Any:
    """Every run key is minted here: at `start_run`, and afresh when a suspended run resumes.

    The project's day budget is also the gateway's, through a team every key of the project joins
    (S27-10): the reservation is the platform's read of it, the team is the hard stop. A resumed
    run's key joins it too, so the continuation counts against the project's day like any run.
    """
    mask, refusal = llm_guard_plan(bundle.policy.sandbox, bundle.adapters.gateway)
    if mask:
        # The gateway's guard masks secrets for this key only (ADR 0084). Key metadata is the
        # platform's: the agent holds the key, never the right to rewrite it.
        if refusal is not None:
            raise ConfigurationError(refusal)
        metadata = {**metadata, GUARD_METADATA_KEY: GUARD_REDACT}
    elif refusal is not None:
        # Masking is on by default and this gateway cannot do it: the run goes on unmasked (S91-07).
        logger.warning("llm_guard_unavailable", project=bundle.slug, reason=refusal)
    # Personal data, by the floors of the organisation and the project (the agent's own are checked by the
    # orchestrator, which knows the agent): the gateway masks or blocks it for this key (ADR 0257 §7).
    from .content_guard import effective_content, with_pii_metadata

    metadata = with_pii_metadata(metadata, effective_content(bundle))
    team_id = None
    if (daily := bundle.engine.daily_budget()) is not None:
        from .provisioning import project_team_id

        team_id = await bundle.adapters.gateway.ensure_team(project_team_id(bundle.project.id), daily)
    return await bundle.adapters.gateway.mint_key(
        metadata, budget_usd=budget_usd, ttl_s=ttl_s, models=models, team_id=team_id
    )


async def model_closed(
    session: Any,
    bundle: Any,
    run: Run,
    *,
    model_name: str,
    provider_model: str | None,
    work_item: str,
    role: str,
) -> str | None:
    """Why this run may not use its model now, or `None`. The catalogue first, read again (a grant may be gone
    since the step was prepared, ADR 0384), then the data the run can reach (ADR 0351, the same check as the
    API's sessions, `off` unless the organisation turned it on). Asked before a run's first key, and before
    the key of a run resumed after a person's answer."""
    return await run_refusal(
        session,
        bundle.project,
        run,
        model_name=model_name,
        provider_model=provider_model,
        work_item=work_item,
        role=role,
    )


async def mint_run_key(session: Any, bundle: Any, run: Run, stage_input: StageInput) -> str:
    """Mints the run's key, for the run's Secret only; the reservation row becomes its row.

    Called by `start_run` only when the run has not started (no executor ref): a retried
    `start_run` mints again, and the executor rewrites the run's Secret with the new key. The first
    attempt's key was committed with its row before the executor was called (#2311): that row is the
    run's (`run.gateway_key_id`) and becomes the new key's, so the run holds one reservation, never two,
    and the first key is revoked at the gateway (best effort: otherwise it dies at its TTL).
    """
    budget = stage_input.budget
    if stage_input.model.provider_name is not None and getattr(bundle, "gateway_url", None) is not None:
        # A model of a provider served through the gateway (ADR 0350): its route is the deployment's, and
        # the key is the gateway's own with `models=[<entry name>]`, like any alias's. A project that moved
        # to a gateway of its own since the stage was prepared holds no such route: nothing is minted.
        raise ConfigurationError(
            f"the model `{stage_input.model.litellm_model}` is served by the provider "
            f"`{stage_input.model.provider_name}` through the deployment's gateway, and this project's "
            "gateway is its own, which holds no route for it"
        )
    # The model gateway answers to the permission rules too (ADR 0257): a `model(...)` rule that forbids the
    # step's model stops the run before a key exists.
    if (
        refusal := model_refusal(
            [Level(level.name, level.rules) for level in stage_input.permissions.rule_levels],
            stage_input.model.litellm_model,
        )
    ) is not None:
        raise ConfigurationError(refusal)
    # And to the catalogue and the data policy, before any key exists.
    if (
        refused := await model_closed(
            session,
            bundle,
            run,
            model_name=stage_input.model.litellm_model,
            provider_model=stage_input.model.provider_model,
            work_item=stage_input.work_item.key,
            role=stage_input.transition.role,
        )
    ) is not None:
        raise ConfigurationError(refused)
    key = await mint_key(
        bundle,
        {
            "project": bundle.slug,
            "work_item": stage_input.work_item.key,
            "run_id": run.id,
            "transition": stage_input.transition.id,
            "role": stage_input.transition.role,
            "attempt": stage_input.attempt,
            "backend": stage_input.agent.backend,
            # The gateway refuses the provider's own web tools when the run's policy denies the built-in
            # ones (#786): the runner's setting alone does not hold a model call that names one.
            **web_tools_metadata(stage_input.permissions.builtin_web_tools),
        },
        budget_usd=budget.usd,
        ttl_s=key_ttl_seconds(budget.max_minutes),
        models=[stage_input.model.litellm_model],
    )
    # The key id can be deterministic (the direct gateway's): a row may already carry it.
    row = await _key_row(session, key.key_id) or await _key_row(session, reservation_id(run.id))
    if row is None and run.gateway_key_id:
        # A retried start: the first attempt's key and its row were committed before the executor failed.
        row = await _key_row(session, run.gateway_key_id)
        if row is not None and row.key_id != key.key_id and not row.key_id.startswith(RESERVED_PREFIX):
            await revoke(bundle, row.key_id)
    if row is None:
        session.add(
            GatewayKeyRow(
                key_id=key.key_id,
                run_id=run.id,
                project_id=bundle.project.id,
                budget_usd=budget.usd,
                expires_at=key.expires_at,
            )
        )
    else:
        row.key_id = key.key_id
        row.run_id = run.id
        row.budget_usd = budget.usd
        row.expires_at = key.expires_at
        row.revoked = False
    run.gateway_key_id = key.key_id
    return str(key.key)


class QueuedRunKey(NamedTuple):
    """A queued run's new key, minted but not yet the run's: `row` still holds the old one."""

    key: Any
    row: GatewayKeyRow


async def renew_queued_run_key(session: Any, bundle: Any, run: Run) -> QueuedRunKey | None:
    """A fresh key for a run still in the queue, or `None` while the one in its Secret outlives the step.

    The key is minted at `start_run` for the step's budget plus 30 minutes (`key_ttl_seconds`), and its
    countdown runs DURING the wait, as the run token's did (bench of 2026-09-24). A run admitted after it
    started its first model call with a dead key: the gateway answered 401 `expired_key`, and the agent
    "produced neither text nor a tool call" (production, 2026-12-18: a report queued 90 minutes behind
    sandboxes waiting for answers). `await_run` asks here at every poll of a queued run; once the key
    would die before the step could end, a new one is minted. It is NOT the run's yet: the executor writes
    it into the Secret first, and only then does `adopt_queued_run_key` move the row and revoke the old
    key. Revoking first left a Secret the executor failed to rewrite with a revoked key, the very 401 this
    prevents. A run with no key of its own (a job, a remote agent, a person's runner, a lent subscription)
    has nothing to renew."""
    key_id = run.gateway_key_id
    if not key_id or key_id.startswith(RESERVED_PREFIX) or not run.stage_input:
        return None
    row = await _key_row(session, key_id)
    if row is None or row.revoked:
        return None
    stage_input = StageInput.model_validate(run.stage_input)
    if key_outlives_the_step(row.expires_at, stage_input.budget.max_minutes, utcnow()):
        return None
    key = await mint_key(
        bundle,
        {
            "project": bundle.slug,
            "work_item": stage_input.work_item.key,
            "run_id": run.id,
            "transition": stage_input.transition.id,
            "role": stage_input.transition.role,
            "attempt": stage_input.attempt,
            "backend": stage_input.agent.backend,
        },
        budget_usd=float(row.budget_usd),
        ttl_s=key_ttl_seconds(stage_input.budget.max_minutes),
        models=[stage_input.model.litellm_model],
    )
    return QueuedRunKey(key, row)


async def adopt_queued_run_key(bundle: Any, run: Run, queued: QueuedRunKey) -> None:
    """The new key is in the run's Secret: the row follows it (one reservation, never two), and the old
    key is revoked."""
    old = queued.row.key_id
    queued.row.key_id = queued.key.key_id
    queued.row.expires_at = queued.key.expires_at
    queued.row.revoked = False
    run.gateway_key_id = queued.key.key_id
    if old != queued.key.key_id:
        await revoke(bundle, old)


def record_step_key(session: Any, bundle: Any, run: Run, key: Any) -> None:
    """The row of a key minted for a step that runs in the orchestrator (a decision, ADR 0121): no
    reservation came before it, and `release_run_key` revokes it like a run's."""
    session.add(
        GatewayKeyRow(
            key_id=key.key_id,
            run_id=run.id,
            project_id=bundle.project.id,
            budget_usd=key.budget_usd,
            expires_at=key.expires_at,
        )
    )
    run.gateway_key_id = key.key_id


async def revoke(bundle: Any, key_id: str) -> bool:
    """Revokes a key at the gateway; a failure is logged, not fatal (#519).

    A gateway that cannot revoke must not undo what the caller already did, nor kill the stage.
    The key still dies at its TTL (stage budget + 30 min), and its row stays `revoked = false`,
    which says the truth.
    """
    try:
        await bundle.adapters.gateway.revoke(key_id)
    except Exception as error:  # a cleanup, never a reason to fail the stage
        logger.warning("gateway key not revoked", key_id=key_id, error=str(error)[:300])
        return False
    return True


async def release_run_key(session: Any, bundle: Any, run: Run, *, spend_usd: float | None = None) -> None:
    """The run is over: its key is revoked, its reservation closed, no copy left on its row.

    Idempotent: a key already revoked is not revoked again. Never raises on a gateway error.
    """
    if run.gateway_key_id and not run.gateway_key_id.startswith(RESERVED_PREFIX):
        key_row = await _key_row(session, run.gateway_key_id)
        if key_row is None or not key_row.revoked:
            revoked = await revoke(bundle, run.gateway_key_id)
            if key_row is not None:
                key_row.revoked = revoked
        if key_row is not None and spend_usd is not None:
            key_row.spend_usd = spend_usd
    # A reservation whose key was never minted (the run never started) frees its cap now.
    reservation = await _key_row(session, reservation_id(run.id))
    if reservation is not None:
        reservation.revoked = True
    # A run prepared before #523 kept its key on the row: it leaves with the run.
    if run.stage_input and run.stage_input.get("gateway_key") is not None:
        run.stage_input = without_secrets(run.stage_input, keep_gateway_key=False)
    # Its forge token too, where the platform minted one it can revoke (a GitLab run's, #1289).
    await release_run_git_token(session, bundle, run)


# ───────────────────────── the run's forge token (#1289) ─────────────────────────
#
# The API mints a GitLab run's token on the project's GitLab `scm` connector, names it after the run and
# journals `credential.git_token_minted` (`tranibor_api.services.gitlab_run_token`). It lived until GitLab
# expired it the next day. `release_run_key` — the end of every run: collected, cancelled, abandoned — calls
# `release_run_git_token`, which asks the project's SCM adapter to delete the tokens named after the run and
# journals `credential.git_token_revoked`. Idempotent (ADR 0008): a run whose revocation is journaled `ok` is
# not asked again, and the adapter deletes only a token still active. A failure is logged and journaled, never
# raised: the run is over whatever the forge answers, and the token still dies at its expiry date.

#: The SCM capability that names a run's token after it and revokes it (the `software-delivery` plugin).
REVOKES = "revoke_run_token"


async def release_run_git_token(session: Any, bundle: Any, run: Run) -> None:
    """Revokes the forge tokens minted for `run`, once. Never raises."""
    lines = (
        (
            await session.execute(
                select(RunEvent).where(
                    RunEvent.run_id == run.id, RunEvent.type.in_((GIT_TOKEN_MINTED, GIT_TOKEN_REVOKED))
                )
            )
        )
        .scalars()
        .all()
    )
    minted = [line for line in lines if line.type == GIT_TOKEN_MINTED]
    if not minted or any(line.type == GIT_TOKEN_REVOKED and line.payload.get("ok") for line in lines):
        return
    repository = str(minted[0].payload.get("repository") or "")
    outcome: dict[str, Any] = {"forge": minted[0].payload.get("forge"), "repository": repository}
    try:
        scm = bundle.adapters.slot("scm")
        if REVOKES not in getattr(scm, "capabilities", frozenset()):
            raise LookupError(f"the project's SCM adapter `{type(scm).__name__}` cannot revoke a run's token")
        outcome |= {"ok": True, "revoked": await scm.revoke_run_token(repository, run.id)}
    except Exception as error:  # a cleanup, never a reason to fail the run's end
        logger.warning("git token not revoked", run_id=run.id, error=str(error)[:300])
        outcome |= {"ok": False, "error": str(error)[:300]}
    await _journal_revocation(session, run.id, outcome)


async def _journal_revocation(session: Any, run_id: str, payload: dict[str, Any]) -> None:
    """The platform's line, numbered below every line already there, as the API numbers its own."""
    lowest = (
        await session.execute(
            select(func.min(RunEvent.seq)).where(RunEvent.run_id == run_id, RunEvent.seq < 0)
        )
    ).scalar()
    session.add(
        RunEvent(
            run_id=run_id, seq=int(lowest or 0) - 1, type=GIT_TOKEN_REVOKED, payload=payload, ts=utcnow()
        )
    )
