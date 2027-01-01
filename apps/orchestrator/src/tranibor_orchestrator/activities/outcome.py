# SPDX-License-Identifier: Apache-2.0
"""The outcome of a step: the spend read at the gateway, the recorded result, the findings kept.

A run on its work owner's own subscription reads no spend: it is booked apart, at 0 and unmeasured
(`_book_subscription`, ADR 0264 §7).

All idempotent by `run_id`: `collect_spend` counts once (`spend_collected`), `record_run_outcome`
does not overwrite a result already set.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import urlsplit

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity
from tranibor_api.db.models import (
    Agent,
    AgentVersion,
    ModelCatalogueRow,
    Project,
    Run,
    RunEvent,
    WorkItem,
)
from tranibor_api.db.models import Finding as FindingRow
from tranibor_api.services import (
    DecidedBy,
    declared_by_the_run,
    end_run_requests,
    lent_subscriptions,
    outputs_to_store,
    persist_event,
    record_cost,
    record_decisions,
    store_outputs,
)
from tranibor_api.services.artifacts import record_diff, record_inline_outputs
from tranibor_api.services.budget_alerts import unsent_month_alerts
from tranibor_api.services.budgets import ticket_budget, ticket_spent
from tranibor_api.services.finding_types import workflow_of
from tranibor_api.services.model_catalogue import listed_cost, price_from, priced_spend
from tranibor_api.services.receipts import produced_files
from tranibor_contracts import CHANGE_REQUEST, EventType, StageInput, StageResult, StageStatus
from tranibor_contracts.enums import RunCredential
from tranibor_contracts.open_lists import STORED
from tranibor_core import Spend, elapsed_seconds, notice_events, utcnow
from tranibor_core.decision_ledger import declared_confidences
from tranibor_core.domain import REPOSITORIES_DOCUMENT, DiffSummary
from tranibor_core.finding_types import refusal
from tranibor_core.lent_choice import ORGANISATION
from tranibor_core.placement import PLATFORM, SUBSCRIPTION_KIND, provider_of
from tranibor_core.provider_routes import is_under_route_prefix
from tranibor_core.run_stop import stopped_by_a_person
from tranibor_core.subscription_usage import MODEL_USAGE_EVENT, requests_used, tokens_used
from tranibor_core.temporal_connection import organisation_scope
from tranibor_core.unified_diff import unified_diff

from ..config import get_settings
from ..train_client import signal_findings
from .base import console_base, db, load_work_item, project_bundle, tell_organisation, work_item_workflow
from .placement import JOB_BACKEND, falls_back_after_an_unclaimed_offer
from .remote import declared_cost_usd
from .repositories import adopt
from .run_key import release_run_key

logger = structlog.get_logger("choregos.outcome")
#: An agent's declared confidence in the decision ledger (ADR 0121 §6).
AGENT_SOURCE = "agent"


async def _tell_of_agent_alerts(session: Any, bundle: Any) -> None:
    """The monthly alerts of the organisation's agents (50, 80, 100 %) that were not announced yet. One notice
    each, to the organisation's own destinations and never a project's (ADR 0294 §3); `notified_at` says one
    was queued. With no destination the alert is in the inbox, and the notice recorded `unrouted`."""
    base = await console_base(bundle)
    for alert in await unsent_month_alerts(session, bundle.project.org_id):
        full = alert.threshold >= 100
        if await tell_organisation(
            session,
            bundle.project.org_id,
            notice_events.AGENT_BUDGET,
            alert.id,
            title=(
                f"Agent {alert.subject}: monthly budget {alert.threshold} % "
                f"({alert.spent_usd:.2f} / {alert.budget_usd:.2f} $)"
            ),
            line=(
                "The agent is suspended: its new runs are refused until it is resumed."
                if full
                else "Nothing is stopped yet."
            ),
            url=f"{base}/agents/{alert.subject}",
            severity="error" if full else "warning",
        ):
            alert.notified_at = utcnow()


#: The `reason` of the `tranibor.cost.alert` event of a paid provider-route model counted at nothing (#3593).
ZERO_SPEND_REASON = "provider_zero_spend"


async def _tell_of_zero_spend(session: Any, bundle: Any, item: Any, run: Run, read: Spend) -> None:
    """A model served through a provider route, with tokens in the gateway's logs and no cost, whose catalogue
    price is not zero: the gateway has no price for it and the provider sent none, so the run key's budget is
    not consumed (ADR 0350). Says so; never fails the run.

    `read` is what the gateway logged, before any override. Silent for another model (an alias may rightly
    cost 0), for a model declared free or unpriced, and for usage too small to show at six decimals.
    Once per run segment: it is written in the transaction that claims the spend."""
    model = run.model or ""
    if not is_under_route_prefix(model) or read.cost_usd or not (read.tokens_in or read.tokens_out):
        return
    try:
        async with session.begin_nested():
            row = (
                await session.execute(
                    select(ModelCatalogueRow).where(
                        ModelCatalogueRow.org_id == bundle.project.org_id,
                        ModelCatalogueRow.model_name == model,
                    )
                )
            ).scalar_one_or_none()
            if row is None or (row.gateway_facts or {}).get("free") is True:
                return
            price = price_from(row, None)
            expected = (
                read.tokens_in * (price.input_per_1k or 0.0) + read.tokens_out * (price.output_per_1k or 0.0)
            ) / 1000
            if expected < 0.000001:
                return
            logger.warning(
                "run.provider_zero_spend",
                project=bundle.slug,
                run_id=run.id,
                model=model,
                tokens_in=read.tokens_in,
                tokens_out=read.tokens_out,
            )
            await persist_event(
                session,
                EventType.COST_ALERT,
                project_id=bundle.project.id,
                work_item_id=item.id,
                project_slug=bundle.slug,
                subject=item.tracker_key,
                reason=ZERO_SPEND_REASON,
                run_id=run.id,
                model=model,
                tokens_in=read.tokens_in,
                tokens_out=read.tokens_out,
                expected_usd=round(expected, 6),
            )
        base = await console_base(bundle)
        await tell_organisation(
            session,
            bundle.project.org_id,
            notice_events.MODEL_ZERO_SPEND,
            run.id,
            title=f"Model {model}: calls counted at no cost",
            line=(
                f"{read.tokens_in} tokens in and {read.tokens_out} out, about {expected:.6f} $ at the "
                "catalogue price, counted 0: the run key's budget does not hold this model."
            ),
            url=f"{base}/p/{bundle.slug}/runs/{run.id}",
            severity="error",
        )
    except Exception as error:  # an alert, never a reason to fail the run or lose its spend
        logger.warning("run.zero_spend_check_failed", run_id=run.id, error=str(error)[:300])


@activity.defn(name="collect_spend")
async def collect_spend(payload: dict[str, Any]) -> dict[str, Any]:
    """Read the spend at the gateway (the cost's source of truth), book it in the ledger, revoke the key."""
    settings = get_settings()
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        run = await session.get(Run, payload["run_id"])
        if run is None:
            return Spend().model_dump(mode="json")
        return await book_spend(session, bundle, run, settings)


async def book_spend(session: Any, bundle: Any, run: Run, settings: Any) -> dict[str, Any]:
    """`collect_spend` in an open session: a decision step (ADR 0121) books its spend before its
    key is revoked, in the activity that minted it. Counted once (`spend_collected`)."""
    if run.spend_collected or not await _claim_the_spend(session, run):
        booked = {**(run.tokens or {}), **await ticket_view(session, bundle, run.work_item_id)}
        return {**booked, **await _on_its_subscription(session, bundle, run)}
    if run.credential == RunCredential.SUBSCRIPTION.value:
        return await _book_subscription(session, bundle, run, settings)
    spend, estimated = Spend(), False
    measured = "spend_readback" in getattr(bundle.adapters.gateway, "capabilities", {"spend_readback"})
    gateway = bundle.adapters.gateway
    if run.gateway_key_id:
        spend, estimated = await _read_back(session, gateway, run, settings, measured=measured)
    read = spend if measured and not estimated else Spend()  # what the gateway logged, or nothing
    # The organisation's price override (ADR 0060) replaces the gateway's figure when tokens are
    # known; a gateway that cannot read a spend back leaves the line `unmeasured`.
    spend, pricing = await priced_spend(
        session, bundle.project.org_id, [run.model or "", *spend.models_used], spend, measured=measured
    )
    # A remote agent reports no cost (ADR 0062): what its registry entry DECLARES is booked,
    # as `external`, apart from the model spend.
    remote = StageInput.model_validate(run.stage_input).remote if run.stage_input else None
    if remote is not None:
        wall = elapsed_seconds(run.started_at, run.ended_at or utcnow())
        spend = Spend(cost_usd=declared_cost_usd(StageInput.model_validate(run.stage_input), wall))
    # The round trips (S57-01, ADR 0122): the model calls the gateway's spend logs counted for
    # this segment's key. Unknown, not zero, when the gateway cannot read a spend back, and for a
    # remote agent, whose model calls the platform never sees.
    requests = spend.requests if measured and remote is None and not estimated else None
    item = await load_work_item(session, run.work_item_id)
    if remote is None:
        await _tell_of_zero_spend(session, bundle, item, run, read)
    segment = {
        "tokens_in": spend.tokens_in,
        "tokens_out": spend.tokens_out,
        "tokens_cached": spend.tokens_cached,
        "tokens_cache_write": spend.tokens_cache_write,
        "tokens_cache_write_1h": spend.tokens_cache_write_1h,
        "cost_usd": spend.cost_usd,
        "cost_eur": round(spend.cost_usd * settings.fx_usd_eur, 6),
    }
    # A run resumed after a person's answer (S35-03) is ONE run in two segments: what it
    # spent before the question stays on it, the continuation is added, and the work item
    # does not count a second run.
    resumed = dict(run.tokens or {}) if (run.tokens or {}).get("resumed") else {}
    of_the_run: dict[str, Any] = dict(resumed)
    for name in ("tokens_in", "tokens_out", "tokens_cached", "tokens_cache_write", "tokens_cache_write_1h"):
        of_the_run[name] = int(resumed.get(name, 0)) + int(segment[name])
    for name in ("cost_usd", "cost_eur"):
        of_the_run[name] = round(float(resumed.get(name, 0.0)) + float(segment[name]), 6)
    # A segment whose calls are unknown, this one or the one before the question (booked before
    # S57-01), leaves the run's count unknown: a partial count would read as fewer round trips.
    earlier = resumed.get("requests") if resumed else 0
    if requests is None or earlier is None:
        of_the_run.pop("requests", None)
    else:
        of_the_run["requests"] = int(earlier) + requests
    of_the_run["runs"] = 1
    of_the_run.update(pricing)
    if estimated:
        of_the_run["estimated"] = True
    run.tokens = of_the_run
    run.cost_usd = float(of_the_run["cost_usd"])
    run.spend_collected = True
    run.ended_at = run.ended_at or utcnow()
    await record_cost(
        session,
        project_id=bundle.project.id,
        work_item_id=item.id,
        run_id=run.id,
        provider=(
            (urlsplit(remote.endpoint).hostname or "")
            if remote is not None
            else (spend.models_used[0].split("/")[0] if spend.models_used else "")
        ),
        model=(run.model or "") + (" (unmeasured)" if remote is not None and spend.cost_usd == 0 else ""),
        kind="external" if remote is not None else "model",
        backend=run.backend,
        stage_role=run.stage_role,
        size=item.size,
        tokens_in=spend.tokens_in,
        tokens_out=spend.tokens_out,
        tokens_cached=spend.tokens_cached,
        tokens_cache_write=spend.tokens_cache_write,
        tokens_cache_write_1h=spend.tokens_cache_write_1h,
        cost_usd=spend.cost_usd,
        fx_rate=settings.fx_usd_eur,
    )
    totals = dict(item.totals or {})
    # The work item counts its model calls only while every run of it told them: one booked
    # before S57-01, or whose calls are unknown, leaves the work item's count unknown for good.
    if requests is not None and ("requests" in totals or not int(totals.get("runs", 0))):
        totals["requests"] = int(totals.get("requests", 0)) + requests
    else:
        totals.pop("requests", None)
    for field in ("tokens_in", "tokens_out", "tokens_cached", "tokens_cache_write", "tokens_cache_write_1h"):
        totals[field] = int(totals.get(field, 0)) + int(segment[field])
    totals["cost_usd"] = round(float(totals.get("cost_usd", 0.0)) + spend.cost_usd, 6)
    totals["cost_eur"] = round(float(totals.get("cost_eur", 0.0)) + segment["cost_eur"], 6)
    totals["runs"] = int(totals.get("runs", 0)) + (0 if resumed else 1)
    totals["duration_s"] = float(totals.get("duration_s", 0.0)) + elapsed_seconds(
        run.started_at, run.ended_at
    )
    item.totals = totals

    # The run is over: its key is revoked and no copy of it stays on the row (#519, #523).
    await release_run_key(session, bundle, run, spend_usd=spend.cost_usd)
    await session.flush()
    await _tell_of_agent_alerts(session, bundle)
    # What the ticket has cost, read from the ledger — this run's line included, tool calls
    # too (S27-03): the interpreter's counter is this, not a sum it keeps in memory.
    return {
        **run.tokens,
        **await ticket_view(session, bundle, item.id),
        **await _on_its_subscription(session, bundle, run),
    }


async def _read_back(
    session: Any, gateway: Any, run: Run, settings: Any, *, measured: bool
) -> tuple[Spend, bool]:
    """The spend of the run's key, once the gateway has written it, and whether it is an estimate (#3069).

    LiteLLM writes its spend logs in batches, a little after the calls (ADR 0289): read right after the pod
    ended, a run's key answered nothing and the run was booked at zero tokens. When the runner counted the
    run's tokens (`MODEL_USAGE_EVENT`, one line per turn of the agent), the key's spend is read again every
    `run_spend_readback_step_s` until it shows tokens and at least one request per counted turn, or
    `run_spend_readback_timeout_s` is out; then the runner's own count is booked, priced at the gateway's
    listed prices, and the run's tokens say `estimated`. A run its runner counted nothing for is read once, as
    before: nothing says it made a call to wait for."""
    spend = await gateway.spend(run.gateway_key_id)
    lines = await _usage_lines(session, run)
    counted = tokens_used(lines)
    if not measured or counted is None or not (counted["tokens_in"] or counted["tokens_out"]):
        return spend, False

    def written(read: Spend) -> bool:
        return bool(read.tokens_in or read.tokens_out) and read.requests >= len(lines)

    step = max(settings.run_spend_readback_step_s, 0.01)
    deadline = time.monotonic() + settings.run_spend_readback_timeout_s
    while not written(spend) and time.monotonic() < deadline:
        await asyncio.sleep(min(step, max(deadline - time.monotonic(), 0.0)))
        spend = await gateway.spend(run.gateway_key_id)
    if written(spend):
        return spend, False
    estimate = Spend(
        tokens_in=counted["tokens_in"],
        tokens_out=counted["tokens_out"],
        tokens_cached=counted["tokens_cached"],
        tokens_cache_write=counted["tokens_cache_write"],
        models_used=list(spend.models_used),
    )
    estimate.cost_usd = await listed_cost(gateway, run.model or "", estimate)
    logger.warning(
        "run.spend_estimated",
        run_id=run.id,
        tokens_in=estimate.tokens_in,
        tokens_out=estimate.tokens_out,
        gateway_tokens_in=spend.tokens_in,
        waited_s=settings.run_spend_readback_timeout_s,
    )
    return estimate, True


#: The token counters of a run's spend, of its ledger line and of its work item's totals.
_TOKENS = ("tokens_in", "tokens_out", "tokens_cached", "tokens_cache_write", "tokens_cache_write_1h")


async def _book_subscription(session: Any, bundle: Any, run: Run, settings: Any) -> dict[str, Any]:
    """A run on its work owner's own subscription (ADR 0264 §7): one ledger line of kind `subscription`, at 0,
    naming the provider and the model marked `(subscription)`.

    No gateway is asked for a spend (the run had no key, ADR 0264 §3) and nothing is priced: the vendor bills
    the person, not the organisation. Its tokens are those the vendor's CLI counted and the runner journaled
    (ADR 0304 §1); a run whose CLI counted none is `unmeasured`, its tokens unknown and written 0. No USD cap
    counts the line, and the run's tokens say `priced_by: none`. Its model calls are the round trips its CLI
    counted for each turn (`num_turns`, ADR 0326); a run whose CLI counted none has them unknown, not zero,
    and the work item stops counting its calls, as it does after a run whose calls a gateway could not read
    back.

    What it returns says `credential: subscription`: the interpreter then leaves the run's result alone on a
    work item past its USD budget (`_within_the_work_item_budget`), which earlier gateway runs spent.
    """
    item = await load_work_item(session, run.work_item_id)
    provider = provider_of(run.backend)
    used, requests = await _counted_by_its_cli(session, run)
    counted = dict.fromkeys(_TOKENS, 0) | (used or {})
    run.tokens = {
        **counted,
        "cost_usd": 0.0,
        "cost_eur": 0.0,
        "runs": 1,
        "priced_by": "none",
        "unmeasured": used is None,
        # The model round trips its CLI counted (ADR 0326); absent, unknown, when it counted none.
        **({"requests": requests} if requests is not None else {}),
    }
    run.cost_usd = 0.0
    run.spend_collected = True
    run.ended_at = run.ended_at or utcnow()
    await record_cost(
        session,
        project_id=bundle.project.id,
        work_item_id=item.id,
        run_id=run.id,
        provider=provider.value if provider is not None else "",
        model=f"{run.model or ''} (subscription)",
        kind=SUBSCRIPTION_KIND,
        backend=run.backend,
        stage_role=run.stage_role,
        size=item.size,
        tokens_in=counted["tokens_in"],
        tokens_out=counted["tokens_out"],
        tokens_cached=counted["tokens_cached"],
        tokens_cache_write=counted["tokens_cache_write"],
        cost_usd=0.0,
        fx_rate=settings.fx_usd_eur,
    )
    totals = dict(item.totals or {})
    # As for a gateway run: the work item counts its model calls only while every run of it told them.
    if requests is not None and ("requests" in totals or not int(totals.get("runs", 0))):
        totals["requests"] = int(totals.get("requests", 0)) + requests
    else:
        totals.pop("requests", None)
    for field in _TOKENS:
        totals[field] = int(totals.get(field, 0)) + counted[field]
    totals["cost_usd"] = float(totals.get("cost_usd", 0.0))
    totals["cost_eur"] = float(totals.get("cost_eur", 0.0))
    totals["runs"] = int(totals.get("runs", 0)) + 1
    totals["duration_s"] = float(totals.get("duration_s", 0.0)) + elapsed_seconds(
        run.started_at, run.ended_at
    )
    item.totals = totals
    # A run prepared after S89-19 has nothing to revoke or close. One prepared before it still holds its
    # `reserved:<run>` row (the reuse path of `prepare_stage` keeps it), or the key a start then minted: they
    # are closed here, as for any run, or they would hold the work item's and the day's money.
    await release_run_key(session, bundle, run)
    await session.flush()
    view = await ticket_view(session, bundle, item.id)
    return {**run.tokens, **view, **await _on_its_subscription(session, bundle, run)}


async def _usage_lines(session: Any, run: Run) -> list[Any]:
    """The run's `MODEL_USAGE_EVENT` lines: what its runner counted, one line per turn of the agent."""
    lines = await session.execute(
        select(RunEvent.payload).where(RunEvent.run_id == run.id, RunEvent.type == MODEL_USAGE_EVENT)
    )
    return list(lines.scalars())


async def _counted_by_its_cli(session: Any, run: Run) -> tuple[dict[str, int] | None, int | None]:
    """The run's tokens and its model round trips, as its CLI counted them; each None when it counted none."""
    payloads = await _usage_lines(session, run)
    return tokens_used(payloads), requests_used(payloads)


async def _on_its_subscription(session: Any, bundle: Any, run: Run) -> dict[str, str]:
    """`credential: subscription` for a run on its work owner's own subscription, in what `collect_spend`
    returns the interpreter, a retry's included; nothing for any other run, whose answer is unchanged but
    for `falls_back` below.

    A lent subscription that stopped the run is recorded on its owner's account here, and `on_stop:
    organisation` says they chose the organisation's gateway then (ADR 0303 §4): the interpreter runs the
    stage again, which placement puts on the gateway. `falls_back: platform` says a `preferred` run's offer
    was withdrawn unclaimed from its work owner's runner (#2664): the stage runs again, on the platform. The
    run's result is on its row before its spend is read (`post_result`, `_closed`)."""
    said: dict[str, str] = {}
    if run.credential == RunCredential.SUBSCRIPTION.value:
        said["credential"] = RunCredential.SUBSCRIPTION.value
        if await lent_subscriptions.note_stop(session, bundle.project.org_id, run):
            said["on_stop"] = ORGANISATION
    # On either credential: a run on its work owner's runner may hold the gateway's key or their subscription.
    if await falls_back_after_an_unclaimed_offer(bundle, run, get_settings().env, session):
        said["falls_back"] = PLATFORM
    return said


async def _claim_the_spend(session: Any, run: Run) -> bool:
    """Whether this transaction books the run's spend: the flag is set by a conditional update, so
    two activities that end the same run at once — the interpreter's `collect_spend` and a stop's
    `cancel_run` (ADR 0142 §2) — book it once. The loser reads what the winner wrote."""
    claimed = await session.execute(
        update(Run)
        .where(Run.id == run.id, Run.spend_collected.is_(False))
        .values(spend_collected=True)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount == 1:
        return True
    await session.refresh(run)
    return False


async def close_run_spend(project_id: str, run_id: str) -> None:
    """A run that ends without the interpreter's `collect_spend` (cancelled, its workflow dead):
    its spend is booked and its key revoked all the same (#523). Never raises.

    `collect_spend` first, because a revoked key may no longer tell its spend; if the gateway
    cannot answer, the key is still revoked and scrubbed, and its spend is not booked.

    What the run asked for itself is closed too (#3492): `record_run_outcome` will not.
    """
    try:
        async with db() as session:
            run = await session.get(Run, run_id)
            project = await session.get(Project, run.project_id) if run is not None else None
            if run is not None and project is not None:
                await end_run_requests(session, run, project)
    except Exception as error:  # a cleanup: a decision on what stays open moves nothing
        logger.warning("requests of an abandoned run not closed", run_id=run_id, error=str(error)[:300])
    try:
        await collect_spend({"project_id": project_id, "run_id": run_id})
        return
    except Exception as error:
        logger.warning("spend of an abandoned run not collected", run_id=run_id, error=str(error)[:300])
    try:
        async with db() as session:
            bundle = await project_bundle(session, project_id)
            run = await session.get(Run, run_id)
            if run is not None:
                await release_run_key(session, bundle, run)
    except Exception as error:  # a cleanup: the key still dies at its TTL
        logger.warning("key of an abandoned run not released", run_id=run_id, error=str(error)[:300])


async def ticket_view(session: Any, bundle: Any, work_item_id: str) -> dict[str, float]:
    """What the ticket has cost, read from the ledger (models and tools), and its budget as it
    stands now — its size may have changed since the interpreter started (S27-03)."""
    item = await load_work_item(session, work_item_id)
    return {
        "ticket_cost_usd": await ticket_spent(session, work_item_id, item.recurred_at),
        "ticket_budget_usd": ticket_budget(bundle.engine, item),
    }


@activity.defn(name="record_run_outcome")
async def record_run_outcome(payload: dict[str, Any]) -> dict[str, Any]:
    """Record the result of a step (status, findings counted) without replaying it twice."""
    async with db() as session:
        run = await session.get(Run, payload["run_id"])
        if run is None:
            return {"recorded": False}
        result = StageResult.model_validate(payload["result"], context={STORED: True})
        result = await _guarded_answer(session, run, result)
        if run.result is None:
            run.result = result.model_dump(mode="json", by_alias=True)
        if stopped_by_a_person(result):
            run.status = "cancelled"  # a person stopped it (ADR 0142 §2): not a failure to learn from
        else:
            run.status = "succeeded" if result.status == StageStatus.DONE else "failed"
        run.ended_at = run.ended_at or utcnow()
        item = await load_work_item(session, run.work_item_id)
        outputs = result.outputs
        if outputs.size:
            item.size = str(outputs.size)
        if outputs.risk:
            item.risk = str(outputs.risk)
        if outputs.allowed_paths:
            item.allowed_paths = list(outputs.allowed_paths)
        declared_outputs = declared_by_the_run(run.stage_input)
        if result.status == StageStatus.DONE:
            # The repository a step names, when its transition declares it (ADR 0124 §2): the work
            # item's target from now on, checked at the next stage that touches git.
            adopt(item, outputs.model_dump(mode="json", exclude_none=True), declared_outputs)
        documents = store_outputs(item, outputs, declared_outputs)
        # What the step pushed in each member of a scope of several repositories (ADR 0275 §5), for the
        # change set to open one pull request per member; a scope of one records nothing more.
        documents = with_pushed_members(documents, result)
        if result.status == StageStatus.DONE:
            documents.pop("human_answer", None)  # the answer served the step that asked for it
            documents.pop("human_answer_by", None)
        item.documents = documents
        # The same outputs as typed artifacts (ADR 0049). Usually already recorded when the runner
        # posted its result; the same content makes no new version, so this is a no-op then.
        # After `documents` is final: recording flushes, and a later in-place change of the same
        # dict would no longer be seen.
        project = await session.get(Project, run.project_id)
        versions: dict[str, int] = {}
        if project is not None:
            await end_run_requests(session, run, project)  # what it asked for itself ends with it
            types = dict(((run.stage_input or {}).get("transition") or {}).get("output_types") or {})
            rows = await record_inline_outputs(
                session,
                org_id=project.org_id,
                item=item,
                run=run,
                outputs=outputs_to_store(outputs, declared_outputs),
                types=types,
            )
            # The versions this run produced, kept in the workflow's history: accepting its result accepts
            # these, and a publication publishes them whatever is written afterwards (S95-12). None for an
            # answer the content guard held back, whose files are written already.
            if result.status == StageStatus.DONE:
                files = [name for name in declared_outputs if name in types]
                versions = await produced_files(session, run, files) | {r.name: r.version for r in rows}
        # The change the step proposes: its `change_request` link (ADR 0181 C1).
        change_request = result.artifacts.link(CHANGE_REQUEST)
        if change_request:
            item.pr_url = change_request
        if result.status == StageStatus.DONE and project is not None and run.backend != JOB_BACKEND:
            await _record_declared_confidences(session, project, item, run, result, declared_outputs)
        recorded = await _persist_findings(session, run, item, result)
        outcome = {"recorded": True, "status": run.status, "findings": recorded, "outputs": versions}
    if outcome["status"] == "failed":
        await _keep_the_lesson(payload["run_id"])
    return outcome


def with_pushed_members(documents: dict[str, Any], result: StageResult) -> dict[str, Any]:
    """`documents` with the branch and head each member of a scope of several repositories was pushed at
    (`ResultDelivery.repositories`) in `REPOSITORIES_DOCUMENT`, by name, over what earlier steps recorded:
    a member a later step did not push keeps its entry. Unchanged for a result without the list (a scope of
    one, whose branch stays the result's `delivery.branch`). The same result writes the same map: a replay
    changes nothing (ADR 0008)."""
    section = result.artifacts.delivery
    pushed = section.repositories if section is not None else None
    if not pushed:
        return documents
    kept = documents.get(REPOSITORIES_DOCUMENT)
    recorded = dict(kept) if isinstance(kept, dict) else {}
    recorded.update({m.name: {"branch": m.branch, "head": m.head} for m in pushed})
    return {**documents, REPOSITORIES_DOCUMENT: recorded}


async def _guarded_answer(session: AsyncSession, run: Run, result: StageResult) -> StageResult:
    """The step's answer under the content floors (ADR 0257 §7): personal data masked, and a `block` turns a
    finished step into a failed one that says which guard stopped it. Nothing of the answer is kept then."""
    if result.status != StageStatus.DONE:
        return result
    project = await session.get(Project, run.project_id)
    if project is None:
        return result
    from .content_guard import guard_output

    bundle = await project_bundle(session, project.id)
    item = await load_work_item(session, run.work_item_id)
    agent = await _agent_of(session, bundle, run)
    text, blocked, why = await guard_output(session, bundle, item, run, agent, result.summary)
    if blocked:
        return StageResult.failure(
            f"the answer was held back by the content guard ({why})", reason="content_blocked"
        )
    return result.model_copy(update={"summary": text}) if text != result.summary else result


async def _agent_of(session: AsyncSession, bundle: Any, run: Run) -> Any:
    """The agent version the run used, `None` for a run that names none."""
    if not run.agent_slug or run.agent_version is None:
        return None
    from types import SimpleNamespace

    from tranibor_contracts.permissions import ContentPolicy

    row = (
        await session.execute(
            select(AgentVersion.spec)
            .join(Agent, Agent.id == AgentVersion.agent_id)
            .where(
                Agent.org_id == bundle.project.org_id,
                Agent.slug == run.agent_slug,
                AgentVersion.version == run.agent_version,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return SimpleNamespace(
        spec=SimpleNamespace(content=ContentPolicy.model_validate(row.get("content") or {}))
    )


async def record_the_diff(session: AsyncSession, item: WorkItem, run: Run, diff: DiffSummary) -> None:
    """The branch's patch, as an artifact (ADR 0129 §7). It serves the display: it never fails the
    activity, whose counters the gates and the run page still need."""
    rendered = unified_diff(diff, get_settings().artifact_diff_max_bytes)
    if rendered is None:
        return
    try:
        project = await session.get(Project, run.project_id)
        if project is not None:
            await record_diff(session, org_id=project.org_id, item=item, run=run, diff=rendered)
    except Exception:
        logger.exception("diff artifact not recorded", work_item=item.tracker_key, run_id=run.id)


async def _keep_the_lesson(run_id: str) -> None:
    """A failed run's lesson goes to memory now (S51-02), once (`run:<id>`). Best effort: memory never
    blocks a stage (ADR 0007); the memory loop's `run_lessons` source catches a missed one up."""
    from .memory import keep_the_lesson_of_a_failed_run

    try:
        await keep_the_lesson_of_a_failed_run(run_id)
    except Exception as error:
        logger.warning("lesson of a failed run not kept", run_id=run_id, error=str(error)[:300])


async def _record_declared_confidences(
    session: Any, project: Project, item: Any, run: Run, result: StageResult, declared: list[str]
) -> None:
    """The confidence an agent declared (ADR 0106) goes to the decision ledger beside a decision
    model's answers (ADR 0121 §6), to be measured on the same footing. What it is the probability of
    is `tranibor_core.decision_ledger`'s rule; a job's figures are measured, not declared, and are
    left out. Recorded once per run and question: a retried activity adds nothing."""
    answers = declared_confidences(result.outputs.model_dump(mode="json", exclude_none=True), declared)
    if not answers:
        return
    transition = (run.stage_input or {}).get("transition") or {}
    workflow = await work_item_workflow(session, item)
    decided = DecidedBy(
        org_id=project.org_id,
        project_id=project.id,
        project_slug=project.slug,
        work_item_id=item.id,
        work_item_key=item.tracker_key,
        run_id=run.id,
        workflow=workflow.metadata.name,
        workflow_version=workflow.metadata.version,
        step=str(transition.get("from") or transition.get("from_") or run.transition_id or ""),
        transition_id=run.transition_id,
        source=AGENT_SOURCE,
        model=run.model or run.backend or AGENT_SOURCE,
        # The registry agent and its version: its instructions are what its confidence is measured on.
        model_version=f"{run.agent_slug}@{run.agent_version}" if run.agent_slug else None,
        decided_at=run.ended_at or utcnow(),
    )
    await record_decisions(session, decided, answers)


async def _persist_findings(session: Any, run: Run, item: Any, result: StageResult) -> list[str]:
    """The findings declared in the result are not lost.

    The runner normally posts them one by one during the run (the `report_finding` MCP tool); if the
    API was unavailable at that moment, the result still carries them. They are recorded here,
    without duplicates (same run, same title), and the triage is then woken.
    """
    if not result.findings:
        return []
    bundle = await project_bundle(session, run.project_id)
    cap = bundle.engine.max_findings_per_run()
    existing = (
        (await session.execute(select(FindingRow).where(FindingRow.origin_run_id == run.id))).scalars().all()
    )
    known = {row.title for row in existing}
    created: list[str] = []
    workflow = await workflow_of(session, item)
    for finding in result.findings:
        if finding.title in known or len(existing) + len(created) >= cap:
            continue
        # The result was read as a stored document, its types unjudged: the workflow's are judged here
        # (ADR 0217). A finding the API already refused when the runner posted it is not filed now.
        why = refusal(workflow, str(finding.type), str(finding.severity))
        if why is not None:
            logger.warning("finding.refused", run_id=run.id, title=finding.title, reason=why)
            continue
        row = FindingRow(
            project_id=run.project_id,
            origin_work_item_id=item.id,
            origin_run_id=run.id,
            title=finding.title,
            type=str(finding.type),
            severity=str(finding.severity),
            evidence=finding.evidence,
            suggested_fix=finding.suggested_fix,
            estimate=str(finding.estimate) if finding.estimate else None,
            status="pending",
        )
        session.add(row)
        await session.flush()
        created.append(row.id)
        await persist_event(
            session,
            EventType.FINDING_REPORTED,
            project_id=run.project_id,
            work_item_id=item.id,
            project_slug=bundle.slug,
            subject=row.id,
            finding_id=row.id,
            severity=row.severity,
            title=row.title,
        )
    for finding_id in created:
        with organisation_scope(bundle.project.org_id):
            await signal_findings(
                bundle.project,
                bundle.org_slug,
                "finding",
                {"finding_id": finding_id, "project_id": run.project_id},
            )
    return created
