# SPDX-License-Identifier: Apache-2.0
"""Where a run executes, on which credential, and for whom: the rule of placement (ADR 0262 §7-10,
ADR 0264 §2, ADR 0242 §8).

A run is placed before its model is resolved and before anything is reserved, because a run on a person's own
subscription resolves its model and spends differently (ADR 0264 §3). The orchestrator reads the facts
(`activities/placement.py`: the work owner, their runner, the effective policy) and this module decides; it
reads no database and calls nothing.

- **Whose runner.** The work owner's, never the initiator's, who may be a teammate, a token, an automation
  or a rule: the owner of the personal space the run belongs to or, in any other project (a shared one, or
  a personal installation's other project), the work item's accepted responsible person (ADR 0248 §1, §4).
  An item nobody accepted has no work owner, and no person's runner takes its run, whatever the policy says.
- **A project that is not a personal space needs the organisation's switch** (ADR 0248 §6, ADR 0264 §2): a
  run there is a subscription run, and the subscription serves such a project only where the organisation
  turned `project_subscriptions` on (`tranibor_core.project_subscriptions_switch`; off by default, its
  administrator's to turn on, ADR 0303 §3). While it is off `required` refuses
  (`project_subscriptions_off`) and `preferred` stays on the platform, as for any other obstacle.
- **`required`** takes the work owner's runner or nothing. No work owner, no runner (or a revoked one), a
  policy whose credentials leave out the subscription, a step a person's machine cannot honour: refused,
  with a sentence a person reads and a code, and never run on the platform instead. A runner that exists but
  is offline or paused is placed: the offer waits for one of its machines (ADR 0262 §6).
- **`preferred`** takes the runner when it is online and can honour the step, and waits for a claim
  `prefer_wait_minutes` at most; otherwise the platform. The platform runs on the organisation's gateway: a
  policy that lists only the subscription is refused rather than run on another credential.
- **`never`** is the platform, on the gateway.
- **On the platform, the work owner's own choice comes before the gateway** (ADR 0303 §2): a person who lent
  their subscription to the platform's executors (ADR 0297) says in their account where it serves
  (`tranibor_core.lent_choice`), and no project's policy has to list it. Nothing else stands in for that
  choice, and it stands in for nothing: the organisation's switch, the deny lists and the masking its ceiling
  requires keep the run on the gateway. An account that stopped a run is left alone for a while where its
  person chose the gateway instead (`lent_at_rest`).
- **A step that names no backend follows its work owner's subscription** (ADR 0305): a subscription is used
  through its vendor's CLI alone, so such a step, on a project whose default backend is another, runs on that
  CLI when the subscription would serve it and the project allows the CLI. The orchestrator asks this module
  both questions (`activities/stage_placement.py`); kept from it, the run says `vendor_cli_not_used`.
- **In phase A a runner takes subscription runs only, in docker mode or, by name, native** (ADR 0262 §9, §10):
  the mode follows what the runner announced; a native run is placed only under
  `sandbox.personal_runner.native: accepted` (`native_not_accepted` otherwise) and journals the opt-out
  (`placement.decided`'s `agent_isolation`). A run there is the
  vendor's own CLI on the person's sign-in, so the backend must be one (`claude-code`, for `anthropic`); the
  `google` provider is refused until a record of its own decides it (ADR 0264 §12).
- **Refused at placement, what a laptop cannot honour** (ADR 0262 §10): a `sandbox.runtime` of `gvisor` or
  `kata`; an A2A step, which calls its agent from the platform (ADR 0062); a hosted agent's container, which
  runs beside the platform's runner (ADR 0080); and `sandbox.llm_security_analyzer`, which masks secrets on
  the gateway's path, which a subscription run's model calls never cross (ADR 0084).
- **The provider's hosts** (ADR 0264 §9): a subscription run's vendor CLI reaches its provider itself, so its
  egress implies that provider's hosts (`PROVIDER_HOSTS`, `provider_hosts`), and no other run's does. A deny
  list (the instance's, the organisation's ceiling, the project's) wins over them as it wins over every
  implied host; the subscription is then refused like anything else a runner cannot honour
  (`provider_host_denied`): `required` refuses, `preferred` stays on the platform, on the gateway.

The personal posture (ADR 0242 §8) sets defaults, not the rule: `required` and `subscription`
(`effective_runner_policy`). Whether a run may use a subscription is decided here, from its place and its work
owner, never from the environment's name.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any, Final

from tranibor_contracts.enums import OutpostStatus, RunCredential, SubscriptionProvider
from tranibor_contracts.policy import PersonalRunnerPolicy

from .lent_choice import LentAccounts
from .network import covered
from .production import is_personal
from .project_subscriptions_switch import EVERY_PROJECT, OrgProjectSubscriptions

#: Where a run executes (`runs.executed_at`, the contract's `Run.executed_at`).
PLATFORM: Final = "platform"
OUTPOST_PREFIX: Final = "outpost:"

#: The words of `sandbox.personal_runner.placement`.
NEVER: Final = "never"
PREFERRED: Final = "preferred"
REQUIRED: Final = "required"

#: The modes a person's runner runs a run in (ADR 0262 §10): docker, the agent in a container of its own;
#: native, the runner a process and the agent its child. A runner serves one of them (its own policy's
#: `runs.mode`) and announces it at every poll; placement follows what it announced, and a native run is
#: placed only under the organisation's `sandbox.personal_runner.native: accepted` (S89-51).
DOCKER: Final = "docker"
NATIVE: Final = "native"
#: The policy's word for the named opt-out of ADR 0222 on a person's machine.
NATIVE_ACCEPTED: Final = "accepted"
#: Where each mode runs the agent (`StageJobSpec.agent_isolation`).
ISOLATION_OF_MODE: Final = {DOCKER: "container", NATIVE: "process"}

#: Why placement refused (`PlacementRefused.code`).
NO_WORK_OWNER: Final = "no_work_owner"
ACCEPTED_IN_ADVANCE: Final = "accepted_in_advance"
NO_PERSONAL_RUNNER: Final = "no_personal_runner"
NOT_FOR_A_RUNNER: Final = "not_for_a_runner"
PROJECT_SUBSCRIPTIONS_OFF: Final = "project_subscriptions_off"
SUBSCRIPTION_NOT_LISTED: Final = "subscription_not_listed"
GATEWAY_NOT_LISTED: Final = "gateway_not_listed"
PROVIDER_HOST_DENIED: Final = "provider_host_denied"
NATIVE_NOT_ACCEPTED: Final = "native_not_accepted"

#: Why a run that stays on the platform is not placed on its work owner's lent subscription (ADR 0297 §1):
#: the person lent none for the step's provider in this organisation.
NO_LENT_SUBSCRIPTION: Final = "no_lent_subscription"
#: They lent one and did not choose it for this project (ADR 0303 §2).
LENT_NOT_FOR_THIS_PROJECT: Final = "lent_not_for_this_project"
#: It stopped a run (signed out, at its limit) and its person chose the organisation's gateway then (§4).
LENT_AT_REST: Final = "lent_at_rest"
#: The plan is as full as its person lets the runs make it, until its window is reset (ADR 0304 §3).
LENT_RESERVED: Final = "lent_reserved"
#: The step's model is not one its provider serves: the gateway can route it, the vendor's CLI cannot (§2).
LENT_MODEL_NOT_SERVED: Final = "lent_model_not_served"
#: The policy has another backend review the code, which a subscription's one vendor cannot give (§2).
LENT_REVIEWS_ITS_OWN: Final = "lent_reviews_its_own"
#: The subscription would have served the run on its vendor's CLI, which the step, its agent, the project or
#: the platform keeps it from (ADR 0305 §2).
VENDOR_CLI_NOT_USED: Final = "vendor_cli_not_used"

#: Why a `preferred` run is placed on the platform after its last run's offer: no machine of its work owner's
#: runner claimed it within `prefer_wait_minutes`, and it was withdrawn unclaimed (#2664, ADR 0262 §9).
RUNNER_UNCLAIMED: Final = "runner_unclaimed"

#: Why `start_run` refused a run that would start somewhere else than where it was placed.
SUBSCRIPTION_NEEDS_PERSONAL_RUNNER: Final = "subscription_needs_personal_runner"
#: A run recorded on the platform, on its work owner's lent subscription, where the deployment no longer
#: serves one, or whose owner withdrew it since (ADR 0297 §4, §3): it starts on nothing else.
LENT_SUBSCRIPTIONS_OFF: Final = "lent_subscriptions_off"
LENT_SUBSCRIPTION_WITHDRAWN: Final = "lent_subscription_withdrawn"
PLACED_ON_THE_PLATFORM: Final = "placed_on_the_platform"
#: A job step is recorded on the platform and the executor here only offers runs to a person's runner.
A_JOB_HAS_NO_PLATFORM_EXECUTOR: Final = "a_job_has_no_platform_executor"

#: The vendor whose own CLI each backend is, for a run on that vendor's subscription (ADR 0264 §5). Every
#: other backend runs on the gateway only.
BACKEND_PROVIDERS: Final[dict[str, SubscriptionProvider]] = {
    "claude-code": SubscriptionProvider.ANTHROPIC,
    "gemini-cli": SubscriptionProvider.GOOGLE,
}
#: The providers placement places on in phase A (ADR 0264 §12).
PLACED_PROVIDERS: Final = frozenset({SubscriptionProvider.ANTHROPIC})
#: The hosts each provider's own CLI reaches on a subscription run, implied in that run's egress and in no
#: other run's (ADR 0264 §9). What the spike read from the pinned packages' source
#: (`packages/runner/tests/fixtures/subscription/from_source.json`, `provider_hosts.known`, S89-07); the
#: hosts beyond the model API (a token's refresh, telemetry) are for its live half to measure. A provider
#: with no entry implies nothing, and placement places none (`PLACED_PROVIDERS`).
PROVIDER_HOSTS: Final[dict[SubscriptionProvider, tuple[str, ...]]] = {
    SubscriptionProvider.ANTHROPIC: ("api.anthropic.com",),
}

#: The cost ledger's kind of a run on its work owner's own subscription (ADR 0264 §7): cost 0, unmeasured,
#: the provider named and the model marked `(subscription)`, counted by no USD cap. One definition for the
#: orchestrator, which books the line, and the API, which reports it (ADR 0099: no new import of the API).
SUBSCRIPTION_KIND: Final = "subscription"

#: The `sandbox.runtime` values a person's machine has no runtime class for.
RUNTIMES_NOT_ON_A_RUNNER: Final = frozenset({"gvisor", "kata"})

_GATEWAY = RunCredential.GATEWAY.value
_SUBSCRIPTION = RunCredential.SUBSCRIPTION.value


@dataclass(frozen=True, slots=True)
class RunnerPolicy:
    """The effective `sandbox.personal_runner` of a run: what the policy says, with the posture's defaults."""

    placement: str = NEVER
    credential: tuple[str, ...] = (_GATEWAY,)
    prefer_wait_minutes: int = 10
    native: str = "refused"


def effective_runner_policy(written: PersonalRunnerPolicy, environment: str | None) -> RunnerPolicy:
    """The policy placement reads. Outside the personal posture, what is written (the schema's defaults
    otherwise). In the personal posture (ADR 0242 §8) `required` and `subscription` stand where the policy
    holds the schema's defaults, `never` and `[gateway]`: a stored policy keeps every default it was saved
    with, so a default cannot be told from a value written, and a personal installation has no platform
    executor that `never` could run on (ADR 0242 §7). Any other value is kept."""
    placement = str(written.placement)
    credential = tuple(str(source) for source in written.credential)
    if is_personal(environment):
        if placement == NEVER:
            placement = REQUIRED
        if credential == (_GATEWAY,):
            credential = (_SUBSCRIPTION,)
    return RunnerPolicy(
        placement=placement,
        credential=credential,
        prefer_wait_minutes=int(written.prefer_wait_minutes),
        native=str(written.native),
    )


@dataclass(frozen=True, slots=True)
class RunFacts:
    """What the step asks of the place that runs it."""

    #: The backend that runs the agent (`claude-code`, `codex`, `a2a`, `hosted`, `prompt`, `code`...).
    backend: str
    #: The policy's `sandbox.runtime`.
    runtime: str = "default"
    #: A remote agent's step (A2A, ADR 0062).
    remote: bool = False
    #: A hosted agent's container beside the runner (ADR 0080).
    hosted: bool = False
    #: The policy's `sandbox.llm_security_analyzer` (ADR 0084).
    llm_guard: bool = False
    #: The gateway masks secrets, or masks or blocks personal data, in this project's calls
    #: (`policy_ceiling.guards_model_calls`); read for a lent subscription.
    guarded_calls: bool = False
    #: The organisation's ceiling requires it (`policy_ceiling.requires_guarded_calls`): no choice of the
    #: person's, nor the organisation's own switch, lifts it for a lent subscription (ADR 0303 §3).
    guard_required: bool = False
    #: Why the step's model cannot run on a subscription of its provider; None when it can.
    lent_model_refusal: str | None = None
    #: A review the policy wants from another backend than the one that wrote the code, which is this one.
    reviews_its_own: bool = False
    #: The run's deny list: the instance's, the organisation's ceiling and the project's, merged
    #: (`EffectiveNetwork.deny`). A subscription whose provider's host it covers is refused (ADR 0264 §9).
    denied_hosts: tuple[str, ...] = ()
    #: A deterministic job step (ADR 0056): no model, no vendor CLI, no credential. It runs on the platform
    #: whatever the policy lists, since it uses no subscription (ADR 0262 §7).
    job: bool = False
    #: The work owner accepted the work item through an agreement made in advance (ADR 0404 §4): their lent
    #: subscription may serve the run, their machine does not take it.
    accepted_in_advance: bool = False


@dataclass(frozen=True, slots=True)
class RunnerSeen:
    """The work owner's runner, as placement reads it: its id, its `OutpostStatus` and whether one of its
    machines polled within the poll window (`services.outposts.presence`)."""

    outpost_id: str
    status: str
    online: bool
    #: The modes its machines last announced (`docker`, `native`); empty for a runner that announced none,
    #: which is a docker runner (the only mode there was).
    modes: tuple[str, ...] = ()

    @property
    def native_only(self) -> bool:
        """It runs natively and in no Docker: an offer of any other isolation would wait for a machine that
        never claims it."""
        return NATIVE in self.modes and DOCKER not in self.modes


@dataclass(frozen=True, slots=True)
class Placement:
    """Where the run executes, on which credential, and for whom. Recorded on the run's row beside its chain
    (`runs.executed_at`, `credential`, `work_owner_user_id`, `on_behalf_of`) and journaled
    (`placement.decided`); never in `StageInput` (ADR 0264 §1)."""

    executed_at: str
    credential: RunCredential
    #: The person whose run it is (ADR 0248 §1); recorded wherever the run executes. None when nobody owns it.
    work_owner_user_id: str | None
    #: The effective `sandbox.personal_runner.placement` that decided.
    policy: str
    #: Why here, in a sentence a person reads.
    why: str
    #: `docker` or `native` on a person's runner; None on the platform.
    mode: str | None = None
    #: The vendor whose sign-in the run uses: a subscription run's only.
    provider: SubscriptionProvider | None = None
    #: How long the offer waits for a claim, at most: a `preferred` run's `prefer_wait_minutes`. None: the
    #: run's queue bound.
    queue_minutes: int | None = None
    #: For whom the run acts (ADR 0248 §1): `responsible:<id>`, `delegation:<id>`, `initiator:<id>` or None.
    on_behalf_of: str | None = None
    #: What stood in the way of the runner, for a `preferred` run kept on the platform.
    passed_over: tuple[str, ...] = field(default_factory=tuple)
    #: What kept a run on the gateway off the subscription its work owner lent for this backend's vendor, as
    #: codes and sentences; empty when they lent none, or when the run is on it.
    off_the_lent_one: tuple[tuple[str, str], ...] = ()

    @property
    def outpost_id(self) -> str | None:
        return outpost_of(self.executed_at)

    @property
    def isolation(self) -> str | None:
        """Where the agent runs: `container` in docker mode, `process` in native mode; None elsewhere."""
        return ISOLATION_OF_MODE.get(self.mode or "")

    @property
    def subscription(self) -> bool:
        return self.credential is RunCredential.SUBSCRIPTION

    @property
    def lent(self) -> bool:
        """On the platform's executor, on its work owner's lent subscription (ADR 0297)."""
        return self.subscription and self.executed_at == PLATFORM

    def journal(self) -> dict[str, Any]:
        """The run's `placement.decided` line (ADR 0262 §7's `run.placement`): what was decided and why, no
        secret, no address."""
        line: dict[str, Any] = {
            "executed_at": self.executed_at,
            "credential": self.credential.value,
            "placement": self.policy,
            "mode": self.mode,
            "provider": self.provider.value if self.provider is not None else None,
            "work_owner_user_id": self.work_owner_user_id,
            "on_behalf_of": self.on_behalf_of,
            "queue_minutes": self.queue_minutes,
            "why": self.why,
        }
        if self.mode == NATIVE:
            # The named opt-out of ADR 0222, journaled for each native run beside where it ran: the agent
            # shares the runner's process owner, and nothing observes its egress (ADR 0262 §10, §12).
            line["agent_isolation"] = {
                "isolation": "process",
                "none_accepted": True,
                "accepted_by": "sandbox.personal_runner.native",
                "egress": "not observed",
            }
        return line


class PlacementRefused(Exception):  # noqa: N818 - a decision at placement, not a failure
    """The run is placed nowhere: `code` says why, the message says it to a person."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def outpost_of(executed_at: str | None) -> str | None:
    """The outpost a place names, None for the platform (or a run placed before placement was recorded)."""
    if not executed_at or not executed_at.startswith(OUTPOST_PREFIX):
        return None
    return executed_at.removeprefix(OUTPOST_PREFIX) or None


def provider_of(backend: str | None) -> SubscriptionProvider | None:
    """The vendor whose own CLI the backend is, None for any other backend."""
    return BACKEND_PROVIDERS.get(str(backend or ""))


def vendor_clis() -> tuple[str, ...]:
    """The backends a run on a person's subscription may use: the vendors' own CLIs placement places on."""
    return tuple(name for name, provider in BACKEND_PROVIDERS.items() if provider in PLACED_PROVIDERS)


def provider_hosts(
    credential: RunCredential | str | None, provider: SubscriptionProvider | str | None
) -> tuple[str, ...]:
    """The hosts a run's egress implies for its model provider (ADR 0264 §9): its provider's own, for a run on
    a subscription; nothing for any other run, a gateway run's model calls crossing the gateway. The
    orchestrator writes them into the run's `Permissions` and the API tells the egress proxy
    (`services/network.py`); every deny list still wins over them."""
    if credential != _SUBSCRIPTION or provider is None:
        return ()
    try:
        known = SubscriptionProvider(provider)
    except ValueError:
        return ()
    return PROVIDER_HOSTS.get(known, ())


def denied_provider_hosts(facts: RunFacts) -> list[tuple[str, str]]:
    """Each host of the step's provider that the run's deny list covers, with the pattern that covers it."""
    hosts = provider_hosts(RunCredential.SUBSCRIPTION, provider_of(facts.backend))
    found: list[tuple[str, str]] = []
    for host in hosts:
        pattern = covered(host, facts.denied_hosts)
        if pattern is not None:
            found.append((host, pattern))
    return found


def not_for_a_runner(facts: RunFacts) -> list[str]:
    """What keeps the step off a person's runner, each naming the field or the step that asks it: empty
    when a runner can run it on its owner's subscription."""
    return not_for_a_subscription(facts, on_a_runner=True)


def not_for_a_subscription(facts: RunFacts, *, on_a_runner: bool) -> list[str]:
    """What keeps the step off a person's subscription, at their runner or, lent, on the platform
    (`on_a_runner` false, ADR 0297 §1): the same reasons, without the runtime class, which a platform pod
    has and a person's machine has not."""
    reasons: list[str] = []
    if facts.remote:
        reasons.append("an A2A step calls its remote agent from the platform (ADR 0062)")
    elif facts.hosted:
        reasons.append("a hosted agent's container runs beside the platform's runner only (ADR 0080)")
    else:
        provider = provider_of(facts.backend)
        if provider is None:
            reasons.append(
                f"the backend `{facts.backend}` is no vendor's own CLI: a run on a person's subscription is "
                "the vendor's CLI on their sign-in (`claude-code`, ADR 0264 §5)"
            )
        elif provider not in PLACED_PROVIDERS:
            reasons.append(
                f"the `{provider.value}` provider is refused until a record decides how its sign-in may be "
                "used (ADR 0264 §12)"
            )
    if on_a_runner and facts.runtime in RUNTIMES_NOT_ON_A_RUNNER:
        reasons.append(
            f"`sandbox.runtime` is `{facts.runtime}`: a person's machine has no such runtime class "
            "(ADR 0262 §10)"
        )
    if facts.llm_guard:
        reasons.append(
            "`sandbox.llm_security_analyzer` masks secrets on the gateway's path, and a subscription run's "
            "model calls do not cross the gateway (ADR 0084, ADR 0264 §5): the policy turns it on; write "
            "`sandbox.llm_security_analyzer: false` in the project's policy to place runs on the runner "
            "(the organisation's ceiling refuses it where it requires secret masking)"
        )
    elif on_a_runner and facts.guarded_calls:
        # Personal data masked or blocked (`content.pii`, ADR 0257 §7) is the gateway's too: a run on the
        # runner would send the model what the policy masks (#3175). On the platform, a lent subscription
        # weighs it with the person's and the organisation's choices instead (`_lent_obstacles`).
        reasons.append(
            "`content.pii` masks or blocks personal data on the gateway's path, and a subscription run's "
            "model calls do not cross the gateway (ADR 0257 §7, ADR 0264 §5): the project's or the "
            "organisation's policy turns it on; with `content.pii.mode: off` in the project's policy, where "
            "the organisation's ceiling allows it, runs are placed on the runner"
        )
    return reasons


def _obstacles(
    policy: RunnerPolicy,
    work_owner: str | None,
    owner_name: str,
    runner: RunnerSeen | None,
    facts: RunFacts,
    shared: bool,
    project_subscriptions: bool,
) -> list[tuple[str, str]]:
    """What stands between the run and its work owner's runner, in the order a person fixes it."""
    found: list[tuple[str, str]] = []
    if work_owner is None:
        found.append(
            (
                NO_WORK_OWNER,
                (
                    "nobody accepted the work item, and only the person who accepted it has a runner that "
                    "takes its run, never its initiator's or a teammate's: take charge of it, accept it, "
                    "and rerun the stage (ADR 0248 §4)"
                    if shared
                    else "the run has no work owner, and no person's runner takes it (ADR 0262 §8)"
                ),
            )
        )
    if shared and not project_subscriptions:
        found.append(
            (
                PROJECT_SUBSCRIPTIONS_OFF,
                "a person's subscription serves a project that is not a personal space only under the "
                "organisation's switch `project_subscriptions`, which is off (ADR 0264 §2, ADR 0248 §6)",
            )
        )
    if work_owner is not None and facts.accepted_in_advance:
        found.append(
            (
                ACCEPTED_IN_ADVANCE,
                f"{owner_name} accepted this work item in advance or through a token, which does not lend "
                "their machine: they accept it themself on its page, and the stage is rerun (ADR 0404 §4, "
                "ADR 0405)",
            )
        )
    elif work_owner is not None and (runner is None or runner.status == OutpostStatus.REVOKED.value):
        revoked = " (it was revoked)" if runner is not None else ""
        found.append(
            (
                NO_PERSONAL_RUNNER,
                f"{owner_name} has no runner in this organisation{revoked}: they enrol one from My runners "
                "(`/me/runners`), and the run is never given to another person's runner",
            )
        )
    if _SUBSCRIPTION not in policy.credential:
        found.append(
            (
                SUBSCRIPTION_NOT_LISTED,
                "a person's runner takes subscription runs only (ADR 0262 §9): "
                "`sandbox.personal_runner.credential` does not list `subscription`",
            )
        )
    reasons = not_for_a_runner(facts)
    if reasons:
        found.append((NOT_FOR_A_RUNNER, "; ".join(reasons)))
    if runner is not None and runner.native_only and policy.native != NATIVE_ACCEPTED:
        found.append(
            (
                NATIVE_NOT_ACCEPTED,
                f"{owner_name}'s runner runs natively (the agent beside the runner, on their machine, with "
                "no wall and no observed egress) and `sandbox.personal_runner.native` is not `accepted`: the "
                "organisation names that opt-out, never the person's machine alone (ADR 0222, ADR 0262 §10)",
            )
        )
    denied = denied_provider_hosts(facts)
    if denied:
        hosts = ", ".join(f"`{host}` (denied by `{pattern}`)" for host, pattern in denied)
        found.append(
            (
                PROVIDER_HOST_DENIED,
                f"the provider's host {hosts} is in the run's deny list (the instance's, the organisation's "
                "ceiling or the project's `sandbox.network.deny_domains`): a run on a person's subscription "
                "reaches its provider itself, and a deny list wins over it (ADR 0264 §9)",
            )
        )
    return found


def _subscription_first(policy: RunnerPolicy) -> bool:
    """The policy lists `subscription`, and before `gateway` when it lists both: a run that stays on the
    platform says then why it is not on its work owner's lent subscription, even when they lent none. It
    decides no more than that: the person's own choice places the run (ADR 0303 §2, amending ADR 0297 §1)."""
    listed = policy.credential
    if _SUBSCRIPTION not in listed:
        return False
    return _GATEWAY not in listed or listed.index(_SUBSCRIPTION) < listed.index(_GATEWAY)


def _lent_obstacles(
    work_owner: str | None,
    owner_name: str,
    facts: RunFacts,
    shared: bool,
    project_subscriptions: OrgProjectSubscriptions | None,
    lent: LentAccounts,
) -> list[tuple[str, str]]:
    """What stands between a run that stays on the platform and its work owner's lent subscription, in the
    order a person fixes it (ADR 0297 §1, ADR 0303 §2-§4)."""
    found: list[tuple[str, str]] = []
    if work_owner is None:
        found.append(
            (
                NO_WORK_OWNER,
                "the run has no work owner, and a lent subscription serves its own person's runs only "
                "(ADR 0297 §2)",
            )
        )
    if shared and not project_subscriptions:
        found.append(
            (
                PROJECT_SUBSCRIPTIONS_OFF,
                "a person's subscription serves a project that is not a personal space only under the "
                "organisation's switch `project_subscriptions`, which is off (ADR 0264 §2, ADR 0248 §6)",
            )
        )
    # What the project's policy has the gateway mask or block yields to the person's choice in their own
    # space, and to the organisation's `every_project` in a project; what its ceiling requires, to nothing.
    accepted = not shared or project_subscriptions == EVERY_PROJECT
    masked = facts.guarded_calls and (facts.guard_required or not accepted)
    reasons = not_for_a_subscription(replace(facts, llm_guard=False), on_a_runner=False)
    if masked:
        reasons.append(_masked_on_the_gateway(facts))
    if reasons:
        found.append((NOT_FOR_A_RUNNER, "; ".join(reasons)))
    provider = provider_of(facts.backend)
    if facts.lent_model_refusal is not None:
        found.append((LENT_MODEL_NOT_SERVED, facts.lent_model_refusal))
    if facts.reviews_its_own:
        found.append(
            (
                LENT_REVIEWS_ITS_OWN,
                f"the policy has another backend than `{facts.backend}` review what `{facts.backend}` wrote "
                "(`review.cross_backend`), and a subscription is one vendor's",
            )
        )
    choice = lent.choices.get(provider.value) if provider is not None else None
    if work_owner is not None and provider is not None and choice is None:
        found.append(
            (
                NO_LENT_SUBSCRIPTION,
                f"{owner_name} lent no `{provider.value}` subscription to the platform in this "
                'organisation (their account, "My AI accounts")',
            )
        )
    if choice is not None and not choice.covers(lent.project_id, shared=shared):
        found.append(
            (
                LENT_NOT_FOR_THIS_PROJECT,
                f"{owner_name} did not choose their subscription for this project (their account, "
                '"My AI accounts")',
            )
        )
    if choice is not None and choice.resting(lent.now):
        found.append(
            (
                LENT_AT_REST,
                f"{owner_name}'s subscription stopped a run (`{choice.stopped_reason}`), and they chose the "
                "organisation's gateway until it answers again",
            )
        )
    if choice is not None and choice.reserved(lent.now) is not None:  # no figure: the project reads this
        found.append(
            (
                LENT_RESERVED,
                f"{owner_name} keeps what is left of their plan for themselves until it is reset, which "
                "their account says (My AI accounts)",
            )
        )
    denied = denied_provider_hosts(facts)
    if denied:
        hosts = ", ".join(f"`{host}` (denied by `{pattern}`)" for host, pattern in denied)
        found.append(
            (
                PROVIDER_HOST_DENIED,
                f"the provider's host {hosts} is in the run's deny list: a run on a person's subscription "
                "reaches its provider itself, and a deny list wins over it (ADR 0264 §9)",
            )
        )
    return found


#: Why a code session asked for the person's own lent account is refused for the project's masking: the
#: project's policy has the gateway mask secrets or personal data, which a session on a subscription never
#: crosses (ADR 0344 §3). The code `_lent_obstacles` gives the same reason as a run's, `not_for_a_runner`.
MASKING_REQUIRED: Final = "masking_required"
#: The obstacles of a run that do not apply to a code session: the person is the session's own, never a
#: work owner a run needs; the model and the reserve are the vendor CLI's and the person's, which the
#: platform neither serves nor holds back; the provider's hosts are reached from the person's machine.
_RUN_ONLY: Final = frozenset(
    {NO_WORK_OWNER, LENT_RESERVED, LENT_MODEL_NOT_SERVED, LENT_REVIEWS_ITS_OWN, PROVIDER_HOST_DENIED}
)


def code_session_obstacles(
    *,
    person: str,
    person_name: str,
    backend: str,
    facts: RunFacts,
    shared: bool,
    project_subscriptions: OrgProjectSubscriptions | None,
    lent: LentAccounts,
) -> list[tuple[str, str]]:
    """What stands between a person's code session and their own lent account, in the order they fix it (ADR
    0344 §3): the lent account's obstacles of a run that stays on the platform (`_lent_obstacles`) without
    the ones only a run has (`_RUN_ONLY`: no work owner, the person's reserve, the step's model, the review
    by another backend, the provider's hosts). What the project's masking keeps off it is `masking_required`.
    Empty: the account serves. `backend` is the vendor CLI the tool is (`claude-code`)."""
    found = _lent_obstacles(
        person, person_name, replace(facts, backend=backend), shared, project_subscriptions, lent
    )
    return [
        (MASKING_REQUIRED if code == NOT_FOR_A_RUNNER else code, why)
        for code, why in found
        if code not in _RUN_ONLY
    ]


#: The tool of a code session that is the vendor's own CLI, and so the one a subscription may serve; the
#: other tool (`opencode`) is never on a subscription (ADR 0344 §3, ADR 0264 §5).
CODE_SESSION_VENDOR_TOOLS: Final = frozenset({"claude-code"})
#: Why a code session asked to be on the person's own account for a tool that is not the vendor's CLI.
SUBSCRIPTION_NOT_FOR_TOOL: Final = "subscription_not_for_tool"


@dataclass(frozen=True, slots=True)
class CodeCredential:
    """Which credential a code session has (ADR 0344 §3): `gateway` (the organisation's key), `subscription`
    (the person's lent account: no key, the vendor CLI's own sign-in) or `None` when the person asked for
    their own account and it does not serve, `obstacles` saying why (code, sentence), in the order they fix
    it. `obstacles` is also what kept a session that asked for no credential on the gateway."""

    credential: str | None
    provider: str | None = None
    obstacles: tuple[tuple[str, str], ...] = ()


def code_session_credential(
    *,
    tool: str,
    asked: str | None,
    person: str,
    person_name: str,
    facts: RunFacts,
    shared: bool,
    project_subscriptions: OrgProjectSubscriptions | None,
    lent: LentAccounts,
) -> CodeCredential:
    """The credential of a person's code session: the organisation's by default, the person's own lent account
    instead when all of these hold: the tool is the vendor's CLI, the person lent that vendor's account,
    their choice covers the project, it is not at rest, and the organisation's switch opens the project (the
    masking rule of ADR 0303 unchanged). `asked` is `organisation`, `personal` or None (the rule decides). The
    share a person keeps of their plan for themself does not apply: the session is their own use."""
    if asked == "organisation":
        return CodeCredential("gateway")
    if tool not in CODE_SESSION_VENDOR_TOOLS:
        if asked == "personal":
            why = (
                f"`{tool}` is not the vendor's own CLI: a subscription is used through the vendor's CLI only"
            )
            return CodeCredential(None, None, ((SUBSCRIPTION_NOT_FOR_TOOL, why),))
        return CodeCredential("gateway")
    backend = "claude-code"
    obstacles = tuple(
        code_session_obstacles(
            person=person,
            person_name=person_name,
            backend=backend,
            facts=facts,
            shared=shared,
            project_subscriptions=project_subscriptions,
            lent=lent,
        )
    )
    provider = provider_of(backend)
    if not obstacles and provider is not None:
        return CodeCredential("subscription", provider.value)
    return CodeCredential(None if asked == "personal" else "gateway", None, obstacles)


def _masked_on_the_gateway(facts: RunFacts) -> str:
    """Why a project that masks secrets keeps its runs off a lent subscription, and who can change it."""
    why = (
        "the project masks secrets (`sandbox.llm_security_analyzer`, ADR 0084) or guards personal data "
        "(`content.pii`, ADR 0257) on the gateway's path, which a subscription run's model calls do not cross"
    )
    if facts.guard_required:
        return f"{why}, and the organisation's policy ceiling requires it"
    return (
        f"{why}; the organisation's administrator decides whether a person's subscription serves such a "
        "project (`project_subscriptions: every_project`)"
    )


def _said(obstacles: Iterable[tuple[str, str]]) -> str:
    return "; ".join(f"`{code}`: {why}" for code, why in obstacles)


def decide(  # noqa: PLR0913 - keyword-only facts, each named by its caller
    *,
    policy: RunnerPolicy,
    work_owner: str | None,
    owner_name: str,
    runner: RunnerSeen | None,
    facts: RunFacts,
    shared: bool = False,
    project_subscriptions: OrgProjectSubscriptions | None = None,
    lent: LentAccounts | None = None,
    unclaimed: bool = False,
) -> Placement:
    """The run's place. `shared`: the project is not a personal space, so its subscription runs need the
    organisation's switch (`project_subscriptions`, its choice of projects). `lent`: what the work owner lent
    to the platform's executors and chose for it (ADR 0297, ADR 0303 §2); None where the deployment serves
    none, and nothing is then read or said of a lent subscription: every run is placed as it was before.
    `unclaimed`: the step's last run was offered to the work owner's runner under `preferred` and withdrawn
    unclaimed at `prefer_wait_minutes` (#2664): this one goes to the platform, as `preferred` says.
    `PlacementRefused` when it has no place: never the platform for a run that `required` a runner, never a
    credential the policy does not list, but for the subscription its own person chose. See the module."""

    def on_the_platform(why: str, passed_over: tuple[str, ...] = ()) -> Placement:
        not_lent = ""
        off_the_lent_one: tuple[tuple[str, str], ...] = ()
        provider = provider_of(facts.backend)
        lent_one = lent is not None and provider is not None and provider.value in lent.choices
        if lent is not None and (lent_one or _subscription_first(policy)):
            obstacles = _lent_obstacles(work_owner, owner_name, facts, shared, project_subscriptions, lent)
            if not obstacles:
                return Placement(
                    executed_at=PLATFORM,
                    credential=RunCredential.SUBSCRIPTION,
                    work_owner_user_id=work_owner,
                    policy=policy.placement,
                    why=f"{why}; on the platform, on {owner_name}'s own subscription, which they lent to it",
                    provider=provider,
                    passed_over=passed_over,
                )
            off_the_lent_one = tuple(obstacles) if lent_one else ()
            not_lent = f"; not on a lent subscription: {_said(obstacles)}"
            passed_over = (*passed_over, *(code for code, _ in obstacles if code not in passed_over))
        if _GATEWAY not in policy.credential:
            raise PlacementRefused(
                GATEWAY_NOT_LISTED,
                f"`{GATEWAY_NOT_LISTED}`: {why}, and the platform runs a run on the organisation's "
                "gateway, which `sandbox.personal_runner.credential` does not list; a subscription is used "
                "on the work owner's own runner, or on the platform when they lent it (ADR 0264 §2, "
                f"ADR 0297){not_lent}",
            )
        return Placement(
            executed_at=PLATFORM,
            credential=RunCredential.GATEWAY,
            work_owner_user_id=work_owner,
            policy=policy.placement,
            why=f"{why}{not_lent}",
            passed_over=passed_over,
            off_the_lent_one=off_the_lent_one,
        )

    if facts.job:
        # A job uses no credential: neither the gateway's nor a subscription. It is placed on the platform
        # under every policy, `required` included, and recorded there for its work owner (ADR 0262 §7).
        return Placement(
            executed_at=PLATFORM,
            credential=RunCredential.GATEWAY,
            work_owner_user_id=work_owner,
            policy=policy.placement,
            why="a job step has no model and no credential: it runs on the platform, never on a subscription",
        )
    if policy.placement not in {PREFERRED, REQUIRED}:
        return on_the_platform("`sandbox.personal_runner.placement` is `never`")
    if unclaimed and policy.placement == PREFERRED:
        return on_the_platform(
            f"`preferred`, and no machine of {owner_name}'s runner claimed the step's last run within "
            f"`prefer_wait_minutes` ({policy.prefer_wait_minutes} min): it was withdrawn unclaimed",
            (RUNNER_UNCLAIMED,),
        )
    obstacles = _obstacles(
        policy, work_owner, owner_name, runner, facts, shared, project_subscriptions is not None
    )
    if obstacles:
        if policy.placement == REQUIRED:
            code = obstacles[0][0]
            raise PlacementRefused(
                code,
                "`sandbox.personal_runner.placement` is `required` and the run cannot go to its work "
                f"owner's runner: {_said(obstacles)}. It is not run on the platform instead.",
            )
        return on_the_platform(
            f"`preferred`, and the run cannot go to its work owner's runner: {_said(obstacles)}",
            tuple(code for code, _ in obstacles),
        )
    assert runner is not None and work_owner is not None  # `_obstacles` said so
    if policy.placement == PREFERRED and not (runner.online and runner.status == OutpostStatus.ACTIVE.value):
        return on_the_platform(f"`preferred`, and {owner_name}'s runner is not online", ("runner_offline",))
    waits = "" if runner.online else f"; it waits for one of {owner_name}'s machines"
    return Placement(
        executed_at=f"{OUTPOST_PREFIX}{runner.outpost_id}",
        credential=RunCredential.SUBSCRIPTION,
        work_owner_user_id=work_owner,
        policy=policy.placement,
        why=f"`{policy.placement}`: on {owner_name}'s runner, on their own subscription{waits}",
        mode=NATIVE if runner.native_only else DOCKER,
        provider=provider_of(facts.backend),
        queue_minutes=policy.prefer_wait_minutes if policy.placement == PREFERRED else None,
    )


def refusal_at_start(
    *, executed_at: str | None, credential: str | None, claims: bool, job: bool = False
) -> tuple[str, str] | None:
    """Why the executor that would take a run cannot start it where it was placed, None when it can. `claims`:
    that executor offers its runs to a person's runner, whose machine claims them (the `claim` capability,
    ADR 0262 §4). `job`: a deterministic job step, recorded on the platform, with no model or credential
    for a runner to honour: with such an executor it has nowhere to start (a personal installation's executor
    is the outpost's alone, ADR 0242 §6). A run placed before placement was recorded is not judged."""
    # A subscription run recorded with no place is one placed before places were recorded: on a runner.
    on_a_runner = outpost_of(executed_at) is not None or (
        credential == _SUBSCRIPTION and executed_at != PLATFORM
    )
    if on_a_runner and not claims:
        return (
            SUBSCRIPTION_NEEDS_PERSONAL_RUNNER,
            "the run was placed on its work owner's runner, on their own subscription, and the executor that "
            "would take it here is the platform's: a run placed on a person's runner is never started on the "
            "platform instead (ADR 0262 §9, ADR 0264 §2)",
        )
    if executed_at == PLATFORM and claims and job:
        return (
            A_JOB_HAS_NO_PLATFORM_EXECUTOR,
            "a personal installation has no platform executor for a job step: the job is recorded on the "
            "platform, and the only executor here offers its runs to a person's runner, which runs a model "
            "step on their subscription, never a job",
        )
    if executed_at == PLATFORM and claims:
        return (
            PLACED_ON_THE_PLATFORM,
            "the run was placed on the platform, on the organisation's gateway or on a subscription its "
            "work owner lent to the platform, and the executor that "
            "would take it here offers runs to a person's runner, which runs them on that person's "
            "subscription: it is not offered there instead",
        )
    return None


__all__ = [
    "ACCEPTED_IN_ADVANCE",
    "A_JOB_HAS_NO_PLATFORM_EXECUTOR",
    "BACKEND_PROVIDERS",
    "DOCKER",
    "GATEWAY_NOT_LISTED",
    "ISOLATION_OF_MODE",
    "LENT_AT_REST",
    "LENT_MODEL_NOT_SERVED",
    "LENT_NOT_FOR_THIS_PROJECT",
    "LENT_RESERVED",
    "LENT_REVIEWS_ITS_OWN",
    "LENT_SUBSCRIPTIONS_OFF",
    "LENT_SUBSCRIPTION_WITHDRAWN",
    "NATIVE",
    "NATIVE_ACCEPTED",
    "NATIVE_NOT_ACCEPTED",
    "NEVER",
    "NOT_FOR_A_RUNNER",
    "NO_LENT_SUBSCRIPTION",
    "NO_PERSONAL_RUNNER",
    "NO_WORK_OWNER",
    "OUTPOST_PREFIX",
    "PLACED_ON_THE_PLATFORM",
    "PLACED_PROVIDERS",
    "PLATFORM",
    "PREFERRED",
    "PROJECT_SUBSCRIPTIONS_OFF",
    "PROVIDER_HOSTS",
    "PROVIDER_HOST_DENIED",
    "REQUIRED",
    "RUNNER_UNCLAIMED",
    "RUNTIMES_NOT_ON_A_RUNNER",
    "SUBSCRIPTION_NEEDS_PERSONAL_RUNNER",
    "SUBSCRIPTION_NOT_LISTED",
    "VENDOR_CLI_NOT_USED",
    "Placement",
    "PlacementRefused",
    "RunFacts",
    "RunnerPolicy",
    "RunnerSeen",
    "decide",
    "denied_provider_hosts",
    "effective_runner_policy",
    "not_for_a_runner",
    "not_for_a_subscription",
    "outpost_of",
    "provider_hosts",
    "provider_of",
    "refusal_at_start",
]
