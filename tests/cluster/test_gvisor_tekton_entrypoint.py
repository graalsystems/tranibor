# SPDX-License-Identifier: Apache-2.0
"""#2361 reduced to one pod: which binary a container can start under gVisor, and under runc.

Under the `gvisor` RuntimeClass every step of Tekton's agent stage ended `StartError` (exit 128), `failed to
load /tekton/bin/entrypoint: permission denied`, while `k8s_job`'s pods ran. Tekton's `prepare` init
container copies its entrypoint into an `emptyDir` with `entrypoint cp`, which writes the file with mode
0311 (write and execute for the owner, execute only for the others: no one may read it), and every step
starts through that copy. Linux executes a binary it may not read; the question is whether gVisor does.

One pod, the security context of the executor's PipelineRun (uid 1000, `fsGroup` 1000, non-root, seccomp
`RuntimeDefault`), runs once under the cluster's runtime (runc, the control) and once under `gvisor`. Its
init containers lay out:

- Tekton's own entrypoint, copied by Tekton's own `entrypoint cp` (the image the installed controller names),
  into a disk `emptyDir` and a memory one;
- `/bin/true` of the runner image, installed with mode 0311 and with mode 0755, on disk and in memory.

Each container then starts one of them: the verdict is the container's state (`StartError` or exit 128 with
the message: it could not start; any other end: it started).

What the `hosted-cluster` job showed (runsc 20261005.0, Tekton Pipelines v1.6.0, 2026-12-01): under runc every
variant starts; under gVisor no binary of mode 0311 starts, on disk or in memory, as its owner or as another
uid (`creating process: failed to load …: permission denied`), and every binary of mode 0755 starts. gVisor
starts a container's process only from a binary it may read; Tekton's entrypoint is not one.

Run where Tekton Pipelines and the `gvisor` RuntimeClass are installed (the `hosted-cluster` job), with the
runner image of the job:

    TRANIBOR_CLUSTER_CONTEXT=<a kind context> TRANIBOR_TEKTON_RUNNER_IMAGE=<the runner image> \\
        uv run pytest tests/cluster/test_gvisor_tekton_entrypoint.py -m cluster -s
"""

from __future__ import annotations

import json
import os
import secrets
import time
from typing import Any

import pytest

from .conftest import kubectl_shared
from .test_tekton_isolation import IMAGE, _place_on_runner_nodes, _tekton_installed

pytestmark = pytest.mark.cluster

GVISOR = os.environ.get("TRANIBOR_GVISOR_RUNTIME_CLASS", "gvisor")

#: What each container starts, and as which uid (the pod's 1000 unless said).
VARIANTS: dict[str, tuple[str, int]] = {
    "tekton-entrypoint-disk": ("/disk/entrypoint", 1000),
    "tekton-entrypoint-memory": ("/memory/entrypoint", 1000),
    "true-0311-disk": ("/disk/true-0311", 1000),
    "true-0311-memory": ("/memory/true-0311", 1000),
    "true-0311-disk-other-uid": ("/disk/true-0311", 1001),
    "true-0755-disk": ("/disk/true-0755", 1000),
    "true-0755-memory": ("/memory/true-0755", 1000),
}

_RESTRICTED: dict[str, Any] = {
    "allowPrivilegeEscalation": False,
    "readOnlyRootFilesystem": True,
    "capabilities": {"drop": ["ALL"]},
}


def _entrypoint_image() -> str:
    """The entrypoint image the installed Tekton controller gives its `prepare` init containers."""
    deployment = json.loads(
        kubectl_shared("-n", "tekton-pipelines", "get", "deploy", "tekton-pipelines-controller", "-o", "json")
    )
    [controller] = deployment["spec"]["template"]["spec"]["containers"]
    args: list[str] = controller.get("args", [])
    return args[args.index("-entrypoint-image") + 1]


def _gvisor_installed() -> None:
    if not kubectl_shared("get", "runtimeclass", GVISOR, "-o", "name", check=False).strip():
        pytest.skip(f"no `{GVISOR}` RuntimeClass in this cluster: `make cluster-gvisor`")


def _pod(name: str, runtime_class: str | None, entrypoint_image: str) -> dict[str, Any]:
    mounts = [{"name": "disk", "mountPath": "/disk"}, {"name": "memory", "mountPath": "/memory"}]
    tekton_cp = [
        {
            "name": f"tekton-cp-{volume}",
            "image": entrypoint_image,
            # Tekton's own copy (`cmd/entrypoint/subcommands/cp.go`, mode 0311), as `prepare` makes it.
            "command": ["/ko-app/entrypoint", "cp", "/ko-app/entrypoint", f"/{volume}/entrypoint"],
            "securityContext": _RESTRICTED,
            "volumeMounts": mounts,
        }
        for volume in ("disk", "memory")
    ]
    install = {
        "name": "install-true",
        "image": IMAGE,
        "command": [
            "sh",
            "-c",
            "for v in disk memory; do install -m 0311 /bin/true /$v/true-0311; "
            "install -m 0755 /bin/true /$v/true-0755; done; ls -ln /disk /memory",
        ],
        "securityContext": _RESTRICTED,
        "volumeMounts": mounts,
    }
    containers: list[dict[str, Any]] = [
        {
            "name": variant,
            "image": IMAGE,
            "command": [path, "--help"] if "entrypoint" in variant else [path],
            "securityContext": {**_RESTRICTED, "runAsUser": uid},
            "volumeMounts": mounts,
        }
        for variant, (path, uid) in VARIANTS.items()
    ]
    spec: dict[str, Any] = {
        # The executor's PipelineRun pod template (`TektonExecutor._pipeline_run`).
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 1000,
            "fsGroup": 1000,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "nodeSelector": {"role": "runners"},
        "tolerations": [{"key": "role", "operator": "Equal", "value": "runners", "effect": "NoSchedule"}],
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "volumes": [{"name": "disk", "emptyDir": {}}, {"name": "memory", "emptyDir": {"medium": "Memory"}}],
        "initContainers": [*tekton_cp, install],
        "containers": containers,
    }
    _place_on_runner_nodes(spec)
    if runtime_class:
        spec["runtimeClassName"] = runtime_class
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name}, "spec": spec}


def _started(state: dict[str, Any]) -> bool:
    """Whether the container's process started: a `StartError` (exit 128) is the runtime refusing it."""
    terminated = state.get("terminated") or {}
    return terminated.get("reason") != "StartError" and terminated.get("exitCode") != 128


def _run(runtime_class: str | None) -> dict[str, Any]:
    _tekton_installed()
    namespace = f"tranibor-gvisor-repro-{secrets.token_hex(3)}"
    kubectl_shared("create", "namespace", namespace)
    try:
        pod = _pod("repro", runtime_class, _entrypoint_image())
        kubectl_shared("-n", namespace, "apply", "-f", "-", input_text=json.dumps(pod))
        deadline, status = time.monotonic() + 300, dict[str, Any]()
        while time.monotonic() < deadline:
            raw = kubectl_shared("-n", namespace, "get", "pod", "repro", "-o", "json")
            status = json.loads(raw)["status"]
            if status.get("phase") in {"Succeeded", "Failed"}:
                break
            time.sleep(3)
        events = kubectl_shared("-n", namespace, "get", "events", "--sort-by=.lastTimestamp", check=False)
        ended = status.get("phase") in {"Succeeded", "Failed"}
        assert ended, f"the pod never ended: {status}\n{events[-2000:]}"
        listing = kubectl_shared("-n", namespace, "logs", "repro", "-c", "install-true", check=False)
        containers = {c["name"]: c["state"] for c in status.get("containerStatuses", [])}
        inits = {c["name"]: c["state"] for c in status.get("initContainerStatuses", [])}
        outcome = {
            "runtime_class": runtime_class or "(the cluster's)",
            "init": {name: (state.get("terminated") or {}).get("exitCode") for name, state in inits.items()},
            "listing": listing,
            "started": {name: _started(state) for name, state in containers.items()},
            "messages": {
                name: (state.get("terminated") or {}).get("message", "")[-300:]
                for name, state in containers.items()
                if not _started(state)
            },
        }
        print(json.dumps(outcome, indent=2))
        return outcome
    finally:
        kubectl_shared("delete", "namespace", namespace, "--wait=false", "--ignore-not-found", check=False)


@pytest.fixture(scope="module")
def runc() -> dict[str, Any]:
    return _run(None)


@pytest.fixture(scope="module")
def gvisor() -> dict[str, Any]:
    _gvisor_installed()
    return _run(GVISOR)


def test_every_init_container_lays_its_files_out(runc: dict[str, Any], gvisor: dict[str, Any]) -> None:
    for outcome in (runc, gvisor):
        assert set(outcome["init"].values()) == {0}, outcome


def test_runc_starts_every_variant(runc: dict[str, Any]) -> None:
    """The control: Linux executes a binary it may not read (mode 0311), from disk or memory."""
    assert set(outcome := runc["started"]) == set(VARIANTS)
    assert all(outcome.values()), runc


def test_gvisor_starts_only_a_binary_it_may_read(gvisor: dict[str, Any]) -> None:
    """The cause of #2361: the mode, and nothing else of the variants (the volume's medium, the uid, the
    binary). Every 0755 binary starts; every 0311 one fails to load."""
    assert set(gvisor["started"]) == set(VARIANTS)
    unreadable = {variant for variant, (path, _) in VARIANTS.items() if "0755" not in path}
    assert {v for v, started in gvisor["started"].items() if not started} == unreadable, gvisor
    for variant in unreadable:
        assert "failed to load" in gvisor["messages"][variant], gvisor["messages"]
        assert "permission denied" in gvisor["messages"][variant], gvisor["messages"]


def test_gvisor_cannot_start_tektons_entrypoint(gvisor: dict[str, Any]) -> None:
    """What #2361 saw in a PipelineRun, in a bare pod: while this holds, Tekton stays refused under gVisor
    (`tranibor_core.runtime_class.executor_runtime_refusal`). A release where it starts turns this red: the
    refusal can then be lifted."""
    assert not gvisor["started"]["tekton-entrypoint-disk"], gvisor
    assert not gvisor["started"]["tekton-entrypoint-memory"], gvisor
