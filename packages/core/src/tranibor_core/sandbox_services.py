# SPDX-License-Identifier: Apache-2.0
"""The services a step's pod may start beside it (ADR 0312 §2).

A repository's integration tests need a database its CI starts as a sidecar; a step's sandbox had none, so
those tests skipped and the step's evidence read as the whole suite (#3246). A project declares the services
its steps need (`sandbox.services: ["postgres:16"]`, `tranibor_contracts.SandboxConfig`), and the deployment
says which ones it offers and from which repository (`TRANIBOR_SANDBOX_SERVICE_IMAGES`, its registry proxy).

Only what this catalogue names can be started: for each, the platform knows the user it runs as, the
directories it writes, how it is told to listen on the loopback only, how its readiness is read and the
variables that tell the step where it is. A service holds nothing of the run (no token, no secret, no
workspace) and is reachable from the pod alone.

`offered` turns a declaration into the services a run starts; `step_environment` is what the step reads;
`sidecar` is the container and volumes the executor adds to the pod (`k8s_job`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .domain import SandboxService

#: Where a service listens: the pod's loopback, never its address.
LOOPBACK = "127.0.0.1"


@dataclass(frozen=True, slots=True)
class CatalogueService:
    """What the platform knows of a service: how it runs, and what the step is told."""

    #: The upstream repository, the deployment's mirror of which `TRANIBOR_SANDBOX_SERVICE_IMAGES` names.
    upstream: str
    #: The major versions a project may declare (`tranibor_contracts.project.SANDBOX_SERVICE_PATTERN`).
    versions: tuple[str, ...]
    #: The image's own non-root user and group.
    uid: int
    port: int
    args: tuple[str, ...]
    env: tuple[tuple[str, str], ...]
    #: The directories it writes, each an `emptyDir` (its root filesystem is read-only).
    writes: tuple[str, ...]
    #: The startup probe's command: the step starts once it succeeds.
    ready: tuple[str, ...]
    #: The variables that tell the step where it is.
    step_env: tuple[tuple[str, str], ...]


CATALOGUE: dict[str, CatalogueService] = {
    "postgres": CatalogueService(
        upstream="docker.io/library/postgres",
        versions=tuple(str(major) for major in range(13, 19)),
        uid=999,
        port=5432,
        # The loopback only: nothing outside the pod reaches it, so it trusts without a password. A throwaway
        # database: durability is not wanted, speed is.
        args=(
            "postgres",
            "-c",
            f"listen_addresses={LOOPBACK}",
            "-c",
            "fsync=off",
            "-c",
            "full_page_writes=off",
        ),
        env=(
            ("POSTGRES_HOST_AUTH_METHOD", "trust"),
            # Under the `emptyDir`, whatever the version's default (18 moved it).
            ("PGDATA", "/var/lib/postgresql/data/pgdata"),
        ),
        writes=("/var/lib/postgresql", "/var/run/postgresql", "/tmp"),  # noqa: S108 - an emptyDir of its own
        ready=("pg_isready", "-h", LOOPBACK, "-p", "5432", "-U", "postgres"),
        step_env=(
            ("TEST_DATABASE_URL", f"postgresql://postgres@{LOOPBACK}:5432/postgres"),
            ("PGHOST", LOOPBACK),
            ("PGPORT", "5432"),
            ("PGUSER", "postgres"),
            ("PGDATABASE", "postgres"),
        ),
    ),
}

#: A service's container name: `service-<name>`.
CONTAINER_PREFIX = "service-"


def check_images(images: Mapping[str, str]) -> None:
    """`ValueError` for a deployment's offer the catalogue cannot honour: a name it does not hold, or an image
    that already says its tag or digest (the tag is the declared version)."""
    for name, repository in images.items():
        if name not in CATALOGUE:
            raise ValueError(f"`{name}` is not a service of the catalogue ({', '.join(sorted(CATALOGUE))})")
        last = repository.rstrip("/").rsplit("/", 1)[-1]
        if not repository.strip() or "@" in repository or ":" in last:
            raise ValueError(
                f"`{name}`: `{repository}` must be a repository without tag or digest: "
                "the tag is the version the project declares"
            )


def offered(
    declared: Sequence[str],
    images: Mapping[str, str],
    *,
    cpu: str = "500m",
    memory: str = "512Mi",
) -> tuple[list[SandboxService], list[str]]:
    """The services a run starts for what its project declares, and the declared ones the deployment does not
    offer (not started: the step runs without them, and its evidence says which tests it could not run)."""
    services: list[SandboxService] = []
    missing: list[str] = []
    for entry in declared:
        name, _, version = entry.partition(":")
        known = CATALOGUE.get(name)
        repository = images.get(name, "").strip().rstrip("/")
        if known is None or version not in known.versions or not repository:
            missing.append(entry)
            continue
        services.append(SandboxService(name=name, image=f"{repository}:{version}", cpu=cpu, memory=memory))
    return services, missing


def step_environment(services: Sequence[SandboxService]) -> dict[str, str]:
    """What the step reads to reach its services: plain values, no secret."""
    env: dict[str, str] = {}
    for service in services:
        env.update(CATALOGUE[service.name].step_env)
    return env


def sidecar(service: SandboxService) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The service's container, a native sidecar (an init container with `restartPolicy: Always`, Kubernetes
    >= 1.29) started before the runner and ready once its probe succeeds, and the volumes it writes.

    It passes the platform's admission rules by construction (`tranibor-pod-security`, `forbid-latest-tag`):
    its image's non-root user, no privilege escalation, every capability dropped, the default seccomp
    profile, a read-only root filesystem, requests equal to limits, a tagged image. It gets plain values only
    and no volume of the runner's."""
    known = CATALOGUE[service.name]
    name = f"{CONTAINER_PREFIX}{service.name}"
    volumes = [
        {"name": f"{name}-{index}", "emptyDir": {"sizeLimit": "2Gi"}} for index, _ in enumerate(known.writes)
    ]
    container: dict[str, Any] = {
        "name": name,
        "image": service.image,
        "restartPolicy": "Always",
        "args": list(known.args),
        "env": [{"name": key, "value": value} for key, value in known.env],
        "volumeMounts": [
            {"name": volume["name"], "mountPath": path}
            for volume, path in zip(volumes, known.writes, strict=True)
        ],
        "startupProbe": {
            "exec": {"command": list(known.ready)},
            "periodSeconds": 2,
            "failureThreshold": 90,
        },
        "resources": {
            "requests": {"cpu": service.cpu, "memory": service.memory},
            "limits": {"cpu": service.cpu, "memory": service.memory},
        },
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": known.uid,
            "runAsGroup": known.uid,
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
            "seccompProfile": {"type": "RuntimeDefault"},
        },
    }
    return container, volumes


def add_to_pod(pod_spec: dict[str, Any], services: Sequence[SandboxService]) -> None:
    """Each service as a sidecar of the pod, after the containers already there (the agent's)."""
    for service in services:
        container, volumes = sidecar(service)
        pod_spec.setdefault("initContainers", []).append(container)
        pod_spec.setdefault("volumes", []).extend(volumes)
