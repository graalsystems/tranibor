# SPDX-License-Identifier: Apache-2.0
"""Placement: where a step's run executes, on which credential and for whom (ADR 0262 §7-10, ADR 0264 §2).

`place_run` is the first decision of `prepare_stage` once the step is known (its agent, its backend, whether
it is a remote or a hosted agent), before its model is resolved and before anything is reserved: a run on a
person's own subscription resolves its model to the provider's id and spends differently (ADR 0264 §3). It
is a step of an existing activity, not an activity: no workflow's history changes.

It reads the facts (the work owner, their runner, the effective `sandbox.personal_runner`) and applies
`tranibor_core.placement.decide`:

- the work owner is the owner of the personal space the run belongs to or, in any other project, the work
  item's accepted responsible person (ADR 0248 §1, §4), never its initiator (ADR 0262 §8); the runner is
  theirs and nobody else's, and an item nobody accepted has no work owner;
- a project that is not a personal space places a run at a runner only where the organisation's switch
  `project_subscriptions` is on (ADR 0248 §6); while it is off `required` refuses and `preferred` takes the
  platform;
- a refusal is non-retryable and of the type the interpreter escalates as a configuration a person fixes
  (`AgentUnavailable`, `CONFIGURATION_REFUSALS`), with the code and the sentence that say why: no runner, a
  step a laptop cannot honour, a credential the policy does not list, a deny list that covers the provider's
  host (ADR 0264 §9). Never the platform instead.

`record_placement` writes the placement beside the run's chain and journals it (`placement.decided`, the
`run.placement` line of ADR 0262 §7). `start_run` then starts the run where it was placed or not at all
(`refusal_at_start`): a run placed on a person's runner never reaches the platform's executor, and a run
placed on the platform is never offered to a runner.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

import structlog
from sqlalchemy import select
from temporalio.exceptions import ApplicationError
from tranibor_api.db.models import WorkItem
from tranibor_api.services import lent_subscriptions, spaces, standing_acceptances
from tranibor_api.services.run_placement import (
    accepted_holder,
    acting_for,
    journal,
    name_of,
    placed_mode,
    placed_under,
    record,
    runner_of,
    work_owner_of,
)
from tranibor_contracts.enums import ExecutorKind, RunCredential, SubscriptionProvider
from tranibor_core.lent_choice import LentAccounts
from tranibor_core.models import ModelPolicy, SubscriptionResolver
from tranibor_core.placement import (
    ISOLATION_OF_MODE,
    NATIVE,
    NATIVE_ACCEPTED,
    NEVER,
    PLATFORM,
    PREFERRED,
    Placement,
    PlacementRefused,
    RunFacts,
    decide,
    effective_runner_policy,
    outpost_of,
    provider_of,
)
from tranibor_core.policy_ceiling import guards_model_calls, requires_guarded_calls

logger = structlog.get_logger("tranibor.placement")

#: The refusal's type: the interpreter escalates it as a configuration a person fixes
#: (`CONFIGURATION_REFUSALS`).
REFUSED_TYPE = "AgentUnavailable"
#: What `agent.backend` and `run.backend` say for a job step (ADR 0056): there is no agent backend.
JOB_BACKEND = "job"
#: The item changed hands while its run was being placed; retried, the run is placed for the new holder.
HOLDER_CHANGED_TYPE = "WorkItemChangedHands"


@dataclass(frozen=True, slots=True)
class StepAsks:
    """What the step asks of its place. `model_refusal` and `reviews_its_own` are what a lent subscription
    cannot give it (`stage_backend.step_asks`): the run then stays on the gateway, which gives both."""

    #: A remote agent's step (A2A).
    remote: bool = False
    #: A hosted agent's container.
    hosted: bool = False
    model_refusal: str | None = None
    reviews_its_own: bool = False


#: A step that asks nothing of its place: a job's, an ordinary agent's.
NOTHING_ASKED = StepAsks()


def work_owner(project: Any) -> str | None:
    """The owner of the personal space the run belongs to, never its initiator, who may be a token, an
    automation or a teammate; None for any other project, whose work owner is its item's accepted
    responsible person (`work_owner_of`, ADR 0248 §1)."""
    return spaces.owner_of(project)


async def _acting_for(session: Any, bundle: Any, item: Any, holder: Any) -> str | None:
    """Whom the run acts for, or None. A standing run's delegation is resolved here (a subscriber's account,
    `assistant_delegations.check`); a failure of that resolution is a run that acts for nobody and reads no
    restricted base (the read door judges again), never a placement that fails for a run that may read none.
    The lookup runs in a savepoint so a failed query leaves the step's transaction usable."""
    try:
        async with session.begin_nested():
            return await acting_for(session, bundle.project.org_id, item, holder)
    except Exception as failure:
        logger.warning(
            "run.acting_for_unresolved",
            project=bundle.slug,
            work_item=item.tracker_key,
            error=type(failure).__name__,
        )
        return None


async def place_run(  # noqa: PLR0913 - the step's facts, keyword-only after the three it is about
    session: Any,
    bundle: Any,
    item: Any,
    *,
    backend: str,
    environment: str,
    deny: Iterable[str],
    step: StepAsks = NOTHING_ASKED,
    asking: bool = False,
    unclaimed: bool = False,
) -> Placement:
    """Where the run executes, or a non-retryable refusal a person reads; see the module. `deny`: the run's
    deny list (`run_network(...).deny`: the instance's, the organisation's ceiling and the project's), which
    wins over its provider's hosts (ADR 0264 §9). It has no default: every caller states it, `()` for a run
    that has none, so that none skips the rule by leaving it out. A deterministic job step (`backend` is
    `JOB_BACKEND`) uses no credential and is placed on the platform under every policy (ADR 0262 §7).
    `asking`: where the run would go on this backend, to choose one (ADR 0305); nothing is logged of it.
    `unclaimed`: the step's last run was withdrawn unclaimed from its work owner's runner under `preferred`
    (`falls_back_after_an_unclaimed_offer`, #2664): this one goes to the platform."""
    policy = effective_runner_policy(bundle.policy.sandbox.personal_runner, environment)
    # One reading of the holder for the run's owner, its subject and its runner, so the three name the same
    # person (ADR 0248 §1). The runner is the work owner's: never the initiator's, never a teammate's.
    holder = await accepted_holder(session, bundle.project, item)
    owner = await work_owner_of(session, bundle.project, item, holder)
    # Accepted in advance, the item lends its holder's subscription and nothing else (ADR 0404 §4): the run
    # keeps its initiator's rights (`holder` is None below) and no runner is read.
    carrier = await standing_acceptances.who_carries(session, bundle.project, item) if owner is None else None
    if carrier is not None:
        owner = str(carrier.id)
    shared = spaces.capabilities(bundle.project).members
    on_a_runner = owner is not None and carrier is None and policy.placement != NEVER
    runner = await runner_of(session, bundle.project.org_id, owner) if on_a_runner and owner else None
    facts = RunFacts(
        backend=backend,
        runtime=str(bundle.policy.sandbox.runtime),
        remote=step.remote,
        hosted=step.hosted,
        llm_guard=bool(bundle.policy.sandbox.llm_security_analyzer),
        guarded_calls=guards_model_calls(bundle.policy),
        guard_required=requires_guarded_calls(getattr(bundle, "ceiling", None)),
        lent_model_refusal=step.model_refusal,
        reviews_its_own=step.reviews_its_own,
        denied_hosts=tuple(deny),
        job=backend == JOB_BACKEND,
        accepted_in_advance=carrier is not None,
    )
    try:
        placed = decide(
            policy=policy,
            work_owner=owner,
            owner_name=await name_of(session, owner),
            runner=runner,
            facts=facts,
            shared=shared,
            project_subscriptions=getattr(bundle, "org_project_subscriptions", None),
            # What the work owner lent to the platform's executors and chose for it (ADR 0297, ADR 0303
            # §2): theirs, never the initiator's; no value. None where the deployment serves none.
            lent=await _lent(session, bundle.project, owner),
            unclaimed=unclaimed,
        )
    except PlacementRefused as refusal:
        if not asking:
            logger.info(
                "run.placement_refused", project=bundle.slug, work_item=item.tracker_key, code=refusal.code
            )
        raise ApplicationError(
            f"run refused at placement (`{refusal.code}`): {refusal}", type=REFUSED_TYPE, non_retryable=True
        ) from refusal
    if asking:
        return placed
    if placed.mode == NATIVE:
        # The organisation's named opt-out of ADR 0222 is used: logged here and journaled with the run's
        # placement (`placement.decided`'s `agent_isolation`), for each native run (ADR 0262 §10).
        logger.warning(
            "agent_isolation.none_accepted",
            project=bundle.slug,
            work_item=item.tracker_key,
            executed_at=placed.executed_at,
            setting="sandbox.personal_runner.native=accepted",
            detail="the agent runs beside the runner on the person's machine; its egress is not observed "
            "(ADR 0222, ADR 0262 §10)",
        )
    # Recorded for whom the run works and acts (ADR 0248 §1), from the same reading of the holder as the
    # runner above: the three name the same person.
    placed = replace(
        placed,
        work_owner_user_id=owner,
        on_behalf_of=await _acting_for(session, bundle, item, holder),
    )
    logger.info(
        "run.placed",
        project=bundle.slug,
        work_item=item.tracker_key,
        executed_at=placed.executed_at,
        credential=placed.credential.value,
        placement=placed.policy,
    )
    return placed


async def _lent(session: Any, project: Any, owner: str | None) -> LentAccounts | None:
    """What the run's work owner lent to the platform's executors, by provider, and what they chose for each
    (ADR 0297, ADR 0303 §2): theirs alone, no value. None where the deployment serves none, and placement then
    reads and says nothing of a lent subscription."""
    if not lent_subscriptions.served():
        return None
    return LentAccounts(await lent_subscriptions.lent_choices(session, project.org_id, owner), project.id)


async def hold_the_holder(session: Any, bundle: Any, item: Any, placement: Placement) -> None:
    """Keep the item's holder what the placement read until this activity's transaction commits (ADR 0248 §8).
    A hand-over's write waits for the `FOR SHARE` taken here, then sweeps the runs in flight and finds this
    one; one committed first is seen here, and the stage is retried to be placed for the new holder. So no run
    outlives the hand-over on the previous holder's runner. A personal space has one owner: not checked."""
    if placement.work_owner_user_id is None or not spaces.capabilities(bundle.project).hand_over:
        return
    row = (
        await session.execute(
            select(WorkItem.responsible_user_id, WorkItem.responsible_state)
            .where(WorkItem.id == item.id)
            .with_for_update(read=True)
        )
    ).one()
    if row.responsible_user_id != placement.work_owner_user_id or row.responsible_state != "accepted":
        raise ApplicationError(
            f"work item {item.tracker_key} changed hands while its run was being placed",
            type=HOLDER_CHANGED_TYPE,
            non_retryable=False,
        )


def subscription_resolver(placement: Placement, catalogue: ModelPolicy | None) -> SubscriptionResolver:
    """The model resolver of a subscription run: the provider's own ids, no gateway asked (ADR 0264 §3)."""
    return SubscriptionResolver(placement.provider or SubscriptionProvider.ANTHROPIC, catalogue=catalogue)


async def record_placement(session: Any, run: Any, placement: Placement) -> None:
    """The placement on the run's row beside its chain, and its `placement.decided` line once the row
    exists."""
    record(run, placement)
    await session.flush()
    await journal(session, run.id, placement)


def placed_on_a_runner(run: Any) -> bool:
    """The run was placed on a person's runner, on their subscription. A subscription run recorded with no
    place was placed before places were recorded, on a runner; one recorded on the platform is on a
    subscription its work owner lent (`on_a_lent_subscription`), and is not."""
    return run is not None and (
        outpost_of(run.executed_at) is not None
        or (run.credential == RunCredential.SUBSCRIPTION.value and run.executed_at != PLATFORM)
    )


def on_a_lent_subscription(run: Any) -> bool:
    """The run was placed on the platform's executor, on the subscription its work owner lent to it
    (ADR 0297 §1), as its row records it."""
    return (
        run is not None and run.executed_at == PLATFORM and run.credential == RunCredential.SUBSCRIPTION.value
    )


async def falls_back_after_an_unclaimed_offer(bundle: Any, run: Any, environment: str, session: Any) -> bool:
    """Whether the stage of `run` runs again on the platform (#2664, ADR 0262 §9): a run placed `preferred` on
    its work owner's runner, closed `queue_timeout` because no machine of theirs claimed its offer within
    `prefer_wait_minutes`. Only when it is certain the run never ran there and can run here:

    - its offer is confirmed withdrawn unclaimed: it expired unclaimed, or was withdrawn before any claim, as
      the executor reads it now (an expired offer is never claimed afterwards). The next run has another id:
      no machine can claim this one's offer for it, so the step never runs in both places;
    - the policy lists `gateway` (`sandbox.personal_runner.credential`): one that lists only the subscription
      closes `queue_timeout` as before;
    - the deployment's executor starts runs on the platform: a personal installation's offers them to a
      person's runner only, and the run closes `queue_timeout` as before.

    Read by `collect_spend`, whose answer the interpreter reads (`falls_back`); idempotent."""
    from tranibor_adapters.base import CLAIM
    from tranibor_core.domain import QUEUE_TIMEOUT, ExecRef

    if run is None or not placed_on_a_runner(run) or (run.result or {}).get("reason") != QUEUE_TIMEOUT:
        return False
    if await placed_under(session, run.id) != PREFERRED:
        return False
    policy = effective_runner_policy(bundle.policy.sandbox.personal_runner, environment)
    executor = bundle.adapters.executor
    if RunCredential.GATEWAY.value not in policy.credential or CLAIM in frozenset(
        getattr(executor, "capabilities", frozenset())
    ):
        return False
    if not run.executor_ref:
        return False  # never offered: nothing to confirm, and nothing to fall back from
    ref = ExecRef(kind=run.executor_kind or ExecutorKind.OUTPOST.value, name=run.executor_ref, run_id=run.id)
    status = await executor.status(ref)
    expired = status.state == "failed" and status.reason == QUEUE_TIMEOUT
    withdrawn = status.state == "cancelled" and status.started_at is None
    return expired or withdrawn


def start_facts(
    run: Any, bundle: Any, environment: str, queue_minutes: int, mode: str | None = None
) -> dict[str, Any]:
    """What the start of a placed run takes from its placement: the work owner recorded (never recomputed from
    the initiator), the placed mode's isolation (`container` in docker mode, `process` in native mode, which
    the organisation's policy must still accept at the start, ADR 0262 §10), the provider, and the queue
    bound (a `preferred` run waits `prefer_wait_minutes` at most). A run placed before
    S89-18 starts as it did."""
    if run is None or run.executed_at is None:
        return {"work_owner_user_id": work_owner(bundle.project), "queue_timeout_minutes": queue_minutes}
    facts: dict[str, Any] = {
        "work_owner_user_id": run.work_owner_user_id,
        "queue_timeout_minutes": queue_minutes,
    }
    if placed_on_a_runner(run):
        provider = provider_of(run.backend)
        policy = effective_runner_policy(bundle.policy.sandbox.personal_runner, environment)
        native = mode == NATIVE and policy.native == NATIVE_ACCEPTED
        facts["agent_isolation"] = ISOLATION_OF_MODE[NATIVE] if native else ISOLATION_OF_MODE["docker"]
        facts["native_accepted"] = native
        # What sends the run to the outpost executor where the platform's stands beside it (a hosted
        # deployment that serves personal runners, `PlacedRunExecutor`).
        facts["placed_on_a_runner"] = True
        facts["subscription_provider"] = provider.value if provider is not None else None
        if policy.placement == PREFERRED:
            facts["queue_timeout_minutes"] = min(queue_minutes, policy.prefer_wait_minutes)
    elif on_a_lent_subscription(run):
        # The platform's executor takes it, under the deployment's own isolation; only the vendor is said
        # here. The token itself is opened by `start_run`, never carried by a fact (ADR 0297 §5).
        provider = provider_of(run.backend)
        facts["subscription_provider"] = provider.value if provider is not None else None
    return facts


__all__ = [
    "HOLDER_CHANGED_TYPE",
    "JOB_BACKEND",
    "NOTHING_ASKED",
    "REFUSED_TYPE",
    "StepAsks",
    "falls_back_after_an_unclaimed_offer",
    "hold_the_holder",
    "on_a_lent_subscription",
    "place_run",
    "placed_mode",
    "placed_on_a_runner",
    "record_placement",
    "start_facts",
    "subscription_resolver",
    "work_owner",
]
