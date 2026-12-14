"""S89-92 (ADR 0297 §5): what each of the platform's executors does with a subscription the run's work owner
lent: the token goes in the run's own Secret (its job secret, docker's own environment), the runner's
container reads it there under the name its vendor's CLI reads, and it is nowhere else: not in the pod's
specification, not on a command line, not in the assignment's clear part. A run without one names no such
variable.

Not proved here: that a cluster's controller hands the Secret's key to the container (the same mechanism as
the run's token and gateway key, which a cluster proves), nor that the vendor's CLI accepts the token."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
from tranibor_adapters.executor.aca import AcaExecutor, AzureArmClient
from tranibor_adapters.executor.agent_sandbox import AgentSandboxExecutor
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.executor.local_docker import LocalDockerExecutor
from tranibor_adapters.executor.tekton import LENT_SUBSCRIPTION_FIELD, TektonExecutor
from tranibor_adapters.fakes.agent_sandbox import FakeSandboxCluster
from tranibor_core.domain import StageJobSpec

# gitleaks:allow
TOKEN = "sk-ant-oat01-" + "K" * 48
VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
#: What `start_run` adds to the run's variables for a lent run: no secret among them.
PLACED = {
    "TRANIBOR_RUN_PLACE": "platform",
    "TRANIBOR_RUN_CREDENTIAL": "subscription",
    "TRANIBOR_RUN_PROVIDER": "anthropic",
}


def _spec(lent: bool = True, **more: Any) -> StageJobSpec:
    base: dict[str, Any] = {
        "run_id": "r-1",
        "project_slug": "demo",
        "namespace": "tranibor",
        "runner_image": "registry.example/tranibor-runner:1.0",
        "api_url": "http://tranibor-api:8000/api/v1/internal",
        "run_token": "run-token",
        "env": {"HTTP_PROXY": "http://proxy:3128", **(PLACED if lent else {})},
        "runtime_class": "kata-vm-isolation",
    }
    if lent:
        base |= {"subscription_token": TOKEN, "subscription_provider": "anthropic"}
    return StageJobSpec(**{**base, **more})


class _RecordingClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        self.calls.append((method, path, kwargs.get("json")))
        return None


def _without_the_secret(calls: list[tuple[str, str, Any]]) -> str:
    return json.dumps([body for _, path, body in calls if not path.endswith("/secrets")])


def _encoded() -> str:
    return base64.b64encode(TOKEN.encode()).decode()


# ───────────────────────── k8s_job ─────────────────────────


async def test_a_job_s_runner_reads_the_lent_token_from_the_run_s_secret_only() -> None:
    client = _RecordingClient()
    await KubernetesJobExecutor(client=client).start(_spec())  # type: ignore[arg-type]

    secret = next(body for method, path, body in client.calls if path.endswith("/secrets"))
    assert secret["data"][LENT_SUBSCRIPTION_FIELD] == _encoded()
    job = next(body for method, path, body in client.calls if path.endswith("/jobs"))
    [runner] = job["spec"]["template"]["spec"]["containers"]
    [entry] = [e for e in runner["env"] if e["name"] == VARIABLE]
    assert entry == {
        "name": VARIABLE,
        "valueFrom": {"secretKeyRef": {"name": secret["metadata"]["name"], "key": LENT_SUBSCRIPTION_FIELD}},
    }
    assert {e["name"]: e.get("value") for e in runner["env"]}["TRANIBOR_RUN_PLACE"] == "platform"
    everything_else = _without_the_secret(client.calls)
    assert TOKEN not in everything_else and _encoded() not in everything_else


async def test_a_job_without_a_lent_subscription_names_no_such_variable() -> None:
    client = _RecordingClient()
    await KubernetesJobExecutor(client=client).start(_spec(lent=False))  # type: ignore[arg-type]
    assert VARIABLE not in json.dumps([body for _, _, body in client.calls])
    secret = next(body for _, path, body in client.calls if path.endswith("/secrets"))
    assert LENT_SUBSCRIPTION_FIELD not in secret["data"]


# ───────────────────────── tekton ─────────────────────────


def test_a_tekton_step_reads_the_lent_token_from_the_run_s_secret_only() -> None:
    executor = TektonExecutor(client=object())  # type: ignore[arg-type]
    run = executor._pipeline_run(_spec(), "run-r-1")
    [stage] = [t for t in run["spec"]["pipelineSpec"]["tasks"] if t["name"] == "agent-stage"]
    [step] = stage["taskSpec"]["steps"]
    [entry] = [e for e in step["env"] if e["name"] == VARIABLE]
    assert entry["valueFrom"]["secretKeyRef"]["key"] == LENT_SUBSCRIPTION_FIELD
    assert TOKEN not in json.dumps(run) and _encoded() not in json.dumps(run)
    plain = executor._pipeline_run(_spec(lent=False), "run-r-1")
    assert VARIABLE not in json.dumps(plain)


# ───────────────────────── agent_sandbox ─────────────────────────


async def test_a_sandbox_pod_is_sealed_the_lent_token_and_nothing_else_reads_it() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(2)
    executor = AgentSandboxExecutor(
        client=cluster,  # type: ignore[arg-type]
        http=httpx.AsyncClient(transport=cluster.transport),
    )

    ref = await executor.start(_spec(runtime_class=None))
    # Until a claim binds a pod, the token is in the run's Secret and nowhere else.
    secret = cluster.secrets["run-r-1"]
    assert secret["data"][LENT_SUBSCRIPTION_FIELD] == _encoded()
    assignment = json.loads(base64.b64decode(secret["data"]["assignment"]))
    assert TOKEN not in json.dumps(assignment) and VARIABLE not in assignment["env"]
    assert TOKEN not in json.dumps(cluster.claims) and _encoded() not in json.dumps(cluster.claims)

    cluster.reconcile()
    assert (await executor.status(ref)).state == "running"
    pod = cluster.pod_of("r-1")
    assert pod is not None
    [pushed] = pod.assignments
    assert pushed["env"][VARIABLE] == TOKEN and pushed["env"]["TRANIBOR_RUN_PLACE"] == "platform"
    for body in pod.wire:
        assert TOKEN.encode() not in body and _encoded().encode() not in body, "sealed to the pod's key"
    others = [p for p in cluster.all_pods() if p is not pod]
    assert others and all(not p.assignments for p in others), "the other warm pod was told nothing"


async def test_a_sandbox_run_without_a_lent_subscription_is_pushed_no_such_variable() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = AgentSandboxExecutor(
        client=cluster,  # type: ignore[arg-type]
        http=httpx.AsyncClient(transport=cluster.transport),
    )
    ref = await executor.start(_spec(lent=False, runtime_class=None))
    cluster.reconcile()
    await executor.status(ref)
    pod = cluster.pod_of("r-1")
    assert pod is not None and VARIABLE not in pod.assignments[0]["env"]
    assert LENT_SUBSCRIPTION_FIELD not in cluster.secrets["run-r-1"]["data"]


# ───────────────────────── local_docker ─────────────────────────


class _Docker:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.envs: list[dict[str, str] | None] = []

    async def __call__(
        self, *args: str, timeout: float = 120.0, env: dict[str, str] | None = None
    ) -> tuple[int, str, str]:
        self.calls.append(list(args))
        self.envs.append(env)
        return (1, "", "no such container") if args[0] == "inspect" else (0, "", "")


async def test_docker_is_named_the_variable_and_given_its_value_in_its_own_environment() -> None:
    """#439: `ps` on the host shows argv; the token travels in docker's own environment."""
    docker = _Docker()
    executor = LocalDockerExecutor(network="tranibor_net")
    executor._run = docker  # type: ignore[method-assign]

    await executor.start(_spec(runtime_class=None))

    index = next(i for i, call in enumerate(docker.calls) if call[0] == "run")
    argv = docker.calls[index]
    assert TOKEN not in " ".join(argv)
    assert VARIABLE in [argv[i + 1] for i, a in enumerate(argv) if a == "--env"], "named, never valued"
    assert (docker.envs[index] or {})[VARIABLE] == TOKEN
    assert "TRANIBOR_RUN_PLACE=platform" in argv


async def test_docker_is_named_no_such_variable_for_any_other_run() -> None:
    docker = _Docker()
    executor = LocalDockerExecutor(network="tranibor_net")
    executor._run = docker  # type: ignore[method-assign]
    await executor.start(_spec(lent=False, runtime_class=None))
    index = next(i for i, call in enumerate(docker.calls) if call[0] == "run")
    assert VARIABLE not in docker.calls[index] and VARIABLE not in (docker.envs[index] or {})


# ───────────────────────── aca ─────────────────────────

SUB = "00000000-0000-0000-0000-000000000000"
RG = "rg-tranibor"
ENV = f"/subscriptions/{SUB}/resourceGroups/{RG}/providers/Microsoft.App/managedEnvironments/env"


async def _aca_definition(spec: StageJobSpec) -> dict[str, Any]:
    definition: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/executions"):
            return httpx.Response(200, json={"value": []})
        if request.method == "GET":
            return httpx.Response(404, json={})
        if request.method == "PUT":
            definition.update(json.loads(request.content))
        return httpx.Response(200, json={})

    client = AzureArmClient(
        subscription_id=SUB,
        resource_group=RG,
        token="arm-token",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    await AcaExecutor(client, environment_id=ENV).start(spec)
    return definition


async def test_a_container_apps_job_takes_the_lent_token_as_a_job_secret() -> None:
    definition = await _aca_definition(_spec(namespace=RG, runtime_class=None))
    [container] = definition["properties"]["template"]["containers"]
    [entry] = [e for e in container["env"] if e["name"] == VARIABLE]
    assert entry == {"name": VARIABLE, "secretRef": "run-lent-subscription"}
    assert TOKEN not in json.dumps(definition["properties"]["template"])
    secrets = {s["name"]: s["value"] for s in definition["properties"]["configuration"]["secrets"]}
    assert secrets["run-lent-subscription"] == TOKEN


async def test_a_container_apps_job_without_one_names_no_such_secret() -> None:
    definition = await _aca_definition(_spec(lent=False, namespace=RG, runtime_class=None))
    assert VARIABLE not in json.dumps(definition) and "run-lent-subscription" not in json.dumps(definition)
