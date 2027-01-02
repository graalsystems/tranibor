# SPDX-License-Identifier: Apache-2.0
"""The Kubernetes Job executor: the fallback when Tekton is not available (§2.3).

The same contract as Tekton: one Job per run, one Secret for the token (attached to the Job, so
collected with it), an automatic cleanup through `ttlSecondsAfterFinished`.

DENSITY: one Job per step, with no ceiling, leaves the cluster at the mercy of a spike: ten
tickets that start together make ten pods pulling the same image at the same time, and a
namespace quota that refuses the eleventh with nothing to explain it. The answer here is
Kubernetes' own: `spec.suspend`. A Job created **suspended** has no pod; it waits its turn,
visible, ordered, consuming nothing. Admission happens as the state polls come in (the
orchestrator already polls every run), in the order of ADR 0332: the class the orchestrator gave the run
first (a work item further along, then the others, then the findings agents opened), arrival order within
a class. A Job admitted is never suspended again: nothing is preempted.

A `job` step (ADR 0056) counts against `max_active_jobs`, not `max_active` (ADR 0332): it waits behind
other jobs only, and an agent never waits behind it. 0 is no ceiling for that slot.

This is not a scheduler: the ceiling is SOFT. Two runs can be admitted in the same window and
exceed it by one. That is the price to pay for adding no component, and it is out of all
proportion with the problem it avoids.
"""

from __future__ import annotations

import base64
import contextlib
from collections import Counter
from collections.abc import AsyncIterator, Mapping
from typing import Any

from tranibor_contracts import ExecutorKind, wire
from tranibor_core import sandbox_services
from tranibor_core.admission_order import Slot
from tranibor_core.agent_isolation import SEPARATE_AGENT
from tranibor_core.domain import (
    WAITING_CAPACITY,
    AgentContainer,
    ExecRef,
    ExecStatus,
    StageJobSpec,
    utcnow,
)
from tranibor_core.egress_gate import EgressGate
from tranibor_core.exit_codes import explanation
from tranibor_core.hosted import SHARED_WORKSPACE_AGENT, SHARED_WORKSPACE_RUNNER, native_sidecars_refusal
from tranibor_core.images import IMAGE_WAIT_REASONS
from tranibor_core.runner_capacity import ContainerShape, PodShape, RunnerCapacity, pod_totals

from ..errors import UnsupportedClusterError, UpstreamError
from . import egress_gate, separate_agent
from .capacity_wait import CAPACITY_GRACE, pod_refusal
from .isolation import refuse_unless_separate
from .label_value import label_values, refuse_a_long_run_id
from .namespace_room import namespace_room
from .queue_order import admission_order, held_by_project, next_in_line, queue_labels, slot_label
from .run_name import run_name
from .tekton import (
    CORE_API,
    GATEWAY_KEY_FIELD,
    RUNNER_SERVICE_ACCOUNT,
    KubernetesClient,
    _parse_time,
    run_secret_data,
    runner_env_entries,
)

BATCH_API = "/apis/batch/v1"
#: The name of a hosted agent's container in the run's pod (ADR 0080).
AGENT_CONTAINER = "agent"
#: The volume a hosted container shares with the runner, the copy of the working tree (S41-18).
HOSTED_WORKSPACE_VOLUME = "hosted-workspace"
#: The labels of every pod an agent runs in, the SAME as the warm pool's (`sandbox.yaml`'s
#: `podTemplate`): the network policies that hold an agent's pod select one of them, the chart's
#: `tranibor-runner-egress` by name, a platform's (and the chart's `tranibor-runner-assignment`) by
#: `tranibor/sandbox`. A Job's pod without the sandbox label was outside the platform's run-pod policy
#: and reached Temporal, Redis and the web search from its agent's container (finding #2082);
#: `tests/charts/test_run_pod_labels.py` fails when the two sets part again. Their former values are no
#: longer written since 0.34.0 (ADR 0226, R9b).
RUNNER_POD_LABELS = {
    "app.kubernetes.io/name": "tranibor-runner",
    "app.kubernetes.io/component": "runner",
    wire.label("sandbox", domain=False): "true",
}
#: The label of ONE run, on its Job, its Secret and its pod, and what the executor selects them by:
#: `tranibor/run-id` only since 0.34.0 (ADR 0226, R7). Every Job of 0.30 to 0.33 carries it beside the
#: former key, and a run's Job does not outlive the release before.
RUN_ID = wire.label("run-id", domain=False)


class KubernetesJobExecutor:
    kind = ExecutorKind.K8S_JOB
    # `queue` only: Kubernetes cannot suspend a Job that has ALREADY started without destroying
    # its pod, so neither `suspend` nor `snapshot` here. Saying so rather than letting it be
    # assumed is what will allow plugging in another one without breaking anything.
    #
    # `separate_agent` (ADR 0146): under `container` the pod gets the agent's own container, a native
    # sidecar, on Kubernetes 1.29 or later (`separate_agent.py`); an older cluster is refused at `start`.
    capabilities = frozenset({"queue", "renew", SEPARATE_AGENT})

    def __init__(  # noqa: PLR0913 - one option per deployment knob
        self,
        client: KubernetesClient | None = None,
        *,
        service_account: str | None = None,
        ttl_seconds: int = 3600,
        cpu_limit: str = "2",
        memory_limit: str = "6Gi",
        env_from_secrets: list[str] | None = None,
        max_active: int = 0,
        image_pull_secrets: list[str] | None = None,
        egress_gate: EgressGate | None = None,
        runner_requests: dict[str, str] | None = None,
        runner_limits: dict[str, str] | None = None,
        max_active_jobs: int = 0,
        max_active_per_project: int = 0,
    ) -> None:
        self.client = client or KubernetesClient()
        #: The runners' account: the deployment's, else `tranibor-runner` (ADR 0226, R9b).
        self.service_account = service_account or RUNNER_SERVICE_ACCOUNT
        self.ttl_seconds = ttl_seconds
        # Adjustable: a namespace under a LimitRange refuses the whole pod beyond its per-container
        # ceiling (4 Gi at one operator's tenants), without telling the Job why.
        self.cpu_limit = cpu_limit
        self.memory_limit = memory_limit
        # Secrets injected WHOLE into the agent pod (`envFrom`): git credentials, a backend's
        # token. By reference, never by value: a value copied here would end up in the Job's
        # spec, readable by whoever can read a pod.
        self.env_from_secrets = list(env_from_secrets or [])
        # The number of runs that may run AT THE SAME TIME in a namespace. 0 = no ceiling, the
        # former behaviour: a deployment that says nothing does not change regime overnight.
        self.max_active = max(0, int(max_active))
        # The `job` steps' own cap (ADR 0332): they never take an agent's slot. 0 = no ceiling.
        self.max_active_jobs = max(0, int(max_active_jobs))
        # How many agent slots one project holds at once in a namespace (ADR 0333). 0 = no share.
        self.max_active_per_project = max(0, int(max_active_per_project))
        #: The pull secrets of the runner's pod (S51-09), by name: a job step's named image, or a
        #: hosted agent's, may sit in a private registry project the runner image is not in.
        self.image_pull_secrets = [name for name in (image_pull_secrets or []) if name]
        #: The API server's `/version`, read once: a cluster is not upgraded under a running worker
        #: often enough to read it at every start (S41-16).
        self._server_version: dict[str, Any] | None = None
        #: The egress gate (S80-07f): the pod's first init container, which lets nothing of the agent's
        #: start until a direct connection out is refused. `None`: no gate (the chart's
        #: `runner.egressGate.enabled: false`, or a caller that says nothing).
        self.egress_gate = egress_gate
        #: The runner container's own requests and limits when the agent has a container of its own
        #: (ADR 0146 §12); the agent's container takes `spec.cpu`/`spec.memory` and the limits above.
        self.runner_requests = dict(runner_requests or separate_agent.RUNNER_REQUESTS)
        self.runner_limits = dict(runner_limits or separate_agent.RUNNER_LIMITS)

    async def server_version(self) -> dict[str, Any]:
        """The API server's `/version` body, read at the first call and kept. A failed read raises
        (an `UpstreamError`, retryable) and is not kept."""
        if self._server_version is None:
            found = await self.client.request("GET", "/version")
            self._server_version = found if isinstance(found, dict) else {}
        return self._server_version

    async def _require_native_sidecars(self, what: str) -> None:
        refusal = native_sidecars_refusal(await self.server_version(), what)
        if refusal is not None:
            raise UnsupportedClusterError(refusal)

    def _name(self, run_id: str) -> str:
        return run_name(run_id, prefix="run-", limit=63)

    async def start(self, spec: StageJobSpec) -> ExecRef:
        refuse_unless_separate(str(self.kind), self.capabilities, spec)
        refuse_a_long_run_id(spec.run_id)
        if spec.agent_container is not None or spec.agent_isolation == "container" or spec.services:
            # Below 1.29 the API server drops `restartPolicy: Always` from the init container: the
            # pod would wait on the agent forever. Refused before anything is created.
            await self._require_native_sidecars(
                "a hosted agent"
                if spec.agent_container is not None
                else "the agent's own container (ADR 0146)"
                if spec.agent_isolation == "container"
                else "the services a project's steps need (ADR 0312)"
            )
        name = self._name(spec.run_id)
        existing = await self.client.request("GET", f"{BATCH_API}/namespaces/{spec.namespace}/jobs/{name}")
        if existing is not None:
            # A REPLAYED start (the activity failed after the Job was created): what failed
            # may have been handing the Secret to the Job. Seen on the dev tenant on
            # 2026-09-27 — `PATCH .../secrets/run-... -> 403`, the activity retried, found the
            # Job, returned... and the Secret stayed ownerless for good. It is handed over here.
            await self._attach_secret(spec.namespace, name, existing)
            return ExecRef(kind=self.kind, name=name, namespace=spec.namespace, run_id=spec.run_id)
        await self._ensure_secret(spec, name)
        job = self._job(spec, name, self.service_account)
        if self._bounded(spec.slot):
            active, waiting, held = await self._queue_state(spec.namespace, spec.slot)
            # The runs already waiting that rank before this one (ADR 0332) take a free place first, and a
            # project that holds its share is passed over (ADR 0333): this run as the newest of the queue.
            newest = {"metadata": {**job["metadata"], "creationTimestamp": "\uffff"}}
            if name not in self._next(spec.slot, active, [*waiting, newest], held):
                # Suspended: no pod, no image pulled, no place taken in the quota. Its turn will
                # come at a state poll, in admission order.
                job["spec"]["suspend"] = True
        try:
            created = await self.client.request(
                "POST", f"{BATCH_API}/namespaces/{spec.namespace}/jobs", json=job
            )
        except Exception:
            await self._drop_secret_without_job(spec.namespace, name)
            raise
        await self._attach_secret(spec.namespace, name, created)
        return ExecRef(kind=self.kind, name=name, namespace=spec.namespace, run_id=spec.run_id)

    async def _attach_secret(self, namespace: str, name: str, job: Any) -> None:
        """The run's secret belongs to its Job: when `ttlSecondsAfterFinished` takes the Job away,
        the garbage collector takes the token with it.

        Without this link, every run left its secret behind: sixty-four tokens of finished runs in
        the bench namespace, valid until they expire, and a list that only grows. `cancel` deletes
        explicitly; here it is the normal end that cleans up. Without a `uid` (a client that does
        not return the created object), nothing breaks: the secret stays orphaned, as before.
        """
        uid = ((job or {}).get("metadata") or {}).get("uid") if isinstance(job, dict) else None
        if not uid:
            return
        await self.client.request(
            "PATCH",
            f"{CORE_API}/namespaces/{namespace}/secrets/{name}",
            json={
                "metadata": {
                    "ownerReferences": [{"apiVersion": "batch/v1", "kind": "Job", "name": name, "uid": uid}]
                }
            },
            headers={"Content-Type": "application/merge-patch+json"},
        )

    async def _drop_secret_without_job(self, namespace: str, name: str) -> None:
        """The Job could not be created: the Secret written just before it has no owner.

        Deleted only if the Job really does not exist — a lost answer after a successful
        create would otherwise leave a pod without its token. In doubt (the API does not
        answer), it is left: the replayed start hands it to the Job or rewrites it.
        """
        with contextlib.suppress(Exception):  # the original error is the one to raise
            if await self.client.request("GET", f"{BATCH_API}/namespaces/{namespace}/jobs/{name}") is None:
                await self.client.request("DELETE", f"{CORE_API}/namespaces/{namespace}/secrets/{name}")

    async def describe_capacity(self, namespace: str) -> RunnerCapacity:
        """What this executor's runs may hold (ADR 0340): its caps, and its pod's containers as it makes them.
        The agent's container reserves what the run's budget asks for, so only its ceiling is a setting."""
        containers = [
            ContainerShape(name="agent", limits={"cpu": self.cpu_limit, "memory": self.memory_limit}),
            ContainerShape(name="runner", requests=self.runner_requests, limits=self.runner_limits),
        ]
        requests, limits = pod_totals(containers)
        # The namespace's quotas and use (ADR 0340, round 2): read only when the projects share one namespace.
        quotas, usage, gaps = await namespace_room(self.client, namespace)
        return RunnerCapacity(
            quotas=quotas,
            usage=usage,
            gaps=gaps,
            executor=str(self.kind.value),
            namespace=namespace,
            max_active=self.max_active,
            max_active_jobs=self.max_active_jobs,
            max_active_per_project=self.max_active_per_project,
            shape=PodShape(containers=containers, requests=requests, limits=limits),
        )

    def _cap(self, slot: Slot) -> int:
        """The cap of a slot (ADR 0332): the agents' `max_active`, the jobs' `max_active_jobs`."""
        return self.max_active_jobs if slot == Slot.JOB else self.max_active

    def _bounded(self, slot: Slot) -> bool:
        """Whether a run of this slot may have to wait: its slot has a cap, or it is an agent's and a
        project's share is bounded (ADR 0333)."""
        return bool(self._cap(slot) or (slot == Slot.AGENT and self.max_active_per_project))

    def _next(
        self, slot: Slot, active: int, waiting: list[dict[str, Any]], held: Mapping[str, int]
    ) -> set[str]:
        """The waiting Jobs the free places of a slot go to (ADR 0332, 0333)."""
        cap = self._cap(slot)
        free = cap - active if cap else len(waiting)
        share = self.max_active_per_project if slot == Slot.AGENT else 0
        return next_in_line(waiting, free, held=held, per_project=share)

    async def _queue_state(
        self, namespace: str, slot: Slot
    ) -> tuple[int, list[dict[str, Any]], Counter[str]]:
        """How many runs of a slot are running, which Jobs of it are waiting, in admission order, and how
        many of the running each project holds."""
        selector = RUN_ID
        payload = await self.client.request(
            "GET", f"{BATCH_API}/namespaces/{namespace}/jobs", params={"labelSelector": selector}
        )
        running: list[dict[str, Any]] = []
        suspended: list[dict[str, Any]] = []
        for item in (payload or {}).get("items", []):
            if slot_label(item) != slot:
                continue
            job_status = item.get("status", {}) or {}
            # A Job that failed without ever getting a pod has no counter: it holds no place any more (#4064).
            if job_status.get("succeeded") or job_status.get("failed") or _failure(job_status):
                continue
            if (item.get("spec", {}) or {}).get("suspend"):
                suspended.append(item)
            else:
                running.append(item)
        return len(running), admission_order(suspended), held_by_project(running)

    async def _admit(self, ref: ExecRef, job: dict[str, Any]) -> bool:
        """Wakes this Job if a place of its slot has freed up AND it is next on the list; at once when its
        slot has no ceiling (ADR 0332).

        Order matters: without it, the last ticket laid down would go ahead of the others at every poll,
        and an unlucky run would wait indefinitely. The order is the class first, then arrival.
        """
        namespace = ref.namespace or ""
        slot = slot_label(job)
        if self._bounded(slot):
            active, suspended, held = await self._queue_state(namespace, slot)
            if ref.name not in self._next(slot, active, suspended, held):
                return False
        try:
            await self.client.request(
                "PATCH",
                f"{BATCH_API}/namespaces/{namespace}/jobs/{ref.name}",
                json={"spec": {"suspend": False}},
                headers={"Content-Type": "application/merge-patch+json"},
            )
        except Exception:
            # A failed admission is NOT the end of the run: it stays queued, and the next poll
            # will try again. Without this net, a missing right (`patch` absent from the Role)
            # made the activity fail and the ticket's workflow die: three tickets lost on the
            # bench of 2026-09-24, one of which expired without having run.
            # The lack still shows: the run stays "waiting for a slot".
            return False
        return True

    async def _ensure_secret(self, spec: StageJobSpec, name: str) -> None:
        """Writes the run's token, EVEN if a secret of that name already exists.

        The name is deterministic (it is the Job's), so a replayed run lands on the earlier
        secret. Leaving it as it was made the agent run with a stale token: the API answered
        "Signature verification failed", and the message blames the signature, never the secret
        that was thought not worth rewriting.
        """
        existing = await self.client.request("GET", f"{CORE_API}/namespaces/{spec.namespace}/secrets/{name}")
        if existing is not None:
            await self.client.request(
                "PUT",
                f"{CORE_API}/namespaces/{spec.namespace}/secrets/{name}",
                json=self._secret(spec, name),
            )
            return
        await self.client.request(
            "POST",
            f"{CORE_API}/namespaces/{spec.namespace}/secrets",
            json=self._secret(spec, name),
        )

    def _secret(self, spec: StageJobSpec, name: str) -> dict[str, Any]:
        return {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": name,
                "namespace": spec.namespace,
                "labels": {RUN_ID: spec.run_id},
            },
            "type": "Opaque",
            "data": run_secret_data(spec),
        }

    def _job(
        self, spec: StageJobSpec, name: str, service_account: str = RUNNER_SERVICE_ACCOUNT
    ) -> dict[str, Any]:
        pod_spec: dict[str, Any] = {
            "restartPolicy": "Never",
            "serviceAccountName": service_account,
            "automountServiceAccountToken": False,
            # The cluster's services are not announced as `<SERVICE>_PORT` variables (finding #2057):
            # the runner finds what it calls by name, and the agent has no map of the namespace.
            "enableServiceLinks": False,
            # The POD's context, not only the container's: the strict Kyverno rule
            # (`infra/policies/pod-security.yaml`) requires the seccomp profile at this level.
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 1000,
                "fsGroup": 1000,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [
                {
                    "name": "runner",
                    "image": spec.runner_image,
                    "args": list(spec.runner_command),
                    # The run's token, gateway key (#523) and remote agent's token (ADR 0062) by reference
                    # to the run's Secret: the same entries as a Tekton step's (S87-05).
                    "env": runner_env_entries(spec, name),
                    "resources": {
                        "requests": {"cpu": spec.cpu, "memory": spec.memory},
                        "limits": {"cpu": self.cpu_limit, "memory": self.memory_limit},
                    },
                    "securityContext": {
                        "allowPrivilegeEscalation": False,
                        "capabilities": {"drop": ["ALL"]},
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    **(
                        {"envFrom": [{"secretRef": {"name": name}} for name in self.env_from_secrets]}
                        if self.env_from_secrets
                        else {}
                    ),
                    "volumeMounts": [{"name": "workspace", "mountPath": "/workspace"}],
                }
            ],
            "volumes": [{"name": "workspace", "emptyDir": {"sizeLimit": "10Gi"}}],
        }
        if spec.runtime_class:
            pod_spec["runtimeClassName"] = spec.runtime_class
        if self.image_pull_secrets:
            pod_spec["imagePullSecrets"] = [{"name": name} for name in self.image_pull_secrets]
        if spec.agent_isolation == "container":
            # ADR 0146: the agent's own container, before a hosted agent's sidecar when there is one
            # (it then runs the project's checks only, under another name).
            separate_agent.add_to_pod(
                pod_spec,
                # A code agent's image (ADR 0146 §10), the platform's otherwise.
                spec.agent_image or spec.runner_image,
                name=separate_agent.LAUNCHER_BESIDE_HOSTED
                if spec.agent_container is not None
                else separate_agent.AGENT_CONTAINER,
                agent_requests={"cpu": spec.cpu, "memory": spec.memory},
                agent_limits={"cpu": self.cpu_limit, "memory": self.memory_limit},
                runner_requests=self.runner_requests,
                runner_limits=self.runner_limits,
            )
        if spec.agent_container is not None:
            self._add_agent_container(pod_spec, spec.agent_container)
        # The services the project's steps need (ADR 0312 §2): sidecars after the agent's, ready before the
        # runner starts.
        sandbox_services.add_to_pod(pod_spec, spec.services)
        if self.egress_gate is not None:
            # Last, so that it lands FIRST: before the agent's container (ADR 0146) and the hosted
            # agent's sidecar, which start before the runner and run the agent's or the author's code
            # from their first instant (#1854).
            egress_gate.add_to_pod(pod_spec, spec.runner_image, self.egress_gate)
        return {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {
                "name": name,
                "namespace": spec.namespace,
                "labels": {
                    **label_values(spec.labels),
                    RUN_ID: spec.run_id,
                    wire.label("project", domain=False): spec.project_slug,
                    # What the queue is ordered and counted by (ADR 0332).
                    **queue_labels(spec),
                },
            },
            "spec": {
                "backoffLimit": 0,  # the retry is decided by the orchestrator, not by Kubernetes
                "ttlSecondsAfterFinished": self.ttl_seconds,
                "activeDeadlineSeconds": spec.timeout_minutes * 60,
                "template": {
                    # A STABLE label besides the run's identifier: the network policies
                    # (Cilium, NetworkPolicy) select runners by family, not one by one.
                    "metadata": {
                        "labels": {
                            RUN_ID: spec.run_id,
                            **RUNNER_POD_LABELS,
                        }
                    },
                    "spec": pod_spec,
                },
            },
        }

    @staticmethod
    def _add_agent_container(pod_spec: dict[str, Any], agent: AgentContainer) -> None:
        """A hosted agent's container (ADR 0080), as a native sidecar (Kubernetes >= 1.29): an init
        container with `restartPolicy: Always` starts before the runner, shares its loopback, and is
        stopped when the runner ends, so the Job completes on the runner's exit alone.

        It gets plain values only: no `secretKeyRef`, no `envFrom`, no volume of the runner's. The
        runner's token, gateway key and MCP credentials stay in the runner container. A version that
        asks for the workspace (S41-18) gets one more volume, which the runner fills with a copy of
        the working tree: the clone and its `.git` stay in the runner's `workspace` volume."""
        mounts: list[dict[str, Any]] = []
        if agent.workspace != "none":
            pod_spec["volumes"].append({"name": HOSTED_WORKSPACE_VOLUME, "emptyDir": {"sizeLimit": "10Gi"}})
            runner = next(c for c in pod_spec["containers"] if c["name"] == "runner")
            runner["volumeMounts"].append(
                {"name": HOSTED_WORKSPACE_VOLUME, "mountPath": SHARED_WORKSPACE_RUNNER}
            )
            mounts.append(
                {
                    "name": HOSTED_WORKSPACE_VOLUME,
                    "mountPath": SHARED_WORKSPACE_AGENT,
                    "readOnly": agent.workspace == "read",
                }
            )
        pod_spec.setdefault("initContainers", []).append(
            {
                "name": AGENT_CONTAINER,
                "image": agent.image,
                "restartPolicy": "Always",
                "env": [{"name": key, "value": value} for key, value in sorted(agent.env.items())],
                "ports": [{"name": "agent", "containerPort": agent.port}],
                **({"volumeMounts": mounts} if mounts else {}),
                "resources": {
                    "requests": {"cpu": agent.cpu, "memory": agent.memory},
                    "limits": {"cpu": agent.cpu, "memory": agent.memory},
                },
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "capabilities": {"drop": ["ALL"]},
                    "runAsNonRoot": True,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
            }
        )
        pod_spec["terminationGracePeriodSeconds"] = agent.termination_grace_s

    async def renew(self, ref: ExecRef, run_token: str, *, gateway_key: str | None = None) -> None:
        """Replaces the token of a run that has not started yet.

        A token is minted when the step is prepared, and lives `max_minutes + 15`. With a queue,
        this countdown runs DURING the wait: a run admitted later starts with a stale token and
        receives "Signature has expired" on its first call, as seen on the bench of 2026-09-24.
        The secret has the same name as the Job, so replacing it is enough: the pod will read it
        when it starts.

        A merge PATCH of the `token` key alone, never a PUT of the whole object: a PUT
        replaces the metadata, and a Secret rewritten without `ownerReferences` no longer
        belongs to its Job. That is how queued runs left their token behind (three orphan
        Secrets on the dev tenant on 2026-10-08, all from runs that waited for a slot).
        No Secret (already collected): nothing to renew.

        `gateway_key`, when given, replaces the key too: it ages in the queue like the token. Before it
        was accepted here, `routing` and `placed`, which always pass it, made every renewal of a Job behind
        them fail on the argument, and the failure is swallowed by `await_run`.
        """
        namespace = ref.namespace or ""
        # A merge patch of the token alone: the gateway key next to it stays (#523). A `PUT` of a
        # token-only Secret would have started the run without its key.
        data = {"token": base64.b64encode(run_token.encode()).decode()}
        if gateway_key:
            data[GATEWAY_KEY_FIELD] = base64.b64encode(gateway_key.encode()).decode()
        await self.client.request(
            "PATCH",
            f"{CORE_API}/namespaces/{namespace}/secrets/{ref.name}",
            json={"data": data},
            headers={"Content-Type": "application/merge-patch+json"},
        )

    async def status(self, ref: ExecRef) -> ExecStatus:
        payload = await self.client.request("GET", f"{BATCH_API}/namespaces/{ref.namespace}/jobs/{ref.name}")
        if payload is None:
            return ExecStatus(state="unknown", message="Job introuvable")
        status = payload.get("status", {}) or {}
        failure = _failure(status)
        if status.get("succeeded"):
            state = "succeeded"
        elif failure or status.get("failed"):
            state = "failed"
        elif status.get("active"):
            state = "running"
        else:
            state = "pending"
        waiting_text = ""
        if state == "pending" and (payload.get("spec", {}) or {}).get("suspend"):
            # This is where the queue advances: the orchestrator already polls every run's state,
            # so each pass of the loop is a chance to admit the next one. No extra component, no
            # timer to tune.
            slot = slot_label(payload)
            cap = self._cap(slot)
            admitted = await self._admit(ref, payload) if self._bounded(slot) else False
            kind = " of a job" if slot == Slot.JOB else ""
            limits = [f"cap {cap} per namespace"] if cap else []
            if slot == Slot.AGENT and self.max_active_per_project:
                limits.append(f"{self.max_active_per_project} per project")
            waiting_text = "" if admitted else f"waiting for a slot{kind} ({', '.join(limits)})"
        message = (
            waiting_text or "; ".join(c.get("message", "") for c in status.get("conditions", []) or [])[:500]
        )
        code = None
        reason: str | None = None
        if state == "pending" and not (payload.get("spec", {}) or {}).get("suspend"):
            why = await self._why_no_pod(ref, payload)
            if why:
                message, reason = why, WAITING_CAPACITY
        if state == "failed":
            # "Job has reached the specified backoff limit" does not say why: the pod knows, through
            # its exit code, which the runner chooses (`tranibor_core.exit_codes`), or the reason its
            # container never started (image, secret, configuration).
            code, cause = await self._diagnostic(ref)
            # The Job's own reason when no pod gives one: `DeadlineExceeded` deletes the pods, and a Job
            # the quota refused never had one.
            reason = await self._termination_reason(ref) or str((failure or {}).get("reason") or "") or None
            if cause:
                message = f"{cause} — {message}" if message else cause
        return ExecStatus(
            state=state,
            exit_code=code,
            reason=reason,
            message=message[:700],
            # Kubernetes sets `startTime` when the Job controller starts the Job, and sets it again when a
            # suspended Job is resumed: the run's admission (ADR 0326). A suspended Job has none.
            admitted_at=(
                None
                if (payload.get("spec", {}) or {}).get("suspend")
                else _parse_time(status.get("startTime"))
            ),
            started_at=_parse_time(status.get("startTime")),
            ended_at=_parse_time(status.get("completionTime")),
        )

    async def _pods(self, ref: ExecRef) -> list[dict[str, Any]]:
        """The run's pods, oldest first."""
        pods = await self.client.request(
            "GET",
            f"{CORE_API}/namespaces/{ref.namespace}/pods",
            params={"labelSelector": f"{RUN_ID}={ref.run_id}"},
        )
        return sorted(
            (pods or {}).get("items", []) or [],
            key=lambda pod: str((pod.get("metadata") or {}).get("creationTimestamp") or ""),
        )

    async def _why_no_pod(self, ref: ExecRef, job: dict[str, Any]) -> str:
        """Why a started Job still has no pod, once it has waited `CAPACITY_GRACE`: its `FailedCreate`
        event (a quota, a LimitRange, an admission policy). Empty while it is early, when a pod exists, or
        when nothing says why. Never raises: a Role without `events` says nothing."""
        started = _parse_time((job.get("status") or {}).get("startTime"))
        if started is None or utcnow() - started < CAPACITY_GRACE:
            return ""
        uid = (job.get("metadata") or {}).get("uid")
        try:
            if await self._pods(ref):
                return ""
            events = await self.client.request(
                "GET",
                f"{CORE_API}/namespaces/{ref.namespace}/events",
                params={"fieldSelector": f"involvedObject.kind=Job,involvedObject.name={ref.name}"},
            )
        except UpstreamError:
            return ""
        # Events outlive their object: those of an earlier Job of the same name say nothing of this one.
        return pod_refusal(
            [
                event
                for event in (events or {}).get("items", []) or []
                if (event.get("involvedObject") or {}).get("uid") in (None, uid)
            ]
        )

    async def image_wait(self, ref: ExecRef) -> str | None:
        """The waiting reason of the container the run's last pod is stuck on, when that is its image
        (`IMAGE_WAIT_REASONS`): nothing from it on has run yet. None for a pod on no node yet, one whose
        containers started, or one waiting for anything else (#3531)."""
        items = await self._pods(ref)
        if not items:
            return None
        spec, status = items[-1].get("spec") or {}, items[-1].get("status") or {}
        inits = spec.get("initContainers") or []
        sidecars = {c.get("name") for c in inits if c.get("restartPolicy") == "Always"}
        # In the kubelet's start order: the first that neither ended well nor stays up beside the next one.
        states = [*(status.get("initContainerStatuses") or []), *(status.get("containerStatuses") or [])]
        for container in states:
            state = container.get("state") or {}
            if (state.get("terminated") or {}).get("exitCode") == 0:
                continue
            if "running" in state and container.get("name") in sidecars and container.get("started"):
                continue
            reason = str((state.get("waiting") or {}).get("reason") or "")
            return reason if reason in IMAGE_WAIT_REASONS and not container.get("lastState") else None
        return None

    async def _diagnostic(self, ref: ExecRef) -> tuple[int | None, str]:
        """The runner container's exit code and what it says, read on the run's LAST pod; or why
        that container is still waiting. Never the logs: they can contain anything."""
        items = await self._pods(ref)
        if not items:
            return None, "no pod for the run: refused at admission, or already deleted"
        gate = egress_gate.gate_failure(items[-1])
        if gate is not None:
            return gate
        states = (items[-1].get("status") or {}).get("containerStatuses") or []
        container = next((c for c in states if c.get("name") == "runner"), states[0] if states else None)
        if container is None:
            return None, ""
        current = container.get("state") or {}
        previous = container.get("lastState") or {}
        terminated = current.get("terminated") or previous.get("terminated")
        if terminated:
            code = terminated.get("exitCode")
            reason = str(terminated.get("reason") or "terminated")
            meaning = explanation(code)
            return code, f"runner exited with {code} ({reason}{': ' + meaning if meaning else ''})"
        waiting = current.get("waiting")
        if waiting:
            detail = str(waiting.get("message") or "")[:200]
            return None, f"runner never started: {waiting.get('reason')}{' - ' + detail if detail else ''}"
        return None, ""

    async def _termination_reason(self, ref: ExecRef) -> str | None:
        """The runtime's own word for how the runner container ended, or why it never started
        (`OOMKilled`, `Error`, `ErrImagePull`, `ImagePullBackOff`…), read on the run's last pod."""
        items = await self._pods(ref)
        if not items:
            return None
        if egress_gate.gate_failure(items[-1]) is not None:
            # The runner never started (`PodInitializing`): the gate is what ended the pod.
            return egress_gate.GATE_REASON
        statuses = (items[-1].get("status") or {}).get("containerStatuses") or []
        container = next(
            (c for c in statuses if c.get("name") == "runner"), statuses[0] if statuses else None
        )
        if container is None:
            return None
        state = container.get("state") or {}
        ended = state.get("terminated") or (container.get("lastState") or {}).get("terminated")
        if ended:
            return str(ended.get("reason") or "") or None
        waiting = state.get("waiting") or {}
        return str(waiting.get("reason") or "") or None

    async def logs(self, ref: ExecRef) -> AsyncIterator[str]:
        pods = await self.client.request(
            "GET",
            f"{CORE_API}/namespaces/{ref.namespace}/pods",
            params={"labelSelector": f"{RUN_ID}={ref.run_id}"},
        )
        for pod in (pods or {}).get("items", []):
            # The `runner` container by name: under ADR 0146 the agent's is beside it, and its output
            # (the launcher's, the agent's) is never what the platform archives as the run's log.
            text = await self.client.request(
                "GET",
                f"{CORE_API}/namespaces/{ref.namespace}/pods/{pod['metadata']['name']}/log",
                params={"container": "runner"},
            )
            for line in str(text or "").splitlines():
                yield line

    async def cancel(self, ref: ExecRef) -> None:
        await self.client.request(
            "DELETE",
            f"{BATCH_API}/namespaces/{ref.namespace}/jobs/{ref.name}",
            json={"propagationPolicy": "Background"},
        )
        await self.client.request("DELETE", f"{CORE_API}/namespaces/{ref.namespace}/secrets/{ref.name}")


def _failure(job_status: dict[str, Any]) -> dict[str, Any] | None:
    """The Job's `Failed` condition once it is `True`, whatever its counters say: a Job that never got a
    pod has no `failed` count. `FailureTarget` alone is a Job still ending."""
    return next(
        (
            condition
            for condition in job_status.get("conditions") or []
            if condition.get("type") == "Failed" and condition.get("status") == "True"
        ),
        None,
    )
