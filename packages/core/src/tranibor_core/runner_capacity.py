# SPDX-License-Identifier: Apache-2.0
"""What a deployment's runs may hold, as the executor that runs them says it (ADR 0340).

The caps that bound the runs (`max_active`, `max_active_jobs`, `max_active_per_project`, ADR 0013, 0332,
0333) and the shape of a run's pod (what each container reserves and may burst to, its RuntimeClass, its
workspace volume and its scratch space) were written in a values file and read nowhere a person looks: a
platform administrator asked on 2026-12-20 "can we go past 20 runs?" and the answer took `kubectl`, the
chart and the metrics database.

The executor knows them: the caps are its own settings, the shape is the template it starts its pods from.
The process that runs it reports them (`RunnerCapacity`), and the API serves them beside the occupation it
reads in its own `runs` table. A report says what the executor runs WITH, read at the moment it was made: a
value file the workers do not run yet is not in it.

Nothing here is Kubernetes-specific in its form: an executor with no pod template reports its caps alone
(`shape` absent), one with no warm pool reports none (`warm_pool` absent).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

#: How often a worker that runs the executor's activities reports it again: the warm pool's readiness moves.
REPORT_EVERY_SECONDS = 300


class ContainerShape(BaseModel):
    """One container of a run's pod: what it reserves and the most it may use (`cpu`, `memory`)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    requests: dict[str, str] = Field(default_factory=dict)
    limits: dict[str, str] = Field(default_factory=dict)
    #: `sidecar` for a native sidecar (it runs beside the others for the whole pod), `init` for a container
    #: that runs before them and ends, `main` otherwise. What a pod reserves counts the first and the last.
    role: str = "main"


class VolumeShape(BaseModel):
    """A run's workspace volume (`storage_class` empty: the cluster's default) or a scratch space."""

    model_config = ConfigDict(extra="ignore")

    name: str
    size: str | None = None
    storage_class: str | None = None
    #: `workspace` for the volume claimed per run, `scratch` for a bounded space that dies with the pod.
    kind: str = "workspace"


class PodShape(BaseModel):
    """A run's pod as the executor makes it."""

    model_config = ConfigDict(extra="ignore")

    containers: list[ContainerShape] = Field(default_factory=list)
    volumes: list[VolumeShape] = Field(default_factory=list)
    runtime_class: str | None = None
    #: What one run's pod reserves and may burst to, summed over the containers that run together.
    requests: dict[str, str] = Field(default_factory=dict)
    limits: dict[str, str] = Field(default_factory=dict)


class WarmPool(BaseModel):
    """The pods kept ready so that a run starts at once (`agent_sandbox`)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    desired: int = 0
    ready: int = 0


class NamespaceQuota(BaseModel):
    """A ResourceQuota of the runs' namespace: what it allows (`hard`) and what is taken now (`used`)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    hard: dict[str, str] = Field(default_factory=dict)
    used: dict[str, str] = Field(default_factory=dict)


class RunnerUsage(BaseModel):
    """What the runs' pods use now, as the cluster's metrics API measured them: the pods measured, their CPU
    and memory summed."""

    model_config = ConfigDict(extra="ignore")

    pods: int = 0
    cpu: str | None = None
    memory: str | None = None


class RunnerCapacity(BaseModel):
    """What the deployment's runs may hold, as its executor reported it (ADR 0340)."""

    model_config = ConfigDict(extra="ignore")

    executor: str
    #: Where the runs go: a namespace, or a pattern with `{slug}` when each project has its own.
    namespace: str | None = None
    #: The agents' slots per namespace (0: no ceiling).
    max_active: int = 0
    #: The `job` steps' own slots per namespace (0: no ceiling).
    max_active_jobs: int = 0
    #: The agent slots one project holds at most (0: no share).
    max_active_per_project: int = 0
    agent_isolation: str | None = None
    shape: PodShape | None = None
    warm_pool: WarmPool | None = None
    #: The ResourceQuotas of the runs' namespace (absent when each project has its own namespace).
    quotas: list[NamespaceQuota] = Field(default_factory=list)
    #: What the runs' pods use now (absent without the cluster's metrics API).
    usage: RunnerUsage | None = None
    #: When and by which process the report was made.
    reported_at: datetime | None = None
    reported_by: str | None = None
    #: What the executor could not read, in its own words (a missing right, a template not found): the
    #: report keeps what it has and says what it lacks.
    gaps: list[str] = Field(default_factory=list)


_UNITS = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "k": 10**3, "M": 10**6, "G": 10**9}


#: The CPU suffixes Kubernetes writes: a quota in millicores, the metrics API in nano- or microcores.
_CPU_UNITS = {"n": 1e-9, "u": 1e-6, "m": 1e-3}


def _cpu(value: str) -> float:
    factor = _CPU_UNITS.get(value[-1:]) if value else None
    return float(value[:-1]) * factor if factor is not None else float(value)


def cpu_cores(value: str) -> float:
    """A Kubernetes CPU quantity (`250m`, `2`, `1234567n`) in cores."""
    return _cpu(str(value))


def memory_bytes(value: str) -> float:
    """A Kubernetes memory quantity (`512Mi`, `1G`, `1048576`) in bytes."""
    return _memory(str(value))


def _memory(value: str) -> float:
    for unit, factor in _UNITS.items():
        if value.endswith(unit):
            return float(value[: -len(unit)]) * factor
    return float(value)


def format_cpu(cores: float) -> str:
    """Cores as Kubernetes writes them: whole cores, else millicores."""
    return _format_cpu(cores)


def format_memory(size: float) -> str:
    """Bytes as Kubernetes writes them: the largest binary unit that divides them, else rounded mebibytes."""
    return _format_memory(size)


def _format_cpu(cores: float) -> str:
    milli = round(cores * 1000)
    return str(milli // 1000) if milli % 1000 == 0 else f"{milli}m"


def _format_memory(size: float) -> str:
    for unit in ("Gi", "Mi", "Ki"):
        factor = _UNITS[unit]
        if size >= factor and size % factor == 0:
            return f"{int(size // factor)}{unit}"
    mebi = size / _UNITS["Mi"]
    return f"{round(mebi)}Mi" if mebi >= 1 else str(int(size))


def pod_totals(containers: list[ContainerShape]) -> tuple[dict[str, str], dict[str, str]]:
    """What one pod reserves and may burst to: the containers that run together (the main ones and the native
    sidecars), as a quota counts them. A plain init container runs before them and is not added: it never
    runs at the same time, and it is far smaller than the rest in every pod this platform makes."""
    together = [c for c in containers if c.role != "init"]
    totals: list[dict[str, str]] = []
    for field in ("requests", "limits"):
        sums: dict[str, float] = {}
        for container in together:
            values: dict[str, str] = getattr(container, field)
            for resource, parse in (("cpu", _cpu), ("memory", _memory)):
                raw = values.get(resource)
                if raw:
                    sums[resource] = sums.get(resource, 0.0) + parse(str(raw))
        out: dict[str, str] = {}
        if "cpu" in sums:
            out["cpu"] = _format_cpu(sums["cpu"])
        if "memory" in sums:
            out["memory"] = _format_memory(sums["memory"])
        totals.append(out)
    return totals[0], totals[1]


def shape_of_pod_spec(pod_spec: dict[str, Any], claims: list[dict[str, Any]] | None = None) -> PodShape:
    """A run's pod shape from a Kubernetes pod spec (a template's `podTemplate.spec`, a Job's), and the
    volumes it claims per run (`volumeClaimTemplates`)."""
    containers: list[ContainerShape] = []
    for container in pod_spec.get("initContainers") or []:
        resources = container.get("resources") or {}
        containers.append(
            ContainerShape(
                name=str(container.get("name", "")),
                requests=_strings(resources.get("requests")),
                limits=_strings(resources.get("limits")),
                role="sidecar" if container.get("restartPolicy") == "Always" else "init",
            )
        )
    for container in pod_spec.get("containers") or []:
        resources = container.get("resources") or {}
        containers.append(
            ContainerShape(
                name=str(container.get("name", "")),
                requests=_strings(resources.get("requests")),
                limits=_strings(resources.get("limits")),
            )
        )
    volumes = [
        VolumeShape(
            name=str((claim.get("metadata") or {}).get("name", "")),
            size=(((claim.get("spec") or {}).get("resources") or {}).get("requests") or {}).get("storage"),
            storage_class=(claim.get("spec") or {}).get("storageClassName"),
        )
        for claim in claims or []
    ]
    volumes += [
        VolumeShape(
            name=str(volume.get("name", "")),
            size=(volume.get("emptyDir") or {}).get("sizeLimit"),
            kind="scratch",
        )
        for volume in pod_spec.get("volumes") or []
        if "emptyDir" in volume
    ]
    requests, limits = pod_totals(containers)
    return PodShape(
        containers=containers,
        volumes=volumes,
        runtime_class=pod_spec.get("runtimeClassName"),
        requests=requests,
        limits=limits,
    )


def _strings(values: Any) -> dict[str, str]:
    return {str(k): str(v) for k, v in (values or {}).items()}


__all__ = [
    "REPORT_EVERY_SECONDS",
    "ContainerShape",
    "NamespaceQuota",
    "PodShape",
    "RunnerCapacity",
    "RunnerUsage",
    "VolumeShape",
    "WarmPool",
    "cpu_cores",
    "format_cpu",
    "format_memory",
    "memory_bytes",
    "pod_totals",
    "shape_of_pod_spec",
]
