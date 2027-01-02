# SPDX-License-Identifier: Apache-2.0
"""Execution activities of a step: launch the run, await it, abandon it.

This is the half of `stage` that talks to the executor (Tekton, Kubernetes Job, local Docker,
fake); all idempotent by `run_id`. The preparation (model, key, context) stays in `stage`, the
outcome (cost, result, findings) in `outcome`.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Sequence
from datetime import timedelta
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import structlog
from sqlalchemy import JSON, not_, or_, select
from temporalio import activity
from temporalio.exceptions import ApplicationError
from tranibor_adapters.base import CLAIM
from tranibor_adapters.errors import ConfigurationError, RuntimeClassRefusedError
from tranibor_adapters.executor.log_archive import archive_run_logs
from tranibor_api.db.models import Run, RunEvent, WorkItem
from tranibor_api.db.session import limit_to_organisations, release_connection
from tranibor_api.security import mint_run_token
from tranibor_api.services import admission_facts, lent_subscriptions, persist_event
from tranibor_contracts import EventType, StageInput, StageResult, StageStatus, wire
from tranibor_contracts.enums import RunCredential
from tranibor_contracts.open_lists import STORED
from tranibor_core import ExecRef, ExecStatus, StageJobSpec, telemetry, utcnow
from tranibor_core.admission_order import AdmissionClass, Slot
from tranibor_core.agent_isolation import AGENT_ISOLATION_ACCEPT_ENV, NONE_ACCEPTED
from tranibor_core.domain import (
    LENT_SUBSCRIPTION_ENV,
    NODE_LOST,
    QUEUE_TIMEOUT,
    RUN_CREDENTIAL_ENV,
    RUN_PLACE_ENV,
    RUN_PROVIDER_ENV,
    WAITING_CAPACITY,
    SandboxService,
)
from tranibor_core.exit_codes import PLATFORM_ERROR, Exit
from tranibor_core.hosted import agent_container
from tranibor_core.images import image_wait_said
from tranibor_core.make import CPU as MAKE_CPU
from tranibor_core.make import JOB_IMAGE as MAKE_IMAGE
from tranibor_core.make import MEMORY as MAKE_MEMORY
from tranibor_core.make import closed_job
from tranibor_core.placement import (
    LENT_SUBSCRIPTION_WITHDRAWN,
    LENT_SUBSCRIPTIONS_OFF,
    PLATFORM,
    provider_of,
    refusal_at_start,
)
from tranibor_core.production import ENVIRONMENT_VARIABLE
from tranibor_core.redaction import REDACTED
from tranibor_core.run_closure import close_run, status_of
from tranibor_core.runtime_class import pod_runtime_class
from tranibor_core.sandbox_services import declared, offered, step_environment
from tranibor_core.subscription_stop import disowned

from ..config import get_settings
from ..gitops import PRIVATE_RANGES
from .base import db, followed_on_its_queue, project_bundle, without_secrets
from .outcome import close_run_spend
from .placement import JOB_BACKEND, on_a_lent_subscription, placed_mode, placed_on_a_runner, start_facts
from .remote import mint_remote_token
from .run_key import adopt_queued_run_key, mint_run_key, renew_queued_run_key, revoke
from .run_phases import admitted_at_start, note_admission
from .stage_backend import pulled_from_mirror

logger = structlog.get_logger("choregos.execution")

#: The `ApplicationError` type of an executor that refuses a run on its configuration: not retried.
START_REFUSED = "executor_configuration_refused"


def _runner_namespace(settings: Any, slug: str) -> str:
    """Where the pods of a project's agent live. A single rule, read everywhere."""
    return str(settings.runner_namespace_pattern).format(slug=slug)


def hosts_to_reach_directly(settings: Any) -> list[str]:
    """The hosts the runner must reach WITHOUT going through the egress proxy.

    They are not guessed hosts: they are the ones the platform itself gives it: the internal API's
    callback URL, the model gateway, the memory. Reading them here makes the promise of `NO_PROXY`
    true by construction instead of resting on a suffix.

    The suffix was not enough. `.svc` covers `choregos-api.choregos.svc`, NOT `choregos-api`, and
    that is precisely the short form the platform builds itself (`callback_url` ->
    `http://choregos-api:8000`). On the dev tenant on 2026-09-27, the runner's first call, fetching
    its `StageInput`, therefore went to an egress proxy that did not exist in that namespace, and
    died on "Name or service not known". The message named neither the URL nor the proxy: the
    runner concluded "StageInput not found".
    """
    hosts: list[str] = []
    for url in (
        getattr(settings, "callback_url", ""),
        getattr(settings, "gateway_url", ""),
        getattr(settings, "memory_url", ""),
    ):
        host = urlsplit(str(url or "")).hostname
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def sandbox_services(
    settings: Any, config: Any, run_id: str, step: Sequence[str] | None = None
) -> list[SandboxService]:
    """The services the run's pod starts (ADR 0312 §2): what its project declares, and its step for itself
    (amendment of 2026-12-22), that the deployment offers. One the deployment does not offer is not started;
    the run goes on without it, and its evidence says which tests it could not run (§1)."""
    wanted = declared(list(getattr(getattr(config, "sandbox", None), "services", None) or []), step or [])
    if not wanted:
        return []
    services, missing = offered(
        wanted,
        dict(getattr(settings, "sandbox_service_images", None) or {}),
        cpu=str(getattr(settings, "sandbox_service_cpu", "500m")),
        memory=str(getattr(settings, "sandbox_service_memory", "512Mi")),
    )
    if missing:
        logger.warning("sandbox.services_not_offered", run_id=run_id, services=missing)
    return services


def runner_environment(settings: Any, namespace: str) -> dict[str, str]:
    """The environment of an agent pod: what the deployment passes, its `TRANIBOR_ENV`, plus the egress proxy.

    `git`, `pip`, `npm`, `uv` and the agent read `HTTP_PROXY`/`HTTPS_PROXY`; `NO_PROXY` keeps the
    cluster's traffic (internal API, gateway, memory) direct: the proxy only serves to get out.
    Without `runner_egress_proxy`, nothing is added.
    """
    env = dict(settings.runner_env)
    # Where the run runs: the runner refuses the fakes in staging and prod (S80-03), and it can only
    # tell from this. The deployment's value wins over one written in `TRANIBOR_RUNNER_ENV`.
    environment = str(getattr(settings, "env", "") or "")
    if environment:
        env[ENVIRONMENT_VARIABLE] = environment
    # The opt-out travels with the environment: the runner refuses `process` in staging and prod too, and
    # must find the acceptance beside the `TRANIBOR_ENV` that makes it ask (ADR 0222).
    if str(getattr(settings, "agent_isolation", "") or "") == NONE_ACCEPTED:
        env[AGENT_ISOLATION_ACCEPT_ENV] = NONE_ACCEPTED
    if str(getattr(settings, "runner_egress_auth", "") or "") == "run":
        # The runner adds the run id and token to the proxy URL itself, before any child starts.
        env["TRANIBOR_EGRESS_AUTH"] = "run"
    proxy = str(getattr(settings, "runner_egress_proxy", "") or "").format(namespace=namespace)
    if proxy:
        env.setdefault("HTTP_PROXY", proxy)
        env.setdefault("HTTPS_PROXY", proxy)
        env.setdefault(
            "NO_PROXY",
            ",".join(
                (
                    "localhost",
                    "127.0.0.1",
                    ".svc",
                    ".cluster.local",
                    *hosts_to_reach_directly(settings),
                    *PRIVATE_RANGES[:3],
                )
            ),
        )
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"):
            env[name.lower()] = env[name]
    return env


def runtime_class(settings: Any, policy: Any) -> str | None:
    """The `RuntimeClass` of an agent pod (`tranibor_core.runtime_class`): the deployment's when the
    policy's `sandbox.runtime` is of its family, the family's own name when the deployment names none,
    else none. A policy the deployment's class cannot honour (`gvisor` on `kata-vm-isolation` or on runc)
    raises `RuntimeClassRefusedError` (finding #2349): never a pod naming a class the cluster lacks."""
    deployment = str(getattr(settings, "runner_runtime_class", "") or "")
    try:
        return pod_runtime_class(str(policy.sandbox.runtime), deployment)
    except ValueError as refusal:
        raise RuntimeClassRefusedError(str(refusal)) from refusal


#: How long a run may wait for a slot before being abandoned: six hours, a peak night, not
#: an eternity.
QUEUE_MAX_MINUTES = 360

#: How many polls in a row the executor may answer that it no longer knows a run before the wait
#: ends (S35-02c). One is not enough: an API server hiccup or a claim being replaced is not a lost
#: run. Three polls at the default interval is three minutes, against a stage budget of 35 or more.
LOST_POLLS = 3


async def archive_once(
    executor: Any, run: Run | None, ref: ExecRef, status: ExecStatus | None = None
) -> None:
    """Archive how the run's pod ended and the tail of its log, redacted, once per run (S36-02).

    Called on every way a run ends — result posted, pod finished, timed out, abandoned in the
    queue, cancelled — and always BEFORE the executor is told to cancel, because deleting a Job
    deletes its pods and their logs. Only the `Executor` protocol is used (`status`, `logs`), so a
    new executor gets its runs archived without a line here.

    Idempotent (ADR 0008): the first archive stays; a replayed activity finds it and does nothing.
    Never raises: a run must end even when its logs cannot be read, and the archive says why.
    """
    if run is None or _archived(run):
        return
    with contextlib.suppress(Exception):
        archive = await archive_run_logs(executor, ref, status)
        run.log_archive = archive.model_dump(mode="json")


async def result_from_journal(session: Any, run_id: str) -> StageResult | None:
    """The `StageResult` the runner journaled before posting it (#410), when the post failed.

    The last `run.result` event carrying a `stage_result` wins; one that does not validate is
    ignored rather than trusted. `None` when the runner never got that far.
    """
    rows = (
        (
            await session.execute(
                select(RunEvent)
                .where(RunEvent.run_id == run_id, RunEvent.type == "run.result")
                .order_by(RunEvent.seq.desc())
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        payload = (row.payload or {}).get("stage_result")
        if isinstance(payload, dict):
            with contextlib.suppress(ValueError):
                return StageResult.model_validate(payload, context={STORED: True})
    return None


def _archived(run: Run) -> bool:
    """A final archive exists; a live snapshot (`final: false`) does not count."""
    return run.log_archive is not None and bool(run.log_archive.get("final", True))


async def snapshot_live(executor: Any, run: Run | None, ref: ExecRef, status: ExecStatus) -> None:
    """While the pod runs, refresh the live tail of its log at each poll (S36-03).

    The API never talks to the cluster: it serves this snapshot, which is as fresh as the poll
    interval (`heartbeat_seconds`). Reading pod logs stays a right of the orchestrator alone.
    A final archive is never overwritten. Never raises.
    """
    if run is None or status.state != "running" or _archived(run):
        return
    with contextlib.suppress(Exception):
        snapshot = await archive_run_logs(executor, ref, status, final=False)
        run.log_archive = snapshot.model_dump(mode="json")


class _PlacedElsewhereError(ConfigurationError):
    """The executor that would take the run cannot start it where placement put it (ADR 0262 §9)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _refuse_another_place(executor: Any, spec: StageJobSpec, run: Run | None) -> None:
    """A run starts where it was placed or not at all: a run placed on a person's runner never on the
    platform's executor, a run placed on the platform never offered to a runner. A run placed before
    placement was recorded is not judged."""
    if run is None or (run.executed_at is None and run.credential is None):
        return
    refusal = refusal_at_start(
        executed_at=run.executed_at,
        credential=run.credential,
        claims=CLAIM in _capabilities_to_start(executor, spec),
        job=run.backend == JOB_BACKEND,
    )
    if refusal is not None:
        raise _PlacedElsewhereError(*refusal)


class _LentSubscriptionGoneError(ConfigurationError):
    """A run placed on its work owner's lent subscription has none to start on (ADR 0297 §5)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def _lent_subscription(
    session: Any, bundle: Any, run: Run | None, spec: StageJobSpec
) -> dict[str, Any]:
    """What a run on a lent subscription starts with, and nothing for every other run (ADR 0297 §5): the
    token its work owner lent, opened here and now, for the run's Secret only, and what tells the runner
    where it is and on which credential. The work owner's as the run's row records them, never the
    initiator's. Refused, never moved to the organisation's gateway (which would change who pays), when the
    deployment stopped serving it or the person withdrew it since the run was placed."""
    if not on_a_lent_subscription(run) or run is None:
        return {}
    provider = provider_of(run.backend)
    if not lent_subscriptions.served():
        raise _LentSubscriptionGoneError(
            LENT_SUBSCRIPTIONS_OFF,
            "the run was placed on a subscription its work owner lent to the platform, and this deployment "
            "does not serve lent subscriptions (`TRANIBOR_LENT_SUBSCRIPTIONS`): it is not started on the "
            "organisation's gateway instead",
        )
    name = provider.value if provider is not None else None
    token = await lent_subscriptions.token_for(session, bundle.project.org_id, run.work_owner_user_id, name)
    if token is None or name not in LENT_SUBSCRIPTION_ENV:
        raise _LentSubscriptionGoneError(
            LENT_SUBSCRIPTION_WITHDRAWN,
            "the run was placed on a subscription its work owner lent to the platform, and none is lent any "
            "more: they lend it again from their account, then the stage is replayed; it is not started on "
            "the organisation's gateway instead",
        )
    return {
        "subscription_token": token,
        "env": {
            **spec.env,
            RUN_PLACE_ENV: PLATFORM,
            RUN_CREDENTIAL_ENV: RunCredential.SUBSCRIPTION.value,
            RUN_PROVIDER_ENV: name,
        },
    }


async def admission_of(session: Any, run: Run | None, stage_input: StageInput) -> dict[str, Any]:
    """The run's admission class and slot (ADR 0332): the class of its work item now (`admission_classes`),
    and the jobs' cap for a job step, the agents' for any other. A run without a row is `other`."""
    slot = Slot.JOB if stage_input.job is not None else Slot.AGENT
    if run is None:
        return {"admission": AdmissionClass.OTHER, "slot": slot}
    found = await admission_facts.admission_classes(session, [run.work_item_id], but=run.id)
    return {"admission": found.get(run.work_item_id, AdmissionClass.OTHER), "slot": slot}


def _capabilities_to_start(executor: Any, spec: StageJobSpec) -> frozenset[str]:
    """What the executor that will take THIS run can do, before it is started: a routing executor asks the one
    it would choose (which may refuse, as its `start` would)."""
    capabilities_to_start = getattr(executor, "capabilities_to_start", None)
    if capabilities_to_start is not None:
        return frozenset(capabilities_to_start(spec))
    return frozenset(getattr(executor, "capabilities", frozenset()))


def _run_token(bundle: Any, stage_input: StageInput) -> str:
    """The run token, for the run's Secret only (#519): minted at the start, never stored, never carried by a
    Temporal payload. A payload of an older history may still bring one."""
    run_token = stage_input.callbacks.run_token
    if run_token and run_token != REDACTED:
        return run_token
    return mint_run_token(
        stage_input.run_id,
        project_slug=bundle.slug,
        work_item_key=stage_input.work_item.key,
        ttl_minutes=stage_input.budget.max_minutes + 15,
    )


def _capabilities_for(executor: Any, ref: ExecRef, default: list[str]) -> list[str]:
    """What the executor that took THIS run can do: a routing executor has two, the second one lesser."""
    capabilities_for = getattr(executor, "capabilities_for", None)
    return sorted(capabilities_for(ref)) if capabilities_for is not None else default


def _capabilities_of_run(executor: Any, run: Run, namespace: str) -> list[str]:
    ref = ExecRef(
        kind=run.executor_kind or "fake", name=run.executor_ref or run.id, namespace=namespace, run_id=run.id
    )
    return _capabilities_for(executor, ref, sorted(getattr(executor, "capabilities", frozenset())))


@activity.defn(name="start_run")
async def start_run(payload: dict[str, Any]) -> dict[str, Any]:
    """Start the execution (Tekton, Kubernetes Job, local Docker, fake); idempotent by `run_id`."""
    settings = get_settings()
    stage_input = StageInput.model_validate(payload["stage_input"])
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        run = await session.get(Run, stage_input.run_id)
        # What the executor can do, for the workflow to decide without assuming (ADR 0013):
        # `suspend` and `resume` make it keep a sandbox across a person's answer (S35-03).
        capabilities = sorted(getattr(bundle.adapters.executor, "capabilities", frozenset()))
        if run is not None and run.executor_ref:
            # A run on the second executor (S40-03c) does what THAT executor does.
            capabilities = _capabilities_of_run(
                bundle.adapters.executor, run, _runner_namespace(settings, bundle.slug)
            )
            return {
                "executor_ref": run.executor_ref,
                "kind": run.executor_kind,
                "reused": True,
                # Still waiting where the first start left it (an offer nobody claimed yet): the workflow
                # gives the wait its queue bound on this answer too.
                "queued": run.status == "queued",
                "capabilities": capabilities,
                **followed_on_its_queue(),
            }
        try:
            # Before any token is minted or anything is sent to the executor: a policy whose runtime the
            # deployment cannot give is refused like the executor's own refusals (finding #2349).
            pod_runtime = runtime_class(settings, bundle.policy)
        except ConfigurationError as refusal:
            await _fail_run_on_configuration(session, bundle, run, payload, stage_input.run_id, refusal)
            raise ApplicationError(
                str(refusal), type=getattr(refusal, "code", START_REFUSED), non_retryable=True
            ) from refusal
        services = sandbox_services(
            settings, bundle.config, stage_input.run_id, list(payload.get("services") or [])
        )
        code_agent_apart = (
            settings.runner_agent_isolation == "container"
            and stage_input.job is None
            and bool(stage_input.agent.image)
        )
        spec = StageJobSpec(
            run_id=stage_input.run_id,
            project_slug=bundle.slug,
            namespace=_runner_namespace(settings, bundle.slug),
            # A job names its image (ADR 0056), an agent written in code too (ADR 0063); prepare_stage
            # resolved each against the operator's map. Neither names a free reference. Under
            # `container` a code agent's image is the agent's container and the runner is the platform's
            # image (ADR 0146 §10): the author's code never runs beside the run's credentials.
            runner_image=(stage_input.job.image if stage_input.job else None)
            or (None if code_agent_apart else stage_input.agent.image)
            or settings.runner_image,
            agent_image=stage_input.agent.image if code_agent_apart else None,
            api_url=stage_input.callbacks.api_url,
            # Set below, for an executor that does not claim its runs; the keys too, once the run is known
            # to start where it was placed.
            run_token="",
            stage_input=stage_input.model_copy(update={"gateway_key": None}),
            timeout_minutes=stage_input.budget.max_minutes + 10,
            runtime_class=pod_runtime,
            # What the policy asks of the place, apart from the deployment's class: a runner has no class.
            sandbox_runtime=str(bundle.policy.sandbox.runtime),
            # Where the step finds its services (ADR 0312 §2): plain values, the runner's and so the agent's.
            env={
                **runner_environment(settings, _runner_namespace(settings, bundle.slug)),
                **step_environment(services),
            },
            services=services,
            labels={
                wire.label("project", domain=False): bundle.slug,
                wire.label("run-id", domain=False): stage_input.run_id,
                wire.label("work-item", domain=False): stage_input.work_item.key.replace("/", "_").replace(
                    "#", "-"
                ),
            },
            # A hosted agent's container beside the runner (ADR 0080): loopback addresses only.
            agent_container=pulled_from_mirror(agent_container(stage_input), settings.hosted_image_mirrors),
            # Where the agent runs (ADR 0146): an executor that cannot start its container refuses.
            agent_isolation=settings.runner_agent_isolation,
            # ADR 0222: where the run runs and whether the operator accepted an unisolated agent there;
            # the executor refuses `process` in staging and prod otherwise.
            environment=settings.env,
            agent_isolation_accepted=settings.agent_isolation == NONE_ACCEPTED,
        )
        made_by = stage_input.job.image if stage_input.job is not None else None
        if closed_job(made_by, settings.job_images.get(MAKE_IMAGE)):
            # A make's pod (ADR 0309 §5): pandas, LibreOffice and a browser want more than a step's default.
            spec = spec.model_copy(update={"cpu": MAKE_CPU, "memory": MAKE_MEMORY})
        # Whose run, in which mode, how long it waits: as placement decided it (ADR 0262 §7, S89-18).
        queue_bound = int(payload.get("queue_timeout_minutes", QUEUE_MAX_MINUTES))
        mode = await placed_mode(session, run.id) if run is not None and placed_on_a_runner(run) else None
        spec = spec.model_copy(update=start_facts(run, bundle, settings.env, queue_bound, mode))
        # The order the executor admits it in when it waits for a slot, and which cap it counts against
        # (ADR 0332): a fact of this moment, carried on the run's objects in the cluster.
        spec = spec.model_copy(update=await admission_of(session, run, stage_input))
        try:
            # Where it was placed or not at all, before any key is minted (ADR 0262 §9, ADR 0264 §2).
            _refuse_another_place(bundle.adapters.executor, spec, run)
            # The executor that takes THIS run claims it at a person's runner (ADR 0262 §4): no token, no key.
            claims = CLAIM in _capabilities_to_start(bundle.adapters.executor, spec)
            # Its work owner's lent subscription, or no start at all (ADR 0297 §5): read last, once the
            # run is known to start here, and kept out of everything but the specification handed over.
            spec = spec.model_copy(update=await _lent_subscription(session, bundle, run, spec))
        except ConfigurationError as refusal:
            await _fail_run_on_configuration(session, bundle, run, payload, stage_input.run_id, refusal)
            raise ApplicationError(
                str(refusal), type=getattr(refusal, "code", START_REFUSED), non_retryable=True
            ) from refusal
        # A remote agent's access token (ADR 0062): exchanged from the organisation's credential,
        # short-lived, for the run's Secret only. The provider rotates the refresh token at every
        # exchange: the new one is committed BEFORE the executor starts, so that a failure after
        # this line cannot lose it. A run offered to a person's runner gets no gateway key: the runner runs
        # subscription runs only and an offer carries none (ADR 0262 §9), and a live key would wait, with
        # the budget it holds, for a laptop that may sleep for hours (ADR 0262, consequences).
        try:
            gateway_key = None if claims else await _gateway_key(session, bundle, run, stage_input)
        except ConfigurationError as refusal:
            # The model's own refusals (the permission rules', the data policy's) end the run, once: a retry
            # would be refused the same way, and would record the refusal again.
            await _fail_run_on_configuration(session, bundle, run, payload, stage_input.run_id, refusal)
            raise ApplicationError(
                str(refusal), type=getattr(refusal, "code", START_REFUSED), non_retryable=True
            ) from refusal
        spec = spec.model_copy(
            update={
                "gateway_key": gateway_key,
                "remote_token": await mint_remote_token(session, bundle.project.org_id, stage_input),
            }
        )
        if stage_input.remote is not None:
            await session.commit()
            # The scope of the transaction ended with the commit (RLS is transaction-local).
            await limit_to_organisations(session, "*")
        try:
            # A run claimed by the place that runs it has its token minted at that claim, never here (ADR 0262
            # §4): a token minted now would wait, valid, for a laptop that may sleep for hours.
            if not claims:
                spec = spec.model_copy(update={"run_token": _run_token(bundle, stage_input)})
            # The executor's call is external (Kubernetes, Tekton, a cloud, a token exchange): the session
            # holds no pooled connection across it (#2311, as #1354 did for the API's tool calls). What was
            # written so far (the run's key and its row) is committed; a retry finds it (`mint_run_key`). An
            # executor that claims writes the platform's own tables (the offer) in a transaction of its own,
            # so neither waits on the other. The statements after the call begin a new transaction in the
            # same scope.
            await release_connection(session)
            ref = await bundle.adapters.executor.start(spec)
        except ConfigurationError as refusal:
            await _fail_run_on_configuration(session, bundle, run, payload, stage_input.run_id, refusal)
            # A refusal that names itself (`hosted_unsupported_cluster`, S41-16) keeps its name.
            kind = getattr(refusal, "code", START_REFUSED)
            raise ApplicationError(str(refusal), type=kind, non_retryable=True) from refusal
        capabilities = _capabilities_for(bundle.adapters.executor, ref, capabilities)
        # An executor that can queue (`queue`) may have created the run WITHOUT a pod, because the
        # concurrency cap was reached. Marking it "running" would make the board, the run page and
        # the measures lie: nothing runs. So it is asked for its state, and only those that can
        # answer are asked: the executor that took THIS run, behind a routing one too.
        in_queue = False
        queue_reason = ""
        state = None
        if "queue" in capabilities:
            state = await bundle.adapters.executor.status(ref)
            in_queue = state.state == "pending" and bool(state.message)
            queue_reason = state.message if in_queue else ""
        if run is not None:
            run.executor_kind = str(ref.kind)
            run.executor_ref = ref.name
            run.status = "queued" if in_queue else "running"
            run.queued_reason = _bounded(queue_reason) if in_queue else None
            # Its admission (ADR 0326): at once without a queue, else when its executor says it has a slot.
            admitted_at_start(run, capabilities)
            if state is not None and not in_queue:
                note_admission(run, state)
        await persist_event(
            session,
            EventType.RUN_QUEUED if in_queue else EventType.RUN_STARTED,
            project_id=bundle.project.id,
            work_item_id=payload["work_item_id"],
            project_slug=bundle.slug,
            subject=stage_input.run_id,
            run_id=stage_input.run_id,
            executor=str(ref.kind),
            **({"reason": queue_reason} if in_queue else {}),
        )
        return {
            "executor_ref": ref.name,
            "kind": str(ref.kind),
            "namespace": ref.namespace,
            "reused": False,
            "queued": in_queue,
            "capabilities": capabilities,
            **followed_on_its_queue(),
        }


async def _fail_run_on_configuration(
    session: Any, bundle: Any, run: Run | None, payload: dict[str, Any], run_id: str, refusal: Exception
) -> None:
    """The executor refused the run on the deployment's configuration (#750): retrying cannot
    change it, so the run is closed as failed with the message as its reason (`run.result`, which
    the API already serves as `runs[].result`), and the timeline says so. Committed here, because
    the error that follows rolls the session back."""
    message = str(refusal)
    if run is not None:
        reason = getattr(refusal, "code", START_REFUSED)
        close_run(run, StageResult.failure(message[:4000], reason), status="failed")
    await persist_event(
        session,
        EventType.RUN_FINISHED,
        project_id=bundle.project.id,
        work_item_id=payload["work_item_id"],
        project_slug=bundle.slug,
        subject=run_id,
        run_id=run_id,
        status="failed",
        reason=message[:300],
    )
    await session.commit()


async def _gateway_key(session: Any, bundle: Any, run: Run | None, stage_input: StageInput) -> str | None:
    """The run's gateway key, for its Secret only (#523): minted now, never stored on the row.

    A run prepared before #523 already has one: on its row (S22-37) or in the payload of an older
    history (before #519). That key is used, and the row's copy leaves the row — the runner reads
    it from its Secret now.

    A job (ADR 0056) calls no model: it gets no key, minted or legacy. Nor does a remote agent
    (ADR 0062): it brings its own model. Nor does a run placed on a person's runner: it runs on that
    person's own subscription, through the vendor's CLI, and no key of the organisation's gateway is minted
    for it, not even one the offer would then drop (ADR 0264 §3). Nor does a run on a subscription its work
    owner lent to the platform (ADR 0297 §5), for the same reason: a key beside the token would outrank it.
    """
    if (
        stage_input.job is not None
        or stage_input.remote is not None
        or placed_on_a_runner(run)
        or on_a_lent_subscription(run)
    ):
        return None
    if run is None:
        return stage_input.gateway_key
    legacy = stage_input.gateway_key or (run.stage_input or {}).get("gateway_key")
    if legacy:
        if run.stage_input and run.stage_input.get("gateway_key") is not None:
            run.stage_input = without_secrets(run.stage_input, keep_gateway_key=False)
        return str(legacy)
    return await mint_run_key(session, bundle, run, stage_input)


@activity.defn(name="await_run")
async def await_run(payload: dict[str, Any]) -> dict[str, Any]:
    """Waits for the run inside its stage span, the root of the run's trace (ADR 0018)."""
    run_id = payload["run_id"]
    async with db() as session:
        run = await session.get(Run, run_id)
        stage_input = (run.stage_input if run else None) or {}
    with telemetry.stage_span(
        run_id,
        stage=run.stage_role if run else None,
        project=(stage_input.get("project") or {}).get("slug"),
        work_item=(stage_input.get("work_item") or {}).get("key"),
    ) as span:
        outcome = await _await_run(payload)
        result = outcome.get("result") or {}
        finished = outcome.get("status") == "finished"
        telemetry.record_outcome(
            span,
            str(result.get("status") if finished else outcome.get("status")),
            failed=not finished or result.get("status") == StageStatus.FAILED.value,
        )
        return outcome


#: What `await_run` heartbeats of its time in the queue, read back by its next attempt.
QUEUED_DETAIL = "in_queue_s"
#: The same, as an attempt of an earlier release heartbeated it.
_QUEUED_DETAIL_BEFORE = "en_file_s"  # lang: fr-ok - a heartbeat of an attempt in flight at the upgrade
#: What `await_run` heartbeats once the run has left the queue, read back by its next attempt.
RAN_DETAIL = "has_run"


class _Resumed(NamedTuple):
    """Where the previous attempt of a wait stood at its last heartbeat."""

    in_queue_s: float
    has_run: bool


def _resumed_wait() -> _Resumed:
    """Where the previous attempt of this wait left it (its last heartbeat): the seconds it counted in the
    queue, and whether the run had left the queue. A first attempt, or one outside an activity, starts from
    nothing. Without the queue count every retry (a worker restarted, a heartbeat missed) started the queue's
    bound over, and an offer to a sleeping laptop was never withdrawn at its bound (ADR 0262 §6). Without
    `has_run` a retry forgot that the run had been admitted: a Job re-queued after it ran, found `pending`,
    was counted back into a queue near its bound and abandoned as never admitted. A heartbeat of an attempt
    before `RAN_DETAIL` says the run ran by a budget already counted (`waited_s`)."""
    try:
        details = activity.info().heartbeat_details
    except RuntimeError:
        return _Resumed(0.0, False)
    last = details[-1] if details else None
    if not isinstance(last, dict):
        return _Resumed(0.0, False)
    counted = last.get(QUEUED_DETAIL, last.get(_QUEUED_DETAIL_BEFORE))
    in_queue = max(0.0, float(counted)) if isinstance(counted, int | float) else 0.0
    waited = last.get("waited_s")
    ran = last.get(RAN_DETAIL) is True or (isinstance(waited, int | float) and waited > 0)
    return _Resumed(in_queue, ran)


#: The longest waiting message kept on a run: an executor's sentence is short, a column is not a log.
QUEUED_REASON_MAX = 500


def _bounded(message: str) -> str | None:
    return message.strip()[:QUEUED_REASON_MAX] or None


def keep_the_queue_reason(run: Run | None, status: ExecStatus) -> bool:
    """Keep the executor's latest waiting message on a queued run, so that the console can say why it waits
    (finding #3299). Written only when it changes (a poll that says the same thing writes nothing), and
    cleared the moment the run is not waiting any more. Replayable (ADR 0008): the row says what the last
    poll said. True when the row changed."""
    if run is None:
        return False
    if run.status != "queued":
        wanted = None
    elif status.state == "pending":
        # The executor said nothing this time: the last words stay.
        wanted = _bounded(status.message or "") or run.queued_reason
    else:
        wanted = run.queued_reason
    if run.queued_reason == wanted:
        return False
    run.queued_reason = wanted
    return True


async def _say_the_wait_for_capacity(
    session: Any, bundle: Any, run: Run | None, ref: ExecRef, status: ExecStatus, said: str
) -> str:
    """The run has its slot but no pod that can start (a quota, no node, a volume not bound): it says so once
    per cause, and is not called running while nothing runs (2026-12-18, a prod quota a tenth of a CPU short
    held sandboxes without a pod, and the board said "running"). Returns the cause now said."""
    if (
        run is None
        or status.state != "pending"
        or status.reason != WAITING_CAPACITY
        or not status.message
        or status.message == said
    ):
        return said
    run.status = "queued"
    await persist_event(
        session,
        EventType.RUN_QUEUED,
        project_id=bundle.project.id,
        work_item_id=run.work_item_id,
        project_slug=bundle.slug,
        subject=run.id,
        run_id=run.id,
        executor=str(ref.kind),
        reason=status.message,
    )
    return status.message


async def _renew_queued_run(
    session: Any, bundle: Any, run: Run, ref: ExecRef, timeout_minutes: float
) -> None:
    """A queued run's token, and its gateway key once that key would die before the step could end.

    A failed renewal does not kill the run: it may still start in time, and if it cannot it will fail on
    ITS own message. A missing right must degrade, not destroy; this is the second time that lesson is
    paid for (bench of 2026-09-24). The new key goes to the Secret first; the old one is revoked only once
    it is there, never before (a Secret left with a revoked key is the 401 this prevents)."""
    run_item = await session.get(WorkItem, run.work_item_id)
    renew = getattr(bundle.adapters.executor, "renew", None)
    if renew is None or run_item is None:
        return
    queued_key = None
    with contextlib.suppress(Exception):
        queued_key = await renew_queued_run_key(session, bundle, run)
    try:
        await renew(
            ref,
            mint_run_token(
                run.id,
                project_slug=bundle.slug,
                work_item_key=run_item.tracker_key,
                # Enough to cover what is left of the wait, plus the step.
                ttl_minutes=int(timeout_minutes) + 15,
            ),
            **({"gateway_key": str(queued_key.key.key)} if queued_key else {}),
        )
    except Exception as error:  # the run keeps the token and key it has
        logger.warning("queued run not renewed", run_id=run.id, error=str(error)[:300])
        if queued_key is not None:
            await revoke(bundle, queued_key.key.key_id)  # nothing will use it
        return
    if queued_key is not None:
        await adopt_queued_run_key(bundle, run, queued_key)


async def _await_run(payload: dict[str, Any]) -> dict[str, Any]:
    """Wait for the end of the run, with heartbeat and clean cancellation (S1-03)."""
    settings = get_settings()
    run_id = payload["run_id"]
    timeout_minutes = float(payload.get("timeout_minutes", 120))
    deadline = timedelta(minutes=timeout_minutes).total_seconds()
    # The time spent IN THE QUEUE does not count against the step's budget: the bench of
    # 2026-09-25 saw two HR runs "exceed 20 min" without a pod ever running, their Job was waiting
    # for a slot. The queue has its own, much wider bound.
    queue_max = timedelta(
        minutes=float(payload.get("queue_timeout_minutes", QUEUE_MAX_MINUTES))
    ).total_seconds()
    waited = 0.0
    # A retried attempt goes on from where the last one stood: the queue's bound is the run's, and a run
    # that left the queue never goes back into it.
    in_queue, has_run = _resumed_wait()
    # The last cause of a wait for capacity the run was told, so that a cause is said once.
    capacity_said = ""
    interval = float(payload.get("poll_seconds", settings.heartbeat_seconds))
    lost = 0
    while waited <= deadline:
        async with db() as session:
            bundle = await project_bundle(session, payload["project_id"])
            run = await session.get(Run, run_id)
            ref = ExecRef(
                kind=(run.executor_kind if run and run.executor_kind else "fake"),
                name=(run.executor_ref if run and run.executor_ref else run_id),
                # The SAME namespace as at start: without it, the Kubernetes executor queried
                # `/namespaces/None/jobs/...` and got a 403 whose message speaks of rights, never of
                # the missing namespace.
                namespace=_runner_namespace(settings, bundle.slug),
                run_id=run_id,
            )
            if run is not None and run.result is not None:
                await archive_once(bundle.adapters.executor, run, ref)
                return {"status": "finished", "result": run.result}
            status = await bundle.adapters.executor.status(ref)
            await snapshot_live(bundle.adapters.executor, run, ref, status)
            # The poll is where a queued run is admitted: its executor says when (ADR 0326).
            note_admission(run, status)
            # While it waits, its token ages. Minted at preparation for `max_minutes + 15`, it
            # expires DURING the wait if the queue is long, and the agent starts to receive
            # "Signature has expired" (seen on the bench of 2026-09-24). It is replaced at every
            # poll, as long as nothing has started.
            if (
                run is not None
                and run.status == "queued"
                and status.state == "pending"
                and "renew" in getattr(bundle.adapters.executor, "capabilities", frozenset())
            ):
                await _renew_queued_run(session, bundle, run, ref, timeout_minutes)
            capacity_said = await _say_the_wait_for_capacity(session, bundle, run, ref, status, capacity_said)
            keep_the_queue_reason(run, status)
            # The run was waiting for a slot and has just got it: without this switch, it would
            # stay "queued" until its end, although it runs. It shows here, because this is where the
            # executor is queried.
            if run is not None and run.status == "queued" and status.state == "running":
                run.status = "running"
                run.started_at = run.started_at or utcnow()
                run.queued_reason = None
                await persist_event(
                    session,
                    EventType.RUN_STARTED,
                    project_id=bundle.project.id,
                    work_item_id=run.work_item_id,
                    project_slug=bundle.slug,
                    subject=run_id,
                    run_id=run_id,
                    executor=str(ref.kind),
                )
        if status.finished:
            async with db() as session:
                bundle = await project_bundle(session, payload["project_id"])
                run = await session.get(Run, run_id)
                await archive_once(bundle.adapters.executor, run, ref, status)
                if run is not None and run.result is not None:
                    return {"status": "finished", "result": run.result}
                # The runner could not post: we read the result published by the executor
                # (`result-url` on the Tekton side), and record it ourselves.
                # First from the run's journal, which the API already holds (#410): the runner
                # journals the whole result before posting it, on every executor.
                fetched = await result_from_journal(session, run_id)
                fetcher = getattr(bundle.adapters.executor, "fetch_result", None)
                if fetched is None and fetcher is not None:
                    fetched = await fetcher(ref)
                if fetched is not None:
                    return await _closed(session, run, "finished", fetched, status_of(fetched))
                # The executor's own queue bound passed first (an offer to a person's runner that nobody
                # claimed, ADR 0262 §6): never admitted, closed as the bound below closes a queued run.
                if status.reason == QUEUE_TIMEOUT:
                    never_admitted = StageResult(
                        status=StageStatus.FAILED,
                        summary=status.message or "never admitted: its queue bound passed",
                        reason=QUEUE_TIMEOUT,
                    )
                    return await _closed(session, run, "queue_timed_out", never_admitted)
                # The pod ended and left no result anywhere: the wait ends here, and the row says so
                # in this transaction (ADR 0143) — a retried pod, or a process the executor counts
                # dead too early, finds its run closed.
                if status.state == "succeeded":
                    without_result = StageResult(
                        status=StageStatus.FAILED,
                        summary="the runner ended without posting a result",
                        reason="invalid_result",
                    )
                    return await _closed(session, run, "missing_result", without_result)
                return await _closed(session, run, status.state, _ended_without_a_result(status))
        # The executor no longer knows the run: its claim, Job or container is gone. Nothing will
        # bring it back, and `unknown` is not `finished`: the wait went on to the end of the stage
        # budget, then started over on each Temporal retry. On the dev tenant, on 2026-10-18, a
        # review whose claim had been collected (`ttlSecondsAfterFinished`) while the executor was
        # being redeployed waited 1 h 32 for a 35 min budget, with nothing running.
        lost = lost + 1 if status.state == "unknown" else 0
        if lost >= LOST_POLLS:
            return await _lost_run(payload["project_id"], run_id, ref, status)
        with contextlib.suppress(RuntimeError):  # outside an activity (unit tests)
            # This poll's own answer counts: the run that is out of the queue now is out of it for a retry
            # that starts during the sleep below, before any of its budget is counted.
            left = has_run or status.state != "pending"
            activity.heartbeat(
                {"run_id": run_id, "waited_s": waited, QUEUED_DETAIL: in_queue, RAN_DETAIL: left}
            )
        # Between two polls of the executor, the run's result is looked for every second: the runner posts it
        # before its pod ends, and a 60 s poll made a work item wait half a minute, at the median, for an
        # outcome already written (S101-03, ADR 0328).
        waits = status.state == "pending" and not has_run
        slept = await _until_a_result(run_id, interval, _result_pace(settings.run_result_poll_seconds, waits))
        if waits:
            in_queue += slept
            if in_queue > queue_max:
                never_admitted = StageResult(
                    status=StageStatus.FAILED,
                    summary=(
                        f"never admitted: {in_queue / 60:.0f} min in the queue "
                        f"({status.message or 'limit reached'})"
                    ),
                    reason=QUEUE_TIMEOUT,
                )
                return await _abandon(payload["project_id"], run_id, ref, "queue_timed_out", never_admitted)
            continue
        has_run = True
        waited += slept
    # A run that exceeds its budget must leave nothing behind: a suspended Job whose state nobody
    # reads any more stays at the head of the queue and blocks all the following ones (seen on the
    # bench of 2026-09-25, five work items frozen behind two dead runs).
    summary = f"over {timeout_minutes:g} min"
    # A pod that never started says why, when that is its image (#3531): asked before it is removed.
    waiting = await _image_wait(payload["project_id"], ref)
    if waiting:
        summary += f": the pod's container never started, {image_wait_said(waiting)}"
    over_budget = StageResult(status=StageStatus.FAILED, summary=summary, reason="timeout")
    return await _abandon(payload["project_id"], run_id, ref, "timed_out", over_budget)


async def _image_wait(project_id: str, ref: ExecRef) -> str | None:
    """The executor's `image_wait` of the run, None when it cannot tell or does not answer."""
    try:
        async with db() as session:
            executor = (await project_bundle(session, project_id)).adapters.executor
        image_wait = getattr(executor, "image_wait", None)
        return await image_wait(ref) if image_wait is not None else None
    except Exception as error:
        logger.warning("run.image_wait_unread", run_id=ref.run_id, error=str(error)[:300])
        return None


#: How often the row of a run still in the queue is read, in seconds (ADR 0371). Two hundred waits read every
#: second took close to half a core of their worker.
QUEUED_RESULT_POLL_S = 5.0


def _result_pace(at_work: float, waits: bool) -> float:
    """How often a run's result is looked for: less often while it waits in the queue, where only a person's
    stop writes one, or a run that started since the last poll of its executor. 0 stays 0: no read."""
    return max(at_work, QUEUED_RESULT_POLL_S) if waits and at_work > 0 else at_work


async def _until_a_result(run_id: str, interval: float, every: float) -> float:
    """Sleeps until the next poll of the executor, `interval` seconds, or until the run's result is written,
    whichever comes first; the seconds it slept.

    The result is read every `every` seconds by its row alone: one indexed read, never the project's bundle
    nor the executor, whose poll keeps its own pace (`heartbeat_seconds`). A result written is what the
    loop's next poll returns at once; `every` at 0, or not below `interval`, sleeps the whole interval, as
    before this read existed. JSON `null` is no result: a resumed run's result is reset to it."""
    if every <= 0 or every >= interval:
        await asyncio.sleep(interval)
        return interval
    slept = 0.0
    while slept < interval:
        step = min(every, interval - slept)
        await asyncio.sleep(step)
        slept += step
        async with db() as session:
            written = (
                await session.execute(
                    select(Run.id).where(
                        Run.id == run_id, not_(or_(Run.result.is_(None), Run.result == JSON.NULL))
                    )
                )
            ).first()
        if written is not None:
            return slept
    return slept


#: What the timeline says of a run the platform failed before its agent started (#3233): the interpreter
#: gives its attempt back and runs the stage again (`PLATFORM_ERROR_GIVES_THE_ATTEMPT_BACK`).
PLATFORM_ERROR_SUMMARY = (
    "platform error, retried: the platform did not answer the runner before its agent started"
)


#: The same for a run whose clone or fetch the network cut through every try (TRANIBOR-23): the repository's
#: host could not be reached, no agent started, and the attempt is given back as for a platform that did not
#: answer.
CLONE_UNREACHABLE_SUMMARY = (
    "platform error, retried: the repository's host could not be reached before the agent started"
)


def _ended_without_a_result(status: ExecStatus) -> StageResult:
    """The result of a run whose pod ended without one: failed, with its state as the reason, or with
    `PLATFORM_ERROR` where the runner's exit code says the platform never answered its start-up calls
    (#3233), or the repository's host could not be reached (TRANIBOR-23), before any agent started."""
    if status.state == "failed" and status.exit_code in (Exit.PLATFORM_UNAVAILABLE, Exit.CLONE_UNREACHABLE):
        summary = (
            CLONE_UNREACHABLE_SUMMARY
            if status.exit_code == Exit.CLONE_UNREACHABLE
            else PLATFORM_ERROR_SUMMARY
        )
        said = f"{summary} ({status.message})" if status.message else summary
        return StageResult(status=StageStatus.FAILED, summary=said[:4000], reason=PLATFORM_ERROR)
    return StageResult(
        status=StageStatus.FAILED, summary=status.message or f"run {status.state}", reason=status.state
    )


async def _lost_run(project_id: str, run_id: str, ref: ExecRef, status: ExecStatus) -> dict[str, Any]:
    """Ends the wait for a run the executor no longer knows (S35-02c).

    Its journal first: a claim collected after the runner journaled its result lost nothing.
    """
    async with db() as session:
        run = await session.get(Run, run_id)
        fetched = await result_from_journal(session, run_id)
        if fetched is not None:
            return await _closed(session, run, "finished", fetched, status_of(fetched))
    if status.reason == NODE_LOST:
        # The platform's failure, not the agent's: the interpreter gives the attempt back (#3233's path).
        lost = StageResult(
            status=StageStatus.FAILED,
            summary=f"platform error, retried: the machine running the agent was lost ({status.message})",
            reason=PLATFORM_ERROR,
        )
    else:
        lost = StageResult(
            status=StageStatus.FAILED,
            summary=f"the executor no longer knows this run ({status.message or 'not found'})",
            reason="lost",
        )
    return await _abandon(project_id, run_id, ref, "lost", lost)


async def _for_closing(session: Any, run: Run | None) -> Run | None:
    """The run's row as it stands now, held until this transaction ends (ADR 0143).

    What this session wrote so far goes first (the archive of the pod's log), then the row is read
    again under the lock an update takes (`FOR NO KEY UPDATE`): a result the runner is posting at
    this very moment is waited for and read, not overwritten. SQLite has one writer and no such
    clause; the row is simply read again.
    """
    if run is None:
        return None
    await session.flush()
    await session.refresh(run, with_for_update={"key_share": True})
    return run


async def _closed(
    session: Any, run: Run | None, outcome: str, result: StageResult, status: str = "failed"
) -> dict[str, Any]:
    """Close the row of a run the orchestrator stops waiting for, in the caller's transaction, and
    return what the workflow is told: `outcome` and `result`, which the row now holds — or, when
    the runner's own result got there first, that result, as `finished` (ADR 0143).

    The row and the workflow never tell two stories: what is returned is what is stored. A result read from
    the run's journal or from its executor, for a run that is not on its person's subscription, loses a
    subscription stop as a posted one does (`post_result`, ADR 0264 §8): it would park the stage, never
    retried, for a sign-in or a plan the run never used.
    """
    run = await _for_closing(session, run)
    if run is None or run.credential != RunCredential.SUBSCRIPTION:
        result = disowned(result)
    told = result.model_dump(mode="json", by_alias=True)
    if run is not None and not close_run(run, result, status=status):
        return {"status": "finished", "result": run.result}
    if run is not None:
        run.queued_reason = None
    return {"status": outcome, "result": told}


async def _abandon(
    project_id: str, run_id: str, ref: ExecRef, outcome: str, result: StageResult
) -> dict[str, Any]:
    """Stop waiting for a run: close its row, then remove its Job (or the equivalent). Returns what
    the workflow is told (`_closed`). Never raises: what matters is that the run ends; the cleanup
    is a duty, not a condition.

    The row is closed first, in a transaction of its own, committed before the executor is asked
    anything (ADR 0143): whether the cancel succeeds, fails or never answers, the run is over for
    the platform, and a process that outlives it finds it closed. A row that could not be closed is
    said in the log; `record_run_outcome`, which follows in every workflow, writes the same result.
    """
    told = {"status": outcome, "result": result.model_dump(mode="json", by_alias=True)}
    try:
        async with db() as session:
            told = await _closed(session, await session.get(Run, run_id), outcome, result)
    except Exception as error:
        logger.warning("run.close_failed", run_id=run_id, outcome=outcome, error=str(error)[:300])
    try:
        await _stop_at_the_executor(project_id, run_id, ref)
    except Exception as error:
        logger.warning("run.cleanup_failed", run_id=run_id, error=str(error)[:300])
    return told


async def _stop_at_the_executor(project_id: str, run_id: str, ref: ExecRef) -> None:
    """Keep what the run's pod said, then ask the executor to remove it.

    The archive comes before the cancel: deleting the Job deletes its pods, and their logs with
    them. A cancel that fails is logged with the run it leaves behind, never swallowed: the row is
    closed already, so the process that may survive it can no longer write, mint or read anything
    (ADR 0143), and an operator knows there is something to remove (`docs/runbooks/stuck-run.md`).
    """
    async with db() as session:
        bundle = await project_bundle(session, project_id)
        run = await session.get(Run, run_id)
        await archive_once(bundle.adapters.executor, run, ref)
        try:
            await bundle.adapters.executor.cancel(ref)
        except Exception as error:  # gone already, never started, or the executor does not answer
            logger.warning(
                "run.cancel_failed",
                run_id=run_id,
                project=bundle.slug,
                stage=run.stage_role if run is not None else None,
                executor=str(ref.kind),
                error=str(error)[:300],
            )


#: What a run holds when its interpreter died while it waited: for a slot, or for its organisation's place.
_NEVER_RAN = StageResult.failure(
    "never admitted: its workflow ended while the run waited for a slot", "cancelled"
)


async def abandon_queued_runs(project_id: str, run_ids: list[str]) -> None:
    """Removes, at the executor, the runs among these that still wait for a slot (#501).

    A queued run is a suspended Job (`k8s_job`) or a Secret marked `tranibor/queued`
    (`agent_sandbox`). Nothing ends it on its own: a suspended Job never finishes, so its
    `ttlSecondsAfterFinished` never starts, and Kubernetes stops `activeDeadlineSeconds` while a
    Job is suspended. Only `await_run` gave it a bound (`queue_timeout_minutes`); once the
    interpreter dies, nobody polls it, and the Job and its Secret (token, gateway key) stayed
    forever. Deleting the Job (propagation `Background`) takes the Secret it owns with it.

    Only runs that never ran (`queued`): a running run ends on its own deadline, and its TTL then
    collects it. Its row is closed like any run nobody waits for (`_abandon`, ADR 0143). A run the
    executor never knew (no `executor_ref`: it waited for a place under its organisation's limit, or
    died between its preparation and its start) has nothing to remove there: its row alone is closed,
    or it would wait, or hold its place, forever (ADR 0379). Never raises.
    """
    for run_id in run_ids:
        try:
            async with db() as session:
                bundle = await project_bundle(session, project_id)
                run = await session.get(Run, run_id)
                if run is None or run.status != "queued":
                    continue
                if not run.executor_ref:
                    await _closed(session, run, "cancelled", _NEVER_RAN)
                    continue
                ref = ExecRef(
                    kind=run.executor_kind or "fake",
                    name=run.executor_ref,
                    namespace=_runner_namespace(get_settings(), bundle.slug),
                    run_id=run.id,
                )
            await _abandon(project_id, run_id, ref, "cancelled", _NEVER_RAN)
        except Exception as error:
            logger.warning("run.abandon_failed", run_id=run_id, error=str(error)[:300])


@activity.defn(name="cancel_run")
async def cancel_run(payload: dict[str, Any]) -> None:
    """Stops a run nobody will wait for — its interpreter was cancelled — and closes its key.

    Replayable (ADR 0008): cancelling what is gone is not an error, and the spend is booked once.
    The row is closed first, with the result that says so, and committed before the executor is
    asked to stop (ADR 0143): a cancel that fails leaves a process, not an open run. A run that
    ended keeps how it ended, and the result it posted.
    Its key is revoked and scrubbed after the executor is told to stop (#523), never before: a
    revoked key may no longer tell what it spent.
    """
    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        run = await _for_closing(session, await session.get(Run, payload["run_id"]))
        if run is None:
            return
        ref = ExecRef(
            kind=run.executor_kind or "fake",
            name=run.executor_ref or run.id,
            namespace=_runner_namespace(get_settings(), bundle.slug),
            run_id=run.id,
        )
        cancelled = StageResult.failure("cancelled: nothing waits for this run any more", "cancelled")
        close_run(run, cancelled, status="cancelled")
    await _stop_at_the_executor(payload["project_id"], payload["run_id"], ref)
    await close_run_spend(payload["project_id"], payload["run_id"])
