"""An executor describes what its runs may hold (ADR 0340): its caps, its runs' pod, its warm pool.

The console's capacity card shows it to the platform's administrator; what the executor cannot read is said
in `gaps`, never guessed.
"""

from __future__ import annotations

from typing import Any

from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.fakes.agent_sandbox import FakeSandboxCluster
from tranibor_core.runner_capacity import ContainerShape, pod_totals, shape_of_pod_spec

from .test_agent_sandbox import _executor
from .test_k8s_job import _ClusterClient


def _resources(cpu: str, memory: str, cpu_limit: str, memory_limit: str) -> dict[str, Any]:
    return {"requests": {"cpu": cpu, "memory": memory}, "limits": {"cpu": cpu_limit, "memory": memory_limit}}


#: The pod a production warm pool makes (2026-12-20): a native sidecar, the agent, the runner.
POD_SPEC: dict[str, Any] = {
    "runtimeClassName": "gvisor",
    "initContainers": [
        {
            "name": "egress-gate",
            "restartPolicy": "Always",
            "resources": {
                "requests": {"cpu": "50m", "memory": "64Mi"},
                "limits": {"cpu": "500m", "memory": "256Mi"},
            },
        },
        {"name": "prepare", "resources": {"requests": {"cpu": "4", "memory": "8Gi"}}},
    ],
    "containers": [
        {
            "name": "agent",
            "resources": {"requests": {"cpu": "1", "memory": "1Gi"}, "limits": {"cpu": "2", "memory": "3Gi"}},
        },
        {
            "name": "runner",
            "resources": {
                "requests": {"cpu": "100m", "memory": "256Mi"},
                "limits": {"cpu": "1", "memory": "512Mi"},
            },
        },
    ],
    "volumes": [
        {"name": "exchange", "emptyDir": {"sizeLimit": "4Gi"}},
        {"name": "egress-token", "secret": {"secretName": "x"}},
    ],
}
CLAIMS = [
    {
        "metadata": {"name": "workspace"},
        "spec": {"resources": {"requests": {"storage": "5Gi"}}, "storageClassName": "csi-rbd-sc"},
    }
]


def test_a_pod_reserves_what_its_containers_running_together_reserve() -> None:
    """The main containers and the native sidecars run together; a plain init container runs before them."""
    shape = shape_of_pod_spec(POD_SPEC, CLAIMS)
    assert shape.runtime_class == "gvisor"
    assert [(c.name, c.role) for c in shape.containers] == [
        ("egress-gate", "sidecar"),
        ("prepare", "init"),
        ("agent", "main"),
        ("runner", "main"),
    ]
    assert shape.requests == {"cpu": "1150m", "memory": "1344Mi"}
    assert shape.limits == {"cpu": "3500m", "memory": "3840Mi"}
    assert [(v.name, v.kind, v.size, v.storage_class) for v in shape.volumes] == [
        ("workspace", "workspace", "5Gi", "csi-rbd-sc"),
        ("exchange", "scratch", "4Gi", None),
    ]


def test_whole_units_stay_whole() -> None:
    requests, limits = pod_totals(
        [
            ContainerShape(name="a", requests={"cpu": "500m", "memory": "512Mi"}, limits={"memory": "1G"}),
            ContainerShape(name="b", requests={"cpu": "500m", "memory": "512Mi"}),
        ]
    )
    assert requests == {"cpu": "1", "memory": "1Gi"}
    assert limits == {"memory": "954Mi"}


async def test_the_sandbox_executor_reads_its_pool_and_the_template_it_makes_pods_from() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm_pools["tranibor-runner"] = {
        "spec": {"replicas": 2, "sandboxTemplateRef": {"name": "runner-template"}},
        "status": {"readyReplicas": 1},
    }
    cluster.templates["runner-template"] = {
        "spec": {"podTemplate": {"spec": POD_SPEC}, "volumeClaimTemplates": CLAIMS}
    }
    executor = _executor(
        cluster, warm_pool="tranibor-runner", max_active=20, max_active_jobs=4, max_active_per_project=8
    )
    report = await executor.describe_capacity("tranibor")
    assert (report.executor, report.namespace) == ("agent_sandbox", "tranibor")
    assert (report.max_active, report.max_active_jobs, report.max_active_per_project) == (20, 4, 8)
    assert report.warm_pool is not None
    assert (report.warm_pool.desired, report.warm_pool.ready) == (2, 1)
    assert report.shape is not None and report.shape.requests == {"cpu": "1150m", "memory": "1344Mi"}
    assert report.gaps == []


async def test_what_the_sandbox_executor_cannot_read_it_says() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster, warm_pool="tranibor-runner", max_active=20)
    report = await executor.describe_capacity("tranibor")
    assert report.max_active == 20 and report.shape is None and report.warm_pool is None
    assert report.gaps == ["warm pool tranibor-runner not found in tranibor"]

    cluster.warm_pools["tranibor-runner"] = {"spec": {"replicas": 2}, "status": {}}
    report = await executor.describe_capacity("tranibor")
    assert report.warm_pool is not None and report.warm_pool.ready == 0
    assert report.gaps == ["template tranibor-runner not found in tranibor"]

    cluster.refuse[("GET", "/sandboxwarmpools/tranibor-runner")] = 403
    report = await executor.describe_capacity("tranibor")
    assert report.shape is None and len(report.gaps) == 1 and "403" in report.gaps[0]


async def test_the_job_executor_reports_its_caps_and_its_containers() -> None:
    executor = KubernetesJobExecutor(
        client=_ClusterClient(),  # type: ignore[arg-type]
        max_active=6,
        max_active_per_project=3,
        cpu_limit="2",
        memory_limit="4Gi",
    )
    report = await executor.describe_capacity("proj-{slug}-runners")
    assert (report.executor, report.namespace, report.max_active, report.max_active_per_project) == (
        "k8s_job",
        "proj-{slug}-runners",
        6,
        3,
    )
    assert report.shape is not None
    assert [c.name for c in report.shape.containers] == ["agent", "runner"]
    assert report.shape.containers[0].limits == {"cpu": "2", "memory": "4Gi"}


QUOTA = {
    "metadata": {"name": "tenant-quota"},
    "spec": {"hard": {"requests.cpu": "32"}},
    "status": {"hard": {"requests.cpu": "32", "requests.memory": "40Gi"}, "used": {"requests.cpu": "4700m"}},
}


def _pod(name: str, *containers: tuple[str, str]) -> dict[str, Any]:
    return {
        "metadata": {"name": name},
        "containers": [
            {"name": f"c{i}", "usage": {"cpu": cpu, "memory": memory}}
            for i, (cpu, memory) in enumerate(containers)
        ],
    }


async def test_the_sandbox_executor_reads_its_namespace_s_quotas_and_what_its_runs_use() -> None:
    """Round 2: the quota bounds the runs below any cap, and the metrics API says what they use now."""
    cluster = FakeSandboxCluster()
    cluster.quotas = [QUOTA]
    cluster.pod_metrics = [
        _pod("tranibor-runner-a", ("1500000000n", "1Gi"), ("250m", "512Mi")),
        _pod("tranibor-runner-b", ("250000u", "524288Ki")),
    ]
    report = await _executor(cluster, warm_pool="tranibor-runner").describe_capacity("tranibor")
    (quota,) = report.quotas
    assert quota.name == "tenant-quota"
    assert quota.hard == {"requests.cpu": "32", "requests.memory": "40Gi"}
    assert quota.used == {"requests.cpu": "4700m"}
    assert report.usage is not None
    assert (report.usage.pods, report.usage.cpu, report.usage.memory) == (2, "2", "2Gi")
    selector = [call for call in cluster.calls if "metrics.k8s.io" in call[1]]
    assert selector, "the runs' pods are measured through the metrics API"


async def test_a_cluster_without_a_metrics_api_reports_no_usage_and_says_so() -> None:
    cluster = FakeSandboxCluster()
    cluster.pod_metrics = None
    report = await _executor(cluster, warm_pool="tranibor-runner").describe_capacity("tranibor")
    assert report.usage is None
    assert "the cluster serves no metrics API (metrics.k8s.io): no usage" in report.gaps


async def test_a_refused_quota_read_is_a_gap_and_the_rest_is_still_read() -> None:
    cluster = FakeSandboxCluster()
    cluster.refuse[("GET", "/resourcequotas")] = 403
    report = await _executor(cluster, warm_pool="tranibor-runner").describe_capacity("tranibor")
    assert report.quotas == [] and report.usage is not None
    assert any(gap.startswith("quotas of tranibor:") and "403" in gap for gap in report.gaps)


async def test_one_namespace_per_project_is_not_read_as_one() -> None:
    from tranibor_adapters.executor.namespace_room import namespace_room

    quotas, usage, gaps = await namespace_room(_ClusterClient(), "proj-{slug}-runners")
    assert (quotas, usage) == ([], None)
    assert gaps == ["one namespace per project (proj-{slug}-runners): its quotas and usage are not read"]
