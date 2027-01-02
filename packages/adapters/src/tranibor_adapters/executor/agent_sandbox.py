# SPDX-License-Identifier: Apache-2.0
"""Executor on `kubernetes-sigs/agent-sandbox` (ADR 0016, ADR 0053): one SandboxClaim per run.

The chart renders a SandboxTemplate and a SandboxWarmPool (`charts/.../sandbox.yaml`). A warm
sandbox is a pod made from the template that has NEVER run anything: no run token, no git
identity, no backend key, no service account token. Its runner listens on one port for one
assignment. A run goes like this:

1. `start` writes the run's Secret (its token and gateway key, and what the assignment needs) and
   creates a SandboxClaim on the warm pool. The controller binds a warm sandbox to it, or
   cold-starts one from the same template when the pool is empty: either way a clean sandbox,
   never one a previous run has touched (`snapshot`, in ADR 0016's sense).
2. `status`, once the bound sandbox is Ready, pushes the assignment — run id, token,
   environment, gateway key — to THAT pod, SEALED to the key the pod printed at boot (read through the API
   server), and marks the claim assigned. Before this push the token exists only in the run's
   Secret, which no runner pod can read; after it, exactly one pod holds it, and the pod network
   only ever carried ciphertext.
3. The runner runs the stage and exits; the claim reports the pod's end, and is deleted
   `ttl_seconds` later by the controller, taking the sandbox, its volume and (through the owner
   reference) the run's Secret with it. A sandbox is never handed out twice. Until then its
   volume counts against the namespace's quota: an hour of it filled an operator's dev tenant
   (10 PVCs, 50Gi) after one ticket's six stages, and the next claim found no volume.

`queue`: agent-sandbox v1.0.6 cold-starts a claim when the pool is empty — a claim never
waits. So the waiting is ours, the discipline of ADR 0013: beyond `max_active` runs in the
namespace, a run waits as its Secret alone (no claim, no pod, no image pull), and is admitted in
the order of ADR 0332 along status polls: the class the orchestrator gave it first (a work item further
along, then the others, then the findings agents opened), arrival order within a class. A run admitted
keeps its sandbox: nothing is preempted. The cap is soft, as for `k8s_job`. While it waits, its status
says how many slots are taken, and how many suspended sandboxes take none (#3298).

A `job` step (ADR 0056) that runs in the pool's image counts against `max_active_jobs`, not `max_active`
(ADR 0332): it waits behind other jobs only, and an agent never waits behind it. Both caps count the
sandboxes with a pod of their slot (the claim's `tranibor/slot` label); 0 is no ceiling for that slot.

The cap counts sandboxes that HAVE a pod. A suspended one (below) has none: its claim's Ready
reason is `SandboxSuspended`, and it takes no slot. Counting it did, until #3298: three runs
waiting for answers for 4 h 30 held the three slots of a production instance, and six runs
queued behind them beside two idle warm sandboxes.

`renew` replaces the token of a run not yet assigned (its Secret); once pushed, the pod has it.

`suspend`/`resume` (S35-03): around a person's answer to its agent's question, the sandbox is
suspended — the pod goes, the workspace volume stays — and resumed for the SAME run, which is
pushed again to the new pod with a fresh token. The claim's `shutdownTime` holds the policy's
bound (`sandbox.suspend_max_hours`) while it waits: past it the controller deletes everything,
and the orchestrator replays the stage as it would with any other executor.

A resumed sandbox is NOT sent through admission: `resume` brings its pod back at once, even when
the slots are all taken, and the soft cap is exceeded until a run ends (ADR 0053, amendment of
2026-12-17). Making it wait for a slot would put a person who already answered behind every run
that arrived since, for as long as new ones keep coming; its sandbox, workspace and run already
exist, so there is nothing to order. The overshoot is bounded by the runs answered at once, and
the queue admits nothing more until the running pods are back under the cap. For the few seconds
before the controller reports the resumed claim as no longer suspended, the queue may admit one
more run; the cap is soft.

What a suspended sandbox still holds is its workspace volume: the PVC stays until the run is
resumed and ends, or the bound passes. So on a namespace with a PVC or storage quota, the volume
quota, not `max_active`, may be the limit: suspended runs, warm sandboxes and finished ones within
`ttl_seconds` all hold one, and a claim that finds no room for its volume does not bind. Size the
quota for `max_active` + the warm pool + the questions that may wait at once, or shorten
`sandbox.suspend_max_hours`.

The API is PINNED: `agents.x-k8s.io/v1beta1` and `extensions.agents.x-k8s.io/v1beta1`, as served
by the release in `infra/operators/agent-sandbox/`. What the executor writes is validated
against that release's CRD schemas in the tests (`tests/fixtures/agent_sandbox/`).
"""

from __future__ import annotations

import base64
import contextlib
import json
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from tranibor_contracts import ExecutorKind, wire
from tranibor_core.admission_order import Slot
from tranibor_core.agent_isolation import SEPARATE_AGENT
from tranibor_core.domain import (
    LENT_SUBSCRIPTION_ENV,
    NODE_LOST,
    RUN_GATEWAY_KEY_ENV,
    RUN_PROVIDER_ENV,
    RUN_REMOTE_TOKEN_ENV,
    WAITING_CAPACITY,
    ExecRef,
    ExecStatus,
    StageJobSpec,
    utcnow,
)
from tranibor_core.exit_codes import explanation
from tranibor_core.runner_capacity import RunnerCapacity, WarmPool, shape_of_pod_spec

from ..errors import ConfigurationError, UpstreamError
from ..sealing import key_from_log, seal
from . import egress_gate
from .isolation import refuse_unless_separate
from .label_value import label_value, label_values, refuse_a_long_run_id
from .namespace_room import namespace_room
from .queue_order import (
    admission_order,
    held_by_project,
    next_in_line,
    project_label,
    queue_labels,
    slot_label,
)
from .run_name import run_name
from .tekton import (
    CORE_API,
    GATEWAY_KEY_FIELD,
    LENT_SUBSCRIPTION_FIELD,
    REMOTE_TOKEN_FIELD,
    KubernetesClient,
    _parse_time,
    run_secret_data,
)

#: The operator release whose API this executor speaks. Upgrading it is a change here AND in
#: `infra/operators/agent-sandbox/`, proved by `make test-cluster` on a cluster that has it.
AGENT_SANDBOX_RELEASE = "v1.0.6"
SANDBOX_API = "/apis/agents.x-k8s.io/v1beta1"
EXTENSIONS_API = "/apis/extensions.agents.x-k8s.io/v1beta1"
#: Set on the claim once its run has been pushed to the sandbox: the push happens once.
ASSIGNED = wire.label("assigned-at", domain=False)
#: Set on the claim with it: the uid of the pod the run was pushed to. Another uid, later, is another pod,
#: which holds nothing of the run.
ASSIGNED_POD = wire.label("assigned-pod-uid", domain=False)
#: The `DisruptionTarget` reasons that take a pod away from its run through no doing of the agent's.
DISRUPTIONS = frozenset(
    {"DeletionByTaintManager", "EvictionByEvictionAPI", "PreemptionByScheduler", "DeletionByPodGC"}
)
#: On the run's Secret while the run waits for a slot (`queue`), before any claim exists.
QUEUED = wire.label("queued", domain=False)
#: The run's identifier, on its Secret and its claim, and the key the queue lists them by.
RUN_ID = wire.label("run-id", domain=False)
#: The former keys of `ASSIGNED` and `QUEUED` (ADR 0226, R9b). Neither read nor written since 0.34.0, only
#: deleted where the new key changes: a worker of 0.33.x, during the rolling upgrade, reads the former key
#: first, and would otherwise see the value it left behind (a run still queued, a sandbox still assigned).
STALE_KEYS = {"assigned-at": "choregos/assigned-at", "queued": "choregos/queued"}
#: The warm pool claims are made from (ADR 0226, R9b): the chart renders `tranibor-runner` alone.
WARM_POOL = "tranibor-runner"
#: The former pool, refused by `warm_pool_of` when a connector still names it.
REMOVED_WARM_POOL = "choregos-runner"
#: Where the controller records the name of a sandbox's pod when it is not the sandbox's own.
POD_NAME_ANNOTATION = "agents.x-k8s.io/pod-name"


#: Seconds a finished claim keeps its sandbox and volume: long enough to read the pod's end and
#: its log, which takes the orchestrator one status poll; not an hour of a volume per stage.
DEFAULT_TTL_SECONDS = 300

#: A pod log is read for the `runner` container by name: with the agent in a container of its own
#: (ADR 0146) the pod has two, and the API server refuses a log request that does not choose. The
#: agent container's log is the launcher's and the agent's own output, which is never the runner's
#: assignment key nor what the platform archives.
RUNNER_LOG = {"container": "runner"}


class AgentSandboxExecutor:
    kind = ExecutorKind.AGENT_SANDBOX
    #: What every warm pool can do; `separate_agent` too when its template has the agent's container
    #: (`pool_capabilities`), which the instance knows from `agent_isolation`.
    capabilities: frozenset[str] = frozenset({"queue", "renew", "snapshot", "suspend", "resume"})

    @classmethod
    def pool_capabilities(cls, agent_isolation: str) -> frozenset[str]:
        """What a pool whose template the chart rendered under `agent_isolation` can do: a sandbox
        cannot gain a container once made, so `separate_agent` is the template's, never a claim's."""
        extra = {SEPARATE_AGENT} if agent_isolation == "container" else set()
        return frozenset(cls.capabilities | extra)

    def __init__(  # noqa: PLR0913 - one option per deployment knob
        self,
        client: KubernetesClient | None = None,
        *,
        warm_pool: str = WARM_POOL,
        assignment_port: int = 8765,
        runtime_class: str | None = None,
        pool_image: str | None = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_active: int = 0,
        env_from_secrets: list[str] | None = None,
        http: httpx.AsyncClient | None = None,
        max_active_jobs: int = 0,
        agent_isolation: str = "process",
        max_active_per_project: int = 0,
    ) -> None:
        self.client = client or KubernetesClient()
        self.warm_pool = warm_pool
        # The template's shape (ADR 0146): with the agent's container under `container`, without it
        # under `process`. The chart renders the template and tells the workers from one value.
        self.capabilities = self.pool_capabilities(agent_isolation)
        self.agent_isolation = agent_isolation
        self.assignment_port = int(assignment_port)
        # The template's RuntimeClass. A claim cannot choose another one: the pool's pods are
        # already made. A run whose policy asks for a different one is refused, not run.
        self.runtime_class = runtime_class or None
        # The image the warm pool's pods are made from. A claim cannot choose another one either.
        # Unknown (None): the executor cannot tell an override from the default, so it checks nothing.
        self.pool_image = pool_image or None
        self.ttl_seconds = int(ttl_seconds)
        self.max_active = max(0, int(max_active))
        # The `job` steps' own cap (ADR 0332): they never take an agent's slot. 0 = no ceiling.
        self.max_active_jobs = max(0, int(max_active_jobs))
        # How many agent slots one project holds at once in the namespace (ADR 0333): every project of
        # the release shares its namespace, and one project's burst must not take every slot. 0 = no share.
        self.max_active_per_project = max(0, int(max_active_per_project))
        # Deployment-wide Secrets (git identity, backend key) a `k8s_job` pod mounts with
        # `envFrom`. A warm pod must not hold them: they are read and pushed WITH the assignment.
        self.env_from_secrets = list(env_from_secrets or [])
        self.http = http or httpx.AsyncClient(timeout=10.0)

    def _name(self, run_id: str) -> str:
        return run_name(run_id, prefix="run-", limit=63)

    def _ref(self, name: str, namespace: str, run_id: str) -> ExecRef:
        return ExecRef(kind=self.kind, name=name, namespace=namespace, run_id=run_id)

    def _claims(self, namespace: str) -> str:
        return f"{EXTENSIONS_API}/namespaces/{namespace}/sandboxclaims"

    def _secrets(self, namespace: str) -> str:
        return f"{CORE_API}/namespaces/{namespace}/secrets"

    # ───────────────────────────── start ─────────────────────────────

    async def start(self, spec: StageJobSpec) -> ExecRef:
        """Idempotent by `run_id`: a second start finds the claim, or the run still queued."""
        refuse_unless_separate(str(self.kind), self.capabilities, spec)
        refuse_a_long_run_id(spec.run_id)
        if spec.agent_container is not None:
            raise ConfigurationError(
                "a hosted agent's container runs beside the runner in one pod (ADR 0080), which a "
                "warm-pool sandbox, made before the run, cannot have; use `runner.executor: k8s_job` "
                "for hosted agents"
            )
        if spec.services:
            raise ConfigurationError(
                f"the run asks for services beside it ({', '.join(s.name for s in spec.services)}, "
                "ADR 0312 §2), which a warm-pool sandbox, made before the run, cannot have; set "
                "`runner.customImageExecutor: k8s_job` for the steps of a project that declares them"
            )
        refusal = runtime_class_refusal(spec.runtime_class, self.runtime_class, self.warm_pool)
        if refusal:
            raise ConfigurationError(refusal)
        if self.pool_image and spec.runner_image and spec.runner_image != self.pool_image:
            raise ConfigurationError(
                f"the run asks for image `{spec.runner_image}`, the warm pool `{self.warm_pool}` runs "
                f"`{self.pool_image}`: a sandbox cannot change image once made, and running the step "
                "in the pool's image would silently substitute it; use `runner.executor: k8s_job` "
                "for steps that name their own image"
            )
        if spec.agent_image and spec.agent_image != self.pool_image:
            raise ConfigurationError(
                f"the run's agent asks for image `{spec.agent_image}` (an agent written in code, ADR 0146 "
                f"§10), the warm pool `{self.warm_pool}` runs its agent's container from its own image: "
                "use `runner.executor: k8s_job` for agents written in code"
            )
        name = self._name(spec.run_id)
        ref = self._ref(name, spec.namespace, spec.run_id)
        claim = await self.client.request("GET", f"{self._claims(spec.namespace)}/{name}")
        existing = await self.client.request("GET", f"{self._secrets(spec.namespace)}/{name}")
        # Before anything is created, patched or overwritten: an object of another run is never adopted.
        _refuse_another_run(spec.run_id, "claim", name, claim)
        _refuse_another_run(spec.run_id, "Secret", name, existing)
        if claim is not None:
            # A REPLAYED start: the claim was made, and what failed may have been handing it
            # the Secret. Without this the Secret stays ownerless and outlives the run.
            await self._own(spec.namespace, name, claim)
            return ref
        if _labels(existing).get(QUEUED) == "true":
            return ref
        await self._write_secret(spec, name, existing)
        if self._bounded(spec.slot):
            # The Secret just written is in the queue: the run takes a free slot only if no run ranked
            # before it waits for one (ADR 0332), so a new run never jumps a waiting one of a better class,
            # and only if its project does not hold its share already (ADR 0333).
            queue = await self._queue(spec.namespace)
            if not queue.next_in_line(name, spec.slot, self._cap(spec.slot), self._share(spec.slot)):
                return ref  # queued: the Secret alone, no claim, no pod
        try:
            await self._claim(spec.namespace, name)
        except Exception:
            await self._drop_secret_without_claim(spec.namespace, name)
            raise
        return ref

    async def _drop_secret_without_claim(self, namespace: str, name: str) -> None:
        """The claim could not be made: the Secret written just before it has no owner.

        Deleted only if the claim really does not exist — a lost answer after a successful
        create would otherwise leave the run without its token. In doubt (the API does not
        answer), it is left: the replayed start hands it to the claim or rewrites it.
        """
        with contextlib.suppress(Exception):  # the original error is the one to raise
            if await self.client.request("GET", f"{self._claims(namespace)}/{name}") is None:
                await self.client.request("DELETE", f"{self._secrets(namespace)}/{name}")

    async def _write_secret(self, spec: StageJobSpec, name: str, existing: Any) -> None:
        """The run's token, and what its assignment needs, written even if a Secret of this
        name exists: a replayed run must not start with the token of the run before."""
        assignment = {
            "run_id": spec.run_id,
            "api_url": spec.api_url,
            "env": dict(spec.env),
            "timeout_minutes": spec.timeout_minutes,
            "labels": {
                RUN_ID: spec.run_id,
                wire.label("project", domain=False): spec.project_slug,
                **spec.labels,
                # On the claim too: the cap of each slot counts the claims of that slot (ADR 0332).
                **queue_labels(spec),
            },
        }
        queued = "true" if self._bounded(spec.slot) else "false"
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": name,
                "namespace": spec.namespace,
                "labels": {
                    RUN_ID: spec.run_id,
                    QUEUED: queued,
                    **queue_labels(spec),
                },
            },
            "type": "Opaque",
            "data": {
                **run_secret_data(spec),
                "assignment": _b64(json.dumps(assignment, sort_keys=True)),
            },
        }
        if existing is not None:
            await self.client.request("PUT", f"{self._secrets(spec.namespace)}/{name}", json=secret)
        else:
            await self.client.request("POST", self._secrets(spec.namespace), json=secret)

    async def _claim(self, namespace: str, name: str) -> None:
        """Creates the run's SandboxClaim from what its Secret holds, then hands the Secret to
        the claim (owner reference): deleting the claim deletes the token."""
        secret = await self.client.request("GET", f"{self._secrets(namespace)}/{name}")
        assignment = _assignment(secret)
        shutdown = utcnow() + timedelta(minutes=int(assignment.get("timeout_minutes", 120)))
        claim = {
            "apiVersion": "extensions.agents.x-k8s.io/v1beta1",
            "kind": "SandboxClaim",
            "metadata": {
                "name": name,
                "namespace": namespace,
                "labels": label_values(assignment.get("labels")),
            },
            "spec": {
                "warmPoolRef": {"name": self.warm_pool},
                # The stage's budget, enforced by the controller even if nobody polls anymore.
                "lifecycle": {
                    "shutdownTime": shutdown.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "shutdownPolicy": "Delete",
                    "ttlSecondsAfterFinished": self.ttl_seconds,
                },
                # An annotation, not a label: claim labels must be in the controller's allowlisted
                # domains. It tells whoever looks at the pod which run it serves.
                "additionalPodMetadata": {"annotations": {RUN_ID: str(assignment.get("run_id", ""))}},
            },
        }
        created = await self.client.request("POST", self._claims(namespace), json=claim)
        await self._own(namespace, name, created)

    async def _own(self, namespace: str, name: str, claim: Any) -> None:
        """Hands the run's Secret to its claim (owner reference), and takes it off the queue.
        Idempotent: a replayed start calls it again on the claim it finds."""
        patch: dict[str, Any] = {"metadata": {"labels": {QUEUED: "false", STALE_KEYS["queued"]: None}}}
        uid = ((claim or {}).get("metadata") or {}).get("uid") if isinstance(claim, dict) else None
        if uid:
            patch["metadata"]["ownerReferences"] = [
                {
                    "apiVersion": "extensions.agents.x-k8s.io/v1beta1",
                    "kind": "SandboxClaim",
                    "name": name,
                    "uid": uid,
                }
            ]
        await self.client.request(
            "PATCH",
            f"{self._secrets(namespace)}/{name}",
            json=patch,
            headers={"Content-Type": "application/merge-patch+json"},
        )

    # ───────────────────────────── capacity ─────────────────────────────

    async def describe_capacity(self, namespace: str) -> RunnerCapacity:
        """What this executor's runs may hold in `namespace` (ADR 0340): its caps, and the pod its warm pool
        makes, read from the pool and its template. What cannot be read is said in `gaps`, never guessed."""
        capacity = RunnerCapacity(
            executor=str(self.kind.value),
            namespace=namespace,
            max_active=self.max_active,
            max_active_jobs=self.max_active_jobs,
            max_active_per_project=self.max_active_per_project,
            agent_isolation=self.agent_isolation,
        )
        # The namespace's quotas and what the runs' pods use now (ADR 0340, round 2).
        quotas, usage, gaps = await namespace_room(self.client, namespace)
        capacity = capacity.model_copy(update={"quotas": quotas, "usage": usage, "gaps": gaps})
        try:
            pool = await self.client.request(
                "GET", f"{EXTENSIONS_API}/namespaces/{namespace}/sandboxwarmpools/{self.warm_pool}"
            )
        except Exception as exc:  # a missing right or an operator not installed: said, not raised
            return capacity.model_copy(update={"gaps": [*gaps, f"warm pool {self.warm_pool}: {exc}"[:300]]})
        if pool is None:
            return capacity.model_copy(
                update={"gaps": [*gaps, f"warm pool {self.warm_pool} not found in {namespace}"]}
            )
        spec, status = pool.get("spec") or {}, pool.get("status") or {}
        warm = WarmPool(
            name=self.warm_pool,
            desired=int(spec.get("replicas") or 0),
            ready=int(status.get("readyReplicas") or 0),
        )
        template_name = str((spec.get("sandboxTemplateRef") or {}).get("name") or self.warm_pool)
        try:
            template = await self.client.request(
                "GET", f"{EXTENSIONS_API}/namespaces/{namespace}/sandboxtemplates/{template_name}"
            )
        except Exception as exc:
            gap = f"template {template_name}: {exc}"[:300]
            return capacity.model_copy(update={"warm_pool": warm, "gaps": [*gaps, gap]})
        if template is None:
            gap = f"template {template_name} not found in {namespace}"
            return capacity.model_copy(update={"warm_pool": warm, "gaps": [*gaps, gap]})
        tspec = template.get("spec") or {}
        pod_spec = (tspec.get("podTemplate") or {}).get("spec") or {}
        shape = shape_of_pod_spec(pod_spec, tspec.get("volumeClaimTemplates"))
        return capacity.model_copy(update={"warm_pool": warm, "shape": shape})

    # ───────────────────────────── queue ─────────────────────────────

    def _cap(self, slot: Slot) -> int:
        """The cap of a slot (ADR 0332): the agents' `max_active`, the jobs' `max_active_jobs`."""
        return self.max_active_jobs if slot == Slot.JOB else self.max_active

    def _share(self, slot: Slot) -> int:
        """The agent slots one project may hold (ADR 0333); a job's slot has no share."""
        return self.max_active_per_project if slot == Slot.AGENT else 0

    def _bounded(self, slot: Slot) -> bool:
        """Whether a run of this slot may have to wait: its slot has a cap, or a project's share."""
        return bool(self._cap(slot) or self._share(slot))

    async def _queue(self, namespace: str) -> _Queue:
        """How many runs of each slot hold a sandbox with a pod, how many are suspended, and which wait —
        in admission order (ADR 0332). A suspended sandbox has no pod and takes no slot (#3298)."""
        claims = await self.client.request(
            "GET",
            self._claims(namespace),
            params={"labelSelector": RUN_ID},
        )
        live = [claim for claim in (claims or {}).get("items", []) if not _finished(claim)]
        suspended = sum(1 for claim in live if _suspended(claim))
        secrets = await self.client.request(
            "GET", self._secrets(namespace), params={"labelSelector": f"{QUEUED}=true"}
        )
        waiting = admission_order((secrets or {}).get("items", []))
        running = [claim for claim in live if not _suspended(claim)]
        agents = [claim for claim in running if slot_label(claim) == Slot.AGENT]
        return _Queue(
            active=len(agents),
            suspended=suspended,
            waiting=waiting,
            active_jobs=len(running) - len(agents),
            held=held_by_project(agents),
        )

    async def _admit(self, ref: ExecRef, queue: _Queue) -> bool:
        """Creates this run's claim if a slot of its kind is free AND it is next in admission order (ADR
        0332); at once when its slot has no ceiling."""
        namespace = ref.namespace or ""
        slot = queue.slot(ref.name)
        if self._bounded(slot) and not queue.next_in_line(ref.name, slot, self._cap(slot), self._share(slot)):
            return False
        try:
            await self._claim(namespace, ref.name)
        except Exception:
            # A failed admission is not the end of the run: it stays queued, the next poll
            # retries, and the wait is visible ("waiting for a slot").
            return False
        return True

    # ───────────────────────────── status ─────────────────────────────

    async def status(self, ref: ExecRef) -> ExecStatus:
        namespace = ref.namespace or ""
        claim = await self.client.request("GET", f"{self._claims(namespace)}/{ref.name}")
        if claim is None:
            secret = await self.client.request("GET", f"{self._secrets(namespace)}/{ref.name}")
            if _labels(secret).get(QUEUED) != "true":
                return ExecStatus(state="unknown", message="SandboxClaim not found")
            if not (self.max_active or self.max_active_jobs or self.max_active_per_project):
                return ExecStatus(state="pending", message="waiting for a slot")
            queue = await self._queue(namespace)
            if await self._admit(ref, queue):
                return ExecStatus(state="pending", admitted_at=utcnow())  # its claim was made just now
            slot = queue.slot(ref.name)
            return ExecStatus(
                state="pending", message=queue.why(ref.name, self._cap(slot), self._share(slot))
            )
        # The claim is the slot (ADR 0326): it exists from the run's admission on.
        admitted = _parse_time((claim.get("metadata") or {}).get("creationTimestamp"))
        return (await self._claimed(ref, claim)).model_copy(update={"admitted_at": admitted})

    async def _claimed(self, ref: ExecRef, claim: dict[str, Any]) -> ExecStatus:
        """The status of a run that holds its claim, read from the sandbox bound to it."""
        namespace = ref.namespace or ""
        sandbox_name = ((claim.get("status") or {}).get("sandbox") or {}).get("name")
        if not sandbox_name:
            return ExecStatus(state="pending")
        sandbox = await self.client.request(
            "GET", f"{SANDBOX_API}/namespaces/{namespace}/sandboxes/{sandbox_name}"
        )
        if sandbox is None:
            return ExecStatus(state="pending")
        assigned_at = _annotations(claim).get(ASSIGNED)
        ready = _condition(sandbox, "Ready")
        reason = str(ready.get("reason") or "")
        if assigned_at and reason not in ("PodSucceeded", "SandboxSuspended", "SandboxExpired"):
            lost = await self._pod_lost(namespace, claim, sandbox)
            if lost:
                return ExecStatus(
                    state="unknown", reason=NODE_LOST, message=lost, started_at=_parse_time(assigned_at)
                )
        if reason == "PodSucceeded":
            return ExecStatus(
                state="succeeded", exit_code=0, started_at=_parse_time(assigned_at), ended_at=utcnow()
            )
        if reason == "PodFailed":
            code, cause = await self._diagnostic(namespace, sandbox)
            return ExecStatus(
                state="failed",
                exit_code=code,
                message=(cause or str(ready.get("message") or "pod failed"))[:700],
                started_at=_parse_time(assigned_at),
                ended_at=utcnow(),
            )
        if reason == "SandboxSuspended":
            return ExecStatus(state="pending", message="suspended: waiting for a person's answer")
        if reason == "SandboxExpired":
            return ExecStatus(state="failed", message="the sandbox expired (stage budget reached)")
        if ready.get("status") != "True":
            return await self._not_ready(namespace, claim, sandbox, ready, assigned_at)
        if not assigned_at:
            assigned_at = await self._assign(ref, claim, sandbox)
            if not assigned_at:
                return ExecStatus(state="pending")
        return ExecStatus(state="running", started_at=_parse_time(assigned_at))

    async def _pod_lost(self, namespace: str, claim: dict[str, Any], sandbox: dict[str, Any]) -> str:
        """Why the pod the run was pushed to is lost, or `""` while it is not. The operator makes a new pod
        under the same name, which waits for an assignment: only the uid tells them apart. A run pushed
        before the uid was recorded, or a pod that cannot be read, concludes nothing."""
        pushed_to = _annotations(claim).get(ASSIGNED_POD)
        if not pushed_to:
            return ""
        name = _annotations(sandbox).get(POD_NAME_ANNOTATION) or (sandbox.get("metadata") or {}).get("name")
        try:
            pod = await self.client.request("GET", f"{CORE_API}/namespaces/{namespace}/pods/{name}")
        except UpstreamError:
            return ""
        if pod is None:
            return "the run's pod is gone"
        if (pod.get("metadata") or {}).get("uid") != pushed_to:
            return "the run's pod was replaced by another"
        disrupted = _condition(pod, "DisruptionTarget")
        if disrupted.get("status") == "True" and disrupted.get("reason") in DISRUPTIONS:
            return f"the run's pod is being removed from its node ({disrupted.get('reason')})"
        return ""

    async def _pod_uid(self, namespace: str, name: str) -> str | None:
        pod = await self.client.request("GET", f"{CORE_API}/namespaces/{namespace}/pods/{name}")
        uid = ((pod or {}).get("metadata") or {}).get("uid")
        return str(uid) if uid else None

    async def _assign(self, ref: ExecRef, claim: dict[str, Any], sandbox: dict[str, Any]) -> str | None:
        """Pushes the run to the pod of the sandbox bound to ITS claim; marks the claim.

        The only moment a token leaves its Secret, and it leaves SEALED (ADR 0053): to the public
        key the pod printed at boot, read here through the API server (`pods/log` — the API
        server reaches the kubelet over authenticated TLS, so the pod network cannot swap the
        key), and bound to the run id. Only the run id crosses the pod network in clear. A pod
        that printed no key gets nothing. The runner accepts one assignment: the same run again
        (a lost answer, a retried poll) is answered 200, another run 409 — and a 409 means this
        sandbox is not clean, so the run fails rather than share it.
        """
        namespace = ref.namespace or ""
        ips = (sandbox.get("status") or {}).get("podIPs") or []
        if not ips:
            return None
        pod = _annotations(sandbox).get(POD_NAME_ANNOTATION) or sandbox.get("metadata", {}).get("name")
        # Read before the key: a pod replaced in between is then told from the one recorded.
        pod_uid = await self._pod_uid(namespace, str(pod))
        log = await self.client.request(
            "GET", f"{CORE_API}/namespaces/{namespace}/pods/{pod}/log", params=RUNNER_LOG
        )
        public_key = key_from_log(str(log or ""))
        if public_key is None:
            return None  # no key printed (yet): nothing is sent
        secret = await self.client.request("GET", f"{self._secrets(namespace)}/{ref.name}")
        if secret is None:
            raise UpstreamError("kubernetes", f"the Secret of run {ref.run_id} is gone before its assignment")
        assignment = _assignment(secret)
        env = await self._shared_env(namespace)
        env.update({str(k): str(v) for k, v in (assignment.get("env") or {}).items()})
        # The run's gateway key, sealed with its token (#523): the runner reads it from its env.
        gateway_key = (secret.get("data") or {}).get(GATEWAY_KEY_FIELD)
        if gateway_key:
            env[RUN_GATEWAY_KEY_ENV] = base64.b64decode(gateway_key).decode()
        # The access token of a remote agent (ADR 0062) travels the same sealed way.
        remote_token = (secret.get("data") or {}).get(REMOTE_TOKEN_FIELD)
        if remote_token:
            env[RUN_REMOTE_TOKEN_ENV] = base64.b64decode(remote_token).decode()
        # The subscription its work owner lent to the platform (ADR 0297 §5), sealed the same way, under the
        # name the vendor's CLI of the run's provider reads; a Secret without one names no such variable.
        lent = (secret.get("data") or {}).get(LENT_SUBSCRIPTION_FIELD)
        lent_variable = LENT_SUBSCRIPTION_ENV.get(env.get(RUN_PROVIDER_ENV, ""))
        if lent and lent_variable:
            env[lent_variable] = base64.b64decode(lent).decode()
        run_id = str(assignment.get("run_id") or ref.run_id)
        payload = {
            "run_id": run_id,
            "sealed": seal(
                public_key,
                run_id,
                {
                    "api_url": assignment.get("api_url", ""),
                    "run_token": base64.b64decode((secret.get("data") or {}).get("token", "")).decode(),
                    "env": env,
                },
            ),
        }
        try:
            response = await self.http.post(
                f"http://{_host(ips[0])}:{self.assignment_port}/assign", json=payload
            )
        except httpx.HTTPError:
            return None  # not listening yet: the next poll retries
        if response.status_code == 409:
            raise UpstreamError(
                "agent-sandbox",
                f"sandbox {sandbox.get('metadata', {}).get('name')} already serves another run: refused",
                status_code=409,
            )
        if response.status_code >= 400:
            return None
        stamp = utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        await self.client.request(
            "PATCH",
            f"{self._claims(namespace)}/{ref.name}",
            json={
                "metadata": {
                    "annotations": {ASSIGNED: stamp, ASSIGNED_POD: pod_uid, STALE_KEYS["assigned-at"]: None}
                }
            },
            headers={"Content-Type": "application/merge-patch+json"},
        )
        return stamp

    async def _not_ready(
        self,
        namespace: str,
        claim: dict[str, Any],
        sandbox: dict[str, Any],
        ready: dict[str, Any],
        assigned_at: str | None,
    ) -> ExecStatus:
        """A sandbox not Ready: still starting, or, unassigned, waiting for capacity it says it lacks."""
        if not assigned_at:
            why = await self._why_not_starting(namespace, claim, sandbox, ready)
            if why:
                return ExecStatus(state="pending", message=why, reason=WAITING_CAPACITY)
        return ExecStatus(state="running" if assigned_at else "pending", started_at=_parse_time(assigned_at))

    async def _why_not_starting(
        self, namespace: str, claim: dict[str, Any], sandbox: dict[str, Any], ready: dict[str, Any]
    ) -> str:
        """Why an admitted run's sandbox has no pod that starts, once it has waited `CAPACITY_GRACE`: a pod
        or volume the namespace's quota refused (the controller writes the refusal into the sandbox's
        `Ready` condition), or a pod no node takes (its `PodScheduled` condition, an unbound volume
        included). Empty while it is early, or when nothing says why. Reads only what the run's status
        already reads: the sandbox, and its pod. Never raises: a refused read says nothing."""
        created = _parse_time((claim.get("metadata") or {}).get("creationTimestamp"))
        if created is None or utcnow() - created < CAPACITY_GRACE:
            return ""
        refused = _quota_refusal(str(ready.get("message") or ""))
        if refused:
            return refused
        name = _annotations(sandbox).get(POD_NAME_ANNOTATION) or (sandbox.get("metadata") or {}).get("name")
        try:
            pod = await self.client.request("GET", f"{CORE_API}/namespaces/{namespace}/pods/{name}")
        except UpstreamError:
            return ""
        scheduled = _condition(pod, "PodScheduled")
        if scheduled.get("status") != "False":
            return ""
        said = str(scheduled.get("message") or scheduled.get("reason") or "")
        if "unbound" in said and "PersistentVolumeClaim" in said:
            return f"{CAPACITY_PREFIX}the workspace volume is not bound yet"
        return f"{CAPACITY_PREFIX}no node fits the sandbox ({_first_clause(said)})"[:300]

    async def _shared_env(self, namespace: str) -> dict[str, str]:
        env: dict[str, str] = {}
        for name in self.env_from_secrets:
            secret = await self.client.request("GET", f"{self._secrets(namespace)}/{name}")
            for key, value in ((secret or {}).get("data") or {}).items():
                env[str(key)] = base64.b64decode(value).decode()
        return env

    async def _pod_name(self, namespace: str, name: str) -> str | None:
        claim = await self.client.request("GET", f"{self._claims(namespace)}/{name}")
        sandbox_name = (((claim or {}).get("status") or {}).get("sandbox") or {}).get("name")
        if not sandbox_name:
            return None
        sandbox = await self.client.request(
            "GET", f"{SANDBOX_API}/namespaces/{namespace}/sandboxes/{sandbox_name}"
        )
        return _annotations(sandbox).get(POD_NAME_ANNOTATION) or str(sandbox_name)

    async def _diagnostic(self, namespace: str, sandbox: dict[str, Any]) -> tuple[int | None, str]:
        """The runner container's exit code and reason, read on the sandbox's pod. Never logs."""
        name = _annotations(sandbox).get(POD_NAME_ANNOTATION) or sandbox.get("metadata", {}).get("name")
        pod = await self.client.request("GET", f"{CORE_API}/namespaces/{namespace}/pods/{name}")
        gate = egress_gate.gate_failure(pod)
        if gate is not None:
            return gate
        states = ((pod or {}).get("status") or {}).get("containerStatuses") or []
        runner = next((c for c in states if c.get("name") == "runner"), states[0] if states else None)
        if runner is None:
            return None, ""
        terminated = (runner.get("state") or {}).get("terminated") or (runner.get("lastState") or {}).get(
            "terminated"
        )
        if terminated:
            code = terminated.get("exitCode")
            meaning = explanation(code)
            reason = str(terminated.get("reason") or "terminated")
            return code, f"runner exited with {code} ({reason}{': ' + meaning if meaning else ''})"
        waiting = (runner.get("state") or {}).get("waiting")
        if waiting:
            return None, f"runner never started: {waiting.get('reason')}"
        return None, ""

    # ──────────────────────── suspend and resume (S35-03) ────────────────────────

    async def suspend(self, ref: ExecRef, until: datetime) -> bool:
        """Suspends the run's sandbox while a person answers its agent's question.

        The pod goes; the sandbox and its workspace volume stay. The claim's `shutdownTime`
        becomes `until` (the policy's `sandbox.suspend_max_hours`), and its
        `ttlSecondsAfterFinished` is dropped — the runner exited after asking, and that clock
        would otherwise delete the sandbox an hour later. So the bound is held by the
        controller itself: past it, the claim, the sandbox and the volume are deleted even if
        no workflow is there to say so. False when there is nothing left to suspend.
        """
        namespace = ref.namespace or ""
        claim = await self.client.request("GET", f"{self._claims(namespace)}/{ref.name}")
        sandbox_name = (((claim or {}).get("status") or {}).get("sandbox") or {}).get("name")
        if not sandbox_name:
            return False
        await self._patch_claim(
            namespace,
            ref.name,
            {"spec": {"lifecycle": {"shutdownTime": _rfc3339(until), "ttlSecondsAfterFinished": None}}},
        )
        await self.client.request(
            "PATCH",
            f"{SANDBOX_API}/namespaces/{namespace}/sandboxes/{sandbox_name}",
            json={"spec": {"operatingMode": "Suspended"}},
            headers={"Content-Type": "application/merge-patch+json"},
        )
        return True

    async def resume(
        self, ref: ExecRef, run_token: str, until: datetime, *, gateway_key: str | None = None
    ) -> bool:
        """Brings the suspended sandbox back for the SAME run, with its workspace.

        A new pod comes up on the same volume and waits for an assignment, like a warm one: the
        next `status` pushes it the run again, with `run_token` — a fresh one, the first having
        expired during the wait — and `gateway_key`, the fresh key of the continuation (#523).
        `until` is the new stage deadline. False when the sandbox is gone (the bound passed,
        someone deleted it): the caller then replays the stage.

        Not through admission: the pod comes back even when every slot is taken (the module's
        docstring says why), so a person who answered never waits behind the queue.
        """
        namespace = ref.namespace or ""
        claim = await self.client.request("GET", f"{self._claims(namespace)}/{ref.name}")
        sandbox_name = (((claim or {}).get("status") or {}).get("sandbox") or {}).get("name")
        if not sandbox_name:
            return False
        sandbox = await self.client.request(
            "GET", f"{SANDBOX_API}/namespaces/{namespace}/sandboxes/{sandbox_name}"
        )
        if sandbox is None:
            return False
        await self.renew(ref, run_token, gateway_key=gateway_key)
        await self._patch_claim(
            namespace,
            ref.name,
            {
                "metadata": {
                    "annotations": {ASSIGNED: None, ASSIGNED_POD: None, STALE_KEYS["assigned-at"]: None}
                },
                "spec": {
                    "lifecycle": {
                        "shutdownTime": _rfc3339(until),
                        "ttlSecondsAfterFinished": self.ttl_seconds,
                    }
                },
            },
        )
        await self.client.request(
            "PATCH",
            f"{SANDBOX_API}/namespaces/{namespace}/sandboxes/{sandbox_name}",
            json={"spec": {"operatingMode": "Running"}},
            headers={"Content-Type": "application/merge-patch+json"},
        )
        return True

    async def _patch_claim(self, namespace: str, name: str, patch: dict[str, Any]) -> None:
        await self.client.request(
            "PATCH",
            f"{self._claims(namespace)}/{name}",
            json=patch,
            headers={"Content-Type": "application/merge-patch+json"},
        )

    # ───────────────────────────── the rest ─────────────────────────────

    async def renew(self, ref: ExecRef, run_token: str, *, gateway_key: str | None = None) -> None:
        """Replaces the token of a run not yet assigned — and its gateway key when one is given
        (a resumed run, #523); the key already there stays otherwise. Its Secret is the only copy
        until the push; once pushed, the pod has both and this changes nothing it reads."""
        namespace = ref.namespace or ""
        secret = await self.client.request("GET", f"{self._secrets(namespace)}/{ref.name}")
        if secret is None:
            return
        secret.setdefault("data", {})["token"] = _b64(run_token)
        if gateway_key:
            secret["data"][GATEWAY_KEY_FIELD] = _b64(gateway_key)
        await self.client.request("PUT", f"{self._secrets(namespace)}/{ref.name}", json=secret)

    async def logs(self, ref: ExecRef) -> AsyncIterator[str]:
        """The runner pod's log, as `k8s_job` and `tekton` give theirs (S36 archives it)."""
        namespace = ref.namespace or ""
        pod = await self._pod_name(namespace, ref.name)
        if not pod:
            return
        text = await self.client.request(
            "GET", f"{CORE_API}/namespaces/{namespace}/pods/{pod}/log", params=RUNNER_LOG
        )
        for line in str(text or "").splitlines():
            yield line

    async def cancel(self, ref: ExecRef) -> None:
        """Deletes the claim — the controller deletes its sandbox, pod and volume — and the
        run's Secret, which a queued run has without a claim to own it."""
        namespace = ref.namespace or ""
        await self.client.request(
            "DELETE", f"{self._claims(namespace)}/{ref.name}", json={"propagationPolicy": "Background"}
        )
        await self.client.request("DELETE", f"{self._secrets(namespace)}/{ref.name}")


@dataclass(frozen=True)
class _Queue:
    """The namespace as admission sees it: claims with a pod (agents' and jobs'), suspended ones, Secrets
    waiting in admission order (ADR 0332)."""

    active: int
    suspended: int
    waiting: list[dict[str, Any]]
    active_jobs: int = 0
    #: The agent slots each project holds (ADR 0333).
    held: Counter[str] = dataclass_field(default_factory=Counter)

    def slot(self, name: str) -> Slot:
        """The slot of a waiting run, as its Secret's label says; an agent's when it says nothing."""
        return next(
            (slot_label(s) for s in self.waiting if (s.get("metadata") or {}).get("name") == name), Slot.AGENT
        )

    def line(self, slot: Slot) -> list[str]:
        """The names of the runs waiting for a slot of this kind, in admission order."""
        return [str((s.get("metadata") or {}).get("name")) for s in self.waiting if slot_label(s) == slot]

    def next_in_line(self, name: str, slot: Slot, cap: int, share: int = 0) -> bool:
        """A slot of its kind is free, no more runs ranked before this one wait than slots are free, and its
        project does not hold its share (ADR 0333; `cap` 0: no ceiling, `share` 0: no share)."""
        line = [s for s in self.waiting if slot_label(s) == slot]
        free = cap - (self.active_jobs if slot == Slot.JOB else self.active) if cap else len(line)
        return name in next_in_line(line, free, held=self.held, per_project=share)

    def why(self, name: str, cap: int, share: int = 0) -> str:
        """What a waiting run says: the slots taken, its project's share, the runs before it, the suspended
        sandboxes."""
        slot = self.slot(name)
        names = self.line(slot)
        ahead = names.index(name) if name in names else len(names)
        taken, kind = (self.active_jobs, "job") if slot == Slot.JOB else (self.active, "runner")
        parts = [f"{taken} of {cap} {kind} slots taken in the namespace"] if cap else []
        project = next(
            (project_label(s) for s in self.waiting if (s.get("metadata") or {}).get("name") == name), ""
        )
        if share and project and self.held[project] >= share:
            parts.append(f"its project holds {self.held[project]} of its {share}")
        if ahead:
            parts.append(f"{ahead} queued before it")
        if self.suspended:
            parts.append(f"{self.suspended} suspended, waiting for an answer, take none")
        return f"waiting for a slot ({'; '.join(parts)})" if parts else "waiting for a slot"


def warm_pool_of(configured: str | None, deployment: str | None) -> str:
    """The pool a connector's claims are made from: its own `warm_pool`, else the deployment's
    (`TRANIBOR_SANDBOX_WARM_POOL`, which the chart sets), else `tranibor-runner`.

    The former pool, the form's default before 0.30.0, is no longer rendered since 0.34.0 (ADR 0226, R9b):
    a connector that still names it is refused, with the name to write, rather than left to claim from a
    pool that does not exist (a claim that never binds, a run that never starts).
    """
    if configured == REMOVED_WARM_POOL:
        raise ConfigurationError(
            f"the warm pool `{REMOVED_WARM_POOL}` was removed in 0.34.0 (ADR 0226): set the runtime "
            f"connector's `warm_pool` to `{WARM_POOL}`, or leave it empty for the deployment's pool"
        )
    if configured:
        return configured
    return deployment or WARM_POOL


def runtime_class_refusal(asked: str | None, pool_runtime: str | None, warm_pool: str) -> str | None:
    """Why a warm pool cannot honour a run's RuntimeClass, or None when it can.

    ONE comparison for the executor (at `start`) and for the API (`/readiness`, before any run),
    so they cannot disagree. `asked` is the run's class (None: the policy asks for none),
    `pool_runtime` the template's (None or empty: the cluster default)."""
    if asked and asked != (pool_runtime or None):
        return (
            f"the run asks for RuntimeClass `{asked}`, the warm pool "
            f"`{warm_pool}` runs `{pool_runtime or 'the cluster default'}`: a sandbox "
            "cannot change runtime once made; set `runner.runtimeClass` to match the policy"
        )
    return None


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _labels(obj: Any) -> dict[str, str]:
    return dict(((obj or {}).get("metadata") or {}).get("labels") or {}) if isinstance(obj, dict) else {}


def _refuse_another_run(run_id: str, kind: str, name: str, obj: Any) -> None:
    """Names are unique per run id: an object of this name that carries another run's id is a digest clash
    or a hand-made object, and adopting it would hand this run another's sandbox, or overwrite its token.
    No label (an object of an older version), or the same id, is adopted: `start` stays replayable. A claim's
    label went through `label_value`, a Secret's did not: both sides do."""
    found = _labels(obj).get(RUN_ID)
    if found is not None and label_value(found) != label_value(run_id):
        raise ConfigurationError(
            f"the {kind} `{name}` belongs to run `{found}`, not to run `{run_id}`: two runs would share "
            "one executor name (a digest clash, or an object made by hand), so it is refused, not adopted; "
            "delete the object if it is a leftover"
        )


def _annotations(obj: Any) -> dict[str, str]:
    return dict(((obj or {}).get("metadata") or {}).get("annotations") or {}) if isinstance(obj, dict) else {}


def _assignment(secret: Any) -> dict[str, Any]:
    raw = ((secret or {}).get("data") or {}).get("assignment", "")
    data: dict[str, Any] = json.loads(base64.b64decode(raw).decode()) if raw else {}
    return data


#: How long an admitted sandbox may take to start before its status says why it does not: a cold start
#: pulls an image and binds a volume in well under a minute, and the reads below are spared until then.
CAPACITY_GRACE = timedelta(seconds=60)
CAPACITY_PREFIX = "waiting for capacity: "


def _quota_refusal(message: str) -> str:
    """The quota refusal in a sandbox's `Ready` message, said briefly: "exceeded quota limits.cpu (requested
    3, used 94, limited 96)". The apiserver lists only the resources that went over."""
    if "exceeded quota" not in message:
        return ""
    parts: dict[str, dict[str, str]] = {}
    for field in ("requested", "used", "limited"):
        marker = f"{field}: "
        start = message.find(marker)
        if start < 0:
            continue
        rest = message[start + len(marker) :]
        stop = min(
            (rest.find(f", {other}: ") for other in ("used", "limited") if f", {other}: " in rest), default=-1
        )
        values = rest[:stop] if stop >= 0 else rest
        parts[field] = dict(
            item.split("=", 1) for item in values.strip().rstrip(".").split(",") if "=" in item
        )
    resources = list(parts.get("requested", {}))
    if not resources:
        return f"{CAPACITY_PREFIX}the namespace's quota refused the sandbox"
    said = ", ".join(
        f"{name} (requested {parts.get('requested', {}).get(name, '?')}, used "
        f"{parts.get('used', {}).get(name, '?')}, limited {parts.get('limited', {}).get(name, '?')})"
        for name in resources
    )
    return f"{CAPACITY_PREFIX}exceeded quota {said}"[:300]


def _first_clause(message: str) -> str:
    """ "0/3 nodes are available: 3 Insufficient cpu. preemption: ..." → "3 Insufficient cpu"."""
    head = message.split(" preemption:", 1)[0].strip().rstrip(".")
    return head.split(": ", 1)[1] if ": " in head else head


def _condition(obj: Any, kind: str) -> dict[str, Any]:
    for condition in ((obj or {}).get("status") or {}).get("conditions") or []:
        if condition.get("type") == kind:
            return dict(condition)
    return {}


def _finished(claim: dict[str, Any]) -> bool:
    if _condition(claim, "Finished").get("status") == "True":
        return True
    return str(_condition(claim, "Ready").get("reason") or "") in {
        "PodSucceeded",
        "PodFailed",
        "SandboxExpired",
    }


def _suspended(claim: dict[str, Any]) -> bool:
    """The claim's sandbox is suspended (S35-03): no pod, its volume kept, waiting for an answer."""
    return str(_condition(claim, "Ready").get("reason") or "") == "SandboxSuspended"


def _rfc3339(instant: datetime) -> str:
    """The instant in UTC, as Kubernetes writes it. A naive one is taken as UTC."""
    if instant.tzinfo is not None:
        instant = instant.astimezone(UTC)
    return instant.strftime("%Y-%m-%dT%H:%M:%SZ")


def _host(ip: str) -> str:
    return f"[{ip}]" if ":" in ip else ip
