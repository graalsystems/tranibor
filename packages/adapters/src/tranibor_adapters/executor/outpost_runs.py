# SPDX-License-Identifier: Apache-2.0
"""The outpost executor: a run offered to its work owner's own machine, claimed once, minted nothing.

A person's runner (ADR 0262 §1) dials the outposts' door; the platform calls nothing on that machine. So
this executor starts nothing (ADR 0262 §6). `start` writes an offer through a `RunOffers` port and returns:
one of the owner's machines claims it at its next poll, and only then does the door mint the run's token,
seal it to that machine and hand it over (S89-16). This executor never holds a token, and the orchestrator
mints none for it, because it declares `claim` (`start_run`).

- `status` reads the offer: `offered` is a run in the queue, waiting for its owner's runner; `claimed` runs;
  `ended` follows the exit code its machine reported; `lost` (a lease that lapsed, a machine revoked) failed
  with `runner_lease_lost`, its run closed through ADR 0143 by the port's read; `expired` (nobody claimed it
  within its queue bound) never ran (`queue_timeout`); `cancelled` was withdrawn.
- `cancel` withdraws the offer: a claimed one reaches its machine in the door's `cancel_runs`.
- `logs` points at the run's journal: the platform reads nothing of that machine but what its runner posts.

Its capabilities are `queue` (an offer waits without anything running), `claim` (the token is the claim's)
and `separate_agent` (the docker mode starts the agent in a container of its own, ADR 0262 §10). Every run is
offered as `container`, whatever the deployment's setting or its opt-out: a machine claims it only in the
mode it runs (`outposts/runs.py`, `ISOLATION_OF_MODE`), whose host refuses anything else
(`tranibor_outpost.runhost_docker`). A run is offered as `process`, for a native runner, only when its
placement chose native under the organisation's `sandbox.personal_runner.native: accepted`
(`StageJobSpec.native_accepted`, S89-51); that opt-out is logged here (`agent_isolation.none_accepted`) and
the deployment's own never stands for it. What a laptop cannot honour (a remote agent, a hosted agent's
container, a job, an agent in an image of
its own, a `sandbox.runtime` of `gvisor` or `kata`) is offered nowhere: placement refuses most of it first,
and `start` refuses all of it, for a run that reaches it unplaced (a job is never placed) or whose policy
changed since its placement.

The port is the platform's (`tranibor_api.services.outpost_run_offers.DatabaseRunOffers`, over the door's
`outpost_runs`) or the scriptable `FakeRunOffers`: the adapters know nothing of the API's tables. The
executor is a deployment's own (the personal installation's, ADR 0242), a project's runtime, or, on a hosted
deployment that serves personal runners, the one `PlacedRunExecutor` holds beside the platform's
(`executor/placed.py`, S89-89): a run placed on a runner is offered here, and where no such executor stands
beside the platform's it is refused at its start (`subscription_needs_personal_runner`), never run there.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal, Protocol, runtime_checkable

import structlog
from tranibor_contracts import ExecutorKind, StageInput
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_core.agent_isolation import SEPARATE_AGENT
from tranibor_core.domain import QUEUE_TIMEOUT, ExecRef, ExecStatus, StageJobSpec
from tranibor_core.placement import RUNTIMES_NOT_ON_A_RUNNER
from tranibor_core.production import ENVIRONMENT_VARIABLE

from ..base import CLAIM
from ..errors import ConfigurationError
from .isolation import refuse_unless_separate

log = structlog.get_logger(__name__)

#: An offer's life, as the door's runs lane writes it (`services.outpost_runs.OutpostRunState`).
OFFERED: Final = "offered"
CLAIMED: Final = "claimed"
ENDED: Final = "ended"
LOST: Final = "lost"
CANCELLED: Final = "cancelled"
EXPIRED: Final = "expired"
OFFER_STATES: Final = (OFFERED, CLAIMED, ENDED, LOST, CANCELLED, EXPIRED)

#: Why a claimed run failed when its machine stopped renewing its lease, or was revoked (ADR 0262 §5).
RUNNER_LEASE_LOST: Final = "runner_lease_lost"

#: Why `start` offered nothing: the run has no work owner (a shared project's, ADR 0262 §8).
NO_WORK_OWNER: Final = "no_work_owner"
#: ... or its work owner has no runner in the run's organisation: the port's word, the fake's as the
#: platform's (`DatabaseRunOffers`, ADR 0005).
NO_RUNNER: Final = "no_runner"
#: ... or it asks for what a person's runner does not run: a remote agent (A2A), a hosted agent's container, a
#: job, an agent in an image of its own, a runtime class, the agent beside the runner.
NOT_FOR_A_RUNNER: Final = "not_for_a_runner"

#: The separator of an outpost run's reference: `<outpost id>/<run id>`. The orchestrator keeps the reference
#: (`runs.executor_ref`), and a session must name the offer's outpost to read it (`in_outpost_scope`).
_SEPARATOR: Final = "/"


@dataclass(frozen=True, slots=True)
class RunOffer:
    """What `start` offers: the run, whose it is, where it calls back and how it runs. No token, no key: the
    token is minted at the claim, and a runner takes subscription runs only (ADR 0262 §9)."""

    run_id: str
    project_slug: str
    work_item_key: str
    #: The person whose runner it is offered to (ADR 0262 §8): the port refuses any other person's runner.
    work_owner_user_id: str
    #: A run door (ADR 0262 §12).
    api_url: str
    isolation: Literal["container", "process"]
    max_minutes: int
    provider: SubscriptionProvider
    #: The run's queue bound: unclaimed by then, the offer expires. None: the port's own bound.
    queue_minutes: int | None = None
    #: The runner's environment beyond its id, address and token: names and words, never a secret.
    env: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OfferSeen:
    """An offer as the port reads it back."""

    outpost_id: str
    run_id: str
    #: One of `OFFER_STATES`.
    state: str
    #: How the work owner is named to whoever sees the run: their display name, or their address.
    owner: str
    exit_code: int | None = None
    claimed_at: datetime | None = None
    finished_at: datetime | None = None


@runtime_checkable
class RunOffers(Protocol):
    """Where offers are written and read: the door's runs lane. Every call is replayable (ADR 0008)."""

    async def offer(self, offer: RunOffer) -> OfferSeen:
        """Place the offer on the work owner's runner, or meet the one already placed under the run's id.
        Raises `RunNotOffered` when nothing may be placed (no runner, a runner revoked, an offer the door
        does not carry)."""
        ...

    async def status(self, outpost_id: str, run_id: str) -> OfferSeen | None:
        """The offer as it stands now, None when there is none."""
        ...

    async def withdraw(self, outpost_id: str, run_id: str) -> str | None:
        """Stop waiting for the offer; the state it is left in, None when there is none."""
        ...


class RunNotOffered(ConfigurationError):  # noqa: N818 - a decision at the start, as `NotOffered` is
    """Nothing was offered, and retrying offers nothing: the run fails, saying why (`code`)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def reference(outpost_id: str, run_id: str) -> str:
    """The executor's reference of a run: its outpost and its id."""
    return f"{outpost_id}{_SEPARATOR}{run_id}"


def located(ref: ExecRef) -> tuple[str, str] | None:
    """The outpost and the run a reference names, None when it names no outpost."""
    outpost_id, separator, named = ref.name.partition(_SEPARATOR)
    run_id = ref.run_id or named
    if not separator or not outpost_id or not run_id:
        return None
    return outpost_id, run_id


def status_of(seen: OfferSeen | None) -> ExecStatus:
    """The run's status from its offer (ADR 0262 §6)."""
    if seen is None:
        return ExecStatus(state="unknown", message="no offer of this run at its owner's runner")
    if seen.state == OFFERED:
        return ExecStatus(state="pending", message=f"waiting for {seen.owner}'s runner")
    # A machine of its owner's runner claimed the offer: that is the run's admission (ADR 0326).
    return _status_once_claimed(seen).model_copy(update={"admitted_at": seen.claimed_at})


def _status_once_claimed(seen: OfferSeen) -> ExecStatus:
    started, ended = seen.claimed_at, seen.finished_at
    if seen.state == CLAIMED:
        return ExecStatus(state="running", message=f"on {seen.owner}'s runner", started_at=started)
    if seen.state == ENDED:
        if seen.exit_code == 0:
            return ExecStatus(state="succeeded", exit_code=0, started_at=started, ended_at=ended)
        said = "no exit code" if seen.exit_code is None else f"exit code {seen.exit_code}"
        return ExecStatus(
            state="failed",
            exit_code=seen.exit_code,
            message=f"{seen.owner}'s runner ended the run with {said}",
            started_at=started,
            ended_at=ended,
        )
    if seen.state == LOST:
        return ExecStatus(
            state="failed",
            reason=RUNNER_LEASE_LOST,
            message=(
                f"{seen.owner}'s runner lost the run: its lease lapsed (the machine slept or went offline) "
                "or the machine was revoked"
            ),
            started_at=started,
            ended_at=ended,
        )
    if seen.state == EXPIRED:
        return ExecStatus(
            state="failed",
            reason=QUEUE_TIMEOUT,
            message=f"never admitted: no machine of {seen.owner}'s runner claimed it within its queue bound",
            ended_at=ended,
        )
    if seen.state == CANCELLED:
        return ExecStatus(
            state="cancelled", message="the offer was withdrawn", started_at=started, ended_at=ended
        )
    return ExecStatus(
        state="unknown", message=f"an offer in a state this executor does not know: {seen.state}"
    )


class OutpostRunExecutor:
    """Offers a run to its work owner's runner (ADR 0262 §6); see the module."""

    kind = ExecutorKind.OUTPOST
    capabilities: frozenset[str] = frozenset({"queue", CLAIM, SEPARATE_AGENT})

    def __init__(
        self, offers: RunOffers, *, provider: SubscriptionProvider = SubscriptionProvider.ANTHROPIC
    ) -> None:
        self.offers = offers
        #: The vendor whose sign-in on the runner a run uses when its placement named none: Anthropic, the
        #: only one placement accepts in phase A (ADR 0264 §12). Placement names it per run
        #: (`StageJobSpec.subscription_provider`, S89-18).
        self.provider = SubscriptionProvider(provider)

    @staticmethod
    def _step_a_runner_runs(spec: StageJobSpec) -> StageInput:
        """The step, when a person's runner can run it; `RunNotOffered` otherwise. Placement refuses most of
        these steps before any model or money (`tranibor_core.placement.not_for_a_runner`); this is the last
        gate, for a run that reaches the executor unplaced (a job, a run prepared before placement was
        recorded) or whose policy changed after it was placed."""
        step = spec.stage_input
        if step is None:
            raise RunNotOffered(
                NOT_FOR_A_RUNNER,
                "a pod without a step (a hosted session's) is not offered to a person's runner: only a "
                "step's run is",
            )
        if spec.remote_token is not None or step.remote is not None:
            raise RunNotOffered(
                NOT_FOR_A_RUNNER,
                "a remote agent's step (A2A) is not offered to a person's runner: it calls its agent from "
                "the platform",
            )
        if spec.agent_container is not None:
            raise RunNotOffered(
                NOT_FOR_A_RUNNER,
                "a hosted agent's container is not offered to a person's runner: it runs beside the "
                "platform's runner only",
            )
        if step.job is not None:
            raise RunNotOffered(
                NOT_FOR_A_RUNNER,
                "a job is not offered to a person's runner: it calls no model, and a runner runs "
                "subscription runs only, whose environment holds the person's sign-in (ADR 0262 §9)",
            )
        if step.agent.image or spec.agent_image:
            raise RunNotOffered(
                NOT_FOR_A_RUNNER,
                "an agent written in code, in an image the operator named (ADR 0063), is not offered to a "
                "person's runner: an offer carries no image, and the runner would start it in its own",
            )
        if spec.sandbox_runtime in RUNTIMES_NOT_ON_A_RUNNER:
            raise RunNotOffered(
                NOT_FOR_A_RUNNER,
                f"the policy's `sandbox.runtime` is `{spec.sandbox_runtime}`: a person's machine has no such "
                "runtime class, and the run is not offered there without it (ADR 0262 §10)",
            )
        if spec.agent_isolation != "container" and not (
            spec.agent_isolation == "process" and spec.native_accepted
        ):
            raise RunNotOffered(
                NOT_FOR_A_RUNNER,
                "a person's runner runs the agent in a container of its own (docker mode, ADR 0262 §10): its "
                "native mode, the agent beside the runner, is offered only to a run placed natively "
                "under the organisation's `sandbox.personal_runner.native: accepted` (S89-51), never "
                "under the deployment's TRANIBOR_AGENT_ISOLATION",
            )
        if not spec.work_owner_user_id:
            raise RunNotOffered(
                NO_WORK_OWNER,
                "the run has no work owner: only a run of a person's own space is offered to that person's "
                "runner (ADR 0262 §8), never a shared project's",
            )
        return step

    async def start(self, spec: StageJobSpec) -> ExecRef:
        """Offer the run; start nothing, mint nothing. Replayable: a second start meets the first offer."""
        # The deployment's opt-out (`TRANIBOR_AGENT_ISOLATION=none-accepted`) accepts the platform's own
        # executors, never a member's laptop (ADR 0262 §10 and its amended ADR 0222 §2): it is not read here.
        native = spec.agent_isolation == "process" and spec.native_accepted
        if not native:
            # A native run is judged by its placement: the organisation's policy is its opt-out, which the
            # deployment's `agent_isolation` and its judgment (`refuse_unless_separate`) do not stand for.
            refuse_unless_separate(
                str(self.kind), self.capabilities, spec.model_copy(update={"agent_isolation_accepted": False})
            )
        step = self._step_a_runner_runs(spec)
        seen = await self.offers.offer(
            RunOffer(
                run_id=spec.run_id,
                project_slug=spec.project_slug,
                work_item_key=step.work_item.key,
                work_owner_user_id=str(spec.work_owner_user_id),
                api_url=spec.api_url,
                isolation=spec.agent_isolation,
                max_minutes=max(1, int(step.budget.max_minutes)),
                provider=SubscriptionProvider(spec.subscription_provider or self.provider),
                queue_minutes=spec.queue_timeout_minutes,
                # Where the run runs, and nothing else of the platform's environment: its proxies are the
                # cluster's, and a person's machine reaches none of them.
                env={ENVIRONMENT_VARIABLE: spec.environment} if spec.environment else {},
            )
        )
        if native:
            log.warning(
                "agent_isolation.none_accepted",
                run_id=spec.run_id,
                project=spec.project_slug,
                executor=str(self.kind),
                outpost=seen.outpost_id,
                setting="sandbox.personal_runner.native=accepted",
                detail="the agent runs beside the runner on the person's machine (ADR 0222, ADR 0262 §10)",
            )
        return ExecRef(
            kind=self.kind,
            name=reference(seen.outpost_id, spec.run_id),
            namespace=spec.namespace,
            run_id=spec.run_id,
        )

    async def status(self, ref: ExecRef) -> ExecStatus:
        where = located(ref)
        if where is None:
            return status_of(None)
        return status_of(await self.offers.status(*where))

    async def cancel(self, ref: ExecRef) -> None:
        """Withdraw the offer: unclaimed, no machine gets it; claimed, its machine is told to stop."""
        where = located(ref)
        if where is not None:
            await self.offers.withdraw(*where)

    async def logs(self, ref: ExecRef) -> AsyncIterator[str]:
        """A pointer, not a log: the platform reads nothing of a person's machine but what its runner posts to
        the run's journal."""
        where = located(ref)
        run_id = where[1] if where is not None else (ref.run_id or ref.name)
        place = f"outpost {where[0]}" if where is not None else "an outpost"
        yield (
            f"run {run_id} runs on a person's own runner ({place}): the platform holds no log of that "
            f"machine; what its runner reported is the run's journal (GET /api/v1/runs/{run_id}/events)"
        )


__all__ = [
    "CANCELLED",
    "CLAIMED",
    "ENDED",
    "EXPIRED",
    "LOST",
    "NOT_FOR_A_RUNNER",
    "NO_RUNNER",
    "NO_WORK_OWNER",
    "OFFERED",
    "OFFER_STATES",
    "RUNNER_LEASE_LOST",
    "OfferSeen",
    "OutpostRunExecutor",
    "RunNotOffered",
    "RunOffer",
    "RunOffers",
    "located",
    "reference",
    "status_of",
]
