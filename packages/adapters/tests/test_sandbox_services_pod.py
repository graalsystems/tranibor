"""The services a project's steps need, as sidecars of the step's pod (ADR 0312 §2, issue #3246).

The pod's shape is what this file can prove: the sidecar starts after the egress gate and the agent's
container and before the runner, holds nothing of the run, listens on the loopback, runs non-root with nothing
to escalate, and pulls the deployment's image with the declared tag. That PostgreSQL starts in it on a real
cluster (gVisor included) is not proven here.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.executor.agent_sandbox import AgentSandboxExecutor
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.executor.routing import RoutingExecutor
from tranibor_adapters.fakes.executor import FakeExecutor
from tranibor_contracts import ExecutorKind, SandboxConfig
from tranibor_contracts.project import SANDBOX_SERVICE_PATTERN
from tranibor_core import sandbox_services
from tranibor_core.domain import SandboxService, StageJobSpec
from tranibor_core.egress_gate import GATE_CONTAINER, EgressGate

POOL = "harbor.example/tranibor-runner:0.32.9"
POSTGRES = SandboxService(name="postgres", image="harbor.example/dockerhub/library/postgres:16")


def _spec(**changes: Any) -> StageJobSpec:
    base: dict[str, Any] = {
        "run_id": "r-1",
        "project_slug": "demo",
        "namespace": "proj-demo-runners",
        "runner_image": POOL,
        "api_url": "http://tranibor-api:8000",
        "run_token": "token",
        "gateway_key": "gk",
        "agent_isolation": "container",
        "services": [POSTGRES],
    }
    return StageJobSpec(**{**base, **changes})


def _pod(spec: StageJobSpec) -> dict[str, Any]:
    executor = KubernetesJobExecutor(client=object(), egress_gate=EgressGate())  # type: ignore[arg-type]
    return dict(executor._job(spec, "run-r-1")["spec"]["template"]["spec"])


def test_the_service_is_a_sidecar_started_after_the_agent_and_before_the_runner() -> None:
    pod = _pod(_spec())
    assert [c["name"] for c in pod["initContainers"]] == [GATE_CONTAINER, "agent", "service-postgres"]
    service = pod["initContainers"][-1]
    assert service["restartPolicy"] == "Always", "a native sidecar: the Job ends with the runner"
    assert service["image"] == "harbor.example/dockerhub/library/postgres:16"
    assert service["startupProbe"]["exec"]["command"][0] == "pg_isready", "the runner starts once it answers"
    assert "listen_addresses=127.0.0.1" in service["args"], "the pod's loopback only"


def test_the_service_holds_nothing_of_the_run() -> None:
    pod = _pod(_spec())
    service = pod["initContainers"][-1]
    assert "envFrom" not in service
    assert all("valueFrom" not in entry for entry in service["env"]), "plain values only"
    values = {entry["value"] for entry in service["env"]}
    assert not values & {"token", "gk"}
    assert {m["name"] for m in service["volumeMounts"]} <= {
        v["name"] for v in pod["volumes"] if v["name"].startswith("service-postgres-")
    }, "no volume of the runner's, no workspace"


def test_the_service_runs_non_root_with_nothing_to_escalate() -> None:
    service = _pod(_spec())["initContainers"][-1]
    context = service["securityContext"]
    assert context["runAsNonRoot"] is True and context["runAsUser"] == 999
    assert context["allowPrivilegeEscalation"] is False and context["readOnlyRootFilesystem"] is True
    assert context["capabilities"] == {"drop": ["ALL"]}
    assert context["seccompProfile"] == {"type": "RuntimeDefault"}
    assert "privileged" not in context
    assert (
        service["resources"]["requests"]
        == service["resources"]["limits"]
        == {"cpu": "500m", "memory": "512Mi"}
    )


def test_a_pod_without_services_is_unchanged() -> None:
    pod = _pod(_spec(services=[]))
    assert [c["name"] for c in pod["initContainers"]] == [GATE_CONTAINER, "agent"]
    assert not any(v["name"].startswith("service-") for v in pod["volumes"])


async def test_a_run_with_services_leaves_the_warm_pool_for_the_jobs() -> None:
    class Sandbox(FakeExecutor):
        kind = ExecutorKind.AGENT_SANDBOX
        capabilities = frozenset({"separate_agent"})

    class Jobs(FakeExecutor):
        kind = ExecutorKind.K8S_JOB
        capabilities = frozenset({"separate_agent"})

    sandbox, jobs = Sandbox(), Jobs()
    routing = RoutingExecutor(sandbox, jobs, POOL)
    ref = await routing.start(_spec())
    plain = await routing.start(_spec(run_id="r-2", services=[]))
    assert [s.run_id for s in jobs.started] == ["r-1"] and str(ref.kind) == "k8s_job"
    assert [s.run_id for s in sandbox.started] == ["r-2"] and str(plain.kind) == "agent_sandbox"


async def test_the_warm_pool_alone_refuses_a_run_with_services_saying_why() -> None:
    executor = AgentSandboxExecutor(client=object(), pool_image=POOL)  # type: ignore[arg-type]
    with pytest.raises(ConfigurationError, match="customImageExecutor"):
        await executor.start(_spec(agent_isolation="process"))


def test_offered_takes_the_deployments_repository_and_the_declared_version() -> None:
    services, missing = sandbox_services.offered(
        ["postgres:16"], {"postgres": "harbor.example/dockerhub/library/postgres/"}, cpu="1", memory="1Gi"
    )
    assert services == [
        SandboxService(
            name="postgres", image="harbor.example/dockerhub/library/postgres:16", cpu="1", memory="1Gi"
        )
    ]
    assert missing == []
    assert sandbox_services.offered(["postgres:16"], {}) == ([], ["postgres:16"])


def test_the_catalogue_and_the_contract_name_the_same_versions() -> None:
    pattern = re.compile(SANDBOX_SERVICE_PATTERN)
    for name, known in sandbox_services.CATALOGUE.items():
        candidates = (
            [str(n) for n in range(0, 40)]
            if name == "postgres"
            else [
                f"{major}.{minor}.{patch}"
                for major in (0, 1, 2)
                for minor in range(40, 110, 3)
                for patch in (0, 1, 12)
            ]
        )
        for version in [*candidates, "latest", "16.1", "1.66"]:
            assert known.accepts(version) == bool(pattern.fullmatch(f"{name}:{version}")), (name, version)
    assert [str(n) for n in range(0, 40) if sandbox_services.CATALOGUE["postgres"].accepts(str(n))] == [
        str(n) for n in range(13, 19)
    ]
    assert SandboxConfig(services=["postgres:16"]).services == ["postgres:16"]
    for bad in (["mysql:8"], ["postgres:latest"], ["postgres:16", "postgres:17"]):
        with pytest.raises(ValueError):
            SandboxConfig(services=bad)


# --- The browser (amendment of 2026-12-22) -----------------------------------------------------------------

MCR = "harbor.example/mcr/playwright"


def _browser() -> SandboxService:
    (service,), missing = sandbox_services.offered(["playwright:1.66.1"], {"playwright": MCR})
    assert missing == []
    return service


def test_the_browser_is_playwright_s_image_at_its_release_with_resources_of_its_own() -> None:
    service = _browser()
    assert service.image == f"{MCR}:v1.66.1-noble", "Playwright's tags are `v<release>-noble`"
    assert (service.cpu, service.memory) == ("1", "1536Mi"), "a database's 512 MiB does not hold a browser"
    (postgres,), _ = sandbox_services.offered(
        ["postgres:16"], {"postgres": "h/pg"}, cpu="250m", memory="256Mi"
    )
    assert (postgres.cpu, postgres.memory) == ("250m", "256Mi"), "the deployment still sizes the others"


@pytest.mark.parametrize("version", ["1.49.0", "1.66", "latest", "2.0.0", "1.66.1-noble"])
def test_a_browser_version_outside_the_catalogue_is_not_started(version: str) -> None:
    assert sandbox_services.offered([f"playwright:{version}"], {"playwright": MCR}) == (
        [],
        [f"playwright:{version}"],
    )
    with pytest.raises(ValueError):
        SandboxConfig(services=[f"playwright:{version}"])


def test_the_browser_answers_on_the_loopback_only_and_writes_only_its_own_tmp() -> None:
    pod = _pod(_spec(services=[_browser()]))
    service = pod["initContainers"][-1]
    assert service["name"] == "service-playwright" and service["restartPolicy"] == "Always"
    args = service["args"]
    assert "--remote-debugging-address=127.0.0.1" in args and "--remote-debugging-port=9222" in args
    assert not any(a.startswith("--remote-debugging-address=") and "127.0.0.1" not in a for a in args)
    assert "--disable-dev-shm-usage" in args, "a pod's /dev/shm is 64 MiB"
    assert service["startupProbe"]["exec"]["command"] == ["bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/9222"]
    assert [m["mountPath"] for m in service["volumeMounts"]] == ["/tmp"]
    context = service["securityContext"]
    assert context["runAsUser"] == 1001 and context["readOnlyRootFilesystem"] is True
    assert context["capabilities"] == {"drop": ["ALL"]} and context["allowPrivilegeEscalation"] is False
    assert all("valueFrom" not in e for e in service["env"]) and "envFrom" not in service
    assert sandbox_services.step_environment([_browser()]) == {"BROWSER_CDP_URL": "http://127.0.0.1:9222"}


def test_the_browser_starts_after_the_gate_like_any_service() -> None:
    names = [c["name"] for c in _pod(_spec(services=[POSTGRES, _browser()]))["initContainers"]]
    assert names == [GATE_CONTAINER, "agent", "service-postgres", "service-playwright"]


def test_a_step_s_services_join_its_project_s_and_its_version_wins() -> None:
    assert sandbox_services.declared(["postgres:16"], []) == ["postgres:16"]
    assert sandbox_services.declared([], ["playwright:1.66.1"]) == ["playwright:1.66.1"]
    assert sandbox_services.declared(["postgres:16", "playwright:1.60.0"], ["playwright:1.66.1"]) == [
        "postgres:16",
        "playwright:1.66.1",
    ]
    assert sandbox_services.declared(["postgres:16"], ["postgres:17"]) == ["postgres:17"]
