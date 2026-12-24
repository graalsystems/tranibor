"""The pre-puller of the job images (#3531, `tranibor-orchestrator.jobImages.prepull`): one DaemonSet whose
init containers are the images of `global.images.jobs`, so that a node holds them before a check or a step
needs them; off by default."""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
from typing import Any

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHART = ROOT / "charts" / "tranibor"
NAME = "tranibor-job-prepull"
CHECK = "harbor.example/render-check@sha256:" + "b" * 64
MAKE = "harbor.example/make@sha256:" + "a" * 64
ON = "tranibor-orchestrator.jobImages.prepull=true"
IMAGES = (f"global.images.jobs.render-check={CHECK}", f"global.images.jobs.make={MAKE}")

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _docs(*overrides: str) -> list[dict[str, Any]]:
    command = ["helm", "template", "platform", str(CHART), "-n", "platform"]
    for override in overrides:
        command += ["--set", override]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False, timeout=180)
    assert rendered.returncode == 0, rendered.stderr
    return [d for d in yaml.safe_load_all(rendered.stdout) if d]


def _daemonsets(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [d for d in docs if d["kind"] == "DaemonSet" and d["metadata"]["name"] == NAME]


def _excluded_from_the_platform_egress(docs: list[dict[str, Any]]) -> bool:
    (policy,) = [
        d for d in docs if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "tranibor-allow-platform"
    ]
    return any(
        e["operator"] == "NotIn" and NAME in e["values"]
        for e in policy["spec"]["podSelector"]["matchExpressions"]
    )


@pytest.mark.parametrize("overrides", [IMAGES, (ON,)], ids=["off by default", "no image named"])
def test_nothing_is_pre_pulled_unless_asked_and_an_image_is_named(overrides: tuple[str, ...]) -> None:
    docs = _docs(*overrides)
    assert _daemonsets(docs) == []
    assert not _excluded_from_the_platform_egress(docs)


def test_one_init_container_per_job_image_runs_a_no_op_then_a_pause_holds_the_pod() -> None:
    (daemonset,) = _daemonsets(_docs(ON, *IMAGES))
    spec = daemonset["spec"]["template"]["spec"]
    # `command` replaces the image's entrypoint (the runner's): nothing of the image starts.
    assert [(c["image"], c["command"]) for c in spec["initContainers"]] == [
        (MAKE, ["/bin/true"]),
        (CHECK, ["/bin/true"]),
    ]
    (pause,) = spec["containers"]
    assert re.fullmatch(r"registry\.k8s\.io/pause:[\d.]+@sha256:[0-9a-f]{64}", pause["image"])
    assert spec["automountServiceAccountToken"] is False
    assert spec["securityContext"]["runAsNonRoot"] is True
    assert spec["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
    for container in [*spec["initContainers"], pause]:
        assert container["securityContext"] == {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
            "seccompProfile": {"type": "RuntimeDefault"},
        }
        assert container["resources"]["requests"] == {"cpu": "1m", "memory": "8Mi"}


def test_it_is_pulled_and_scheduled_as_the_job_pods_are() -> None:
    """The job pods set no node selector, toleration or priority (`k8s_job`): the pre-puller sets none either;
    their RuntimeClass and pull secrets, it has."""
    (daemonset,) = _daemonsets(
        _docs(
            ON,
            *IMAGES,
            "global.imagePullSecrets={harbor}",
            "global.runner.runtimeClass=kata",
            "tranibor-orchestrator.jobImages.pauseImage=harbor.example/k8s/pause:3.10",
        )
    )
    spec = daemonset["spec"]["template"]["spec"]
    assert spec["imagePullSecrets"] == [{"name": "harbor"}]
    assert spec["runtimeClassName"] == "kata"
    assert spec["containers"][0]["image"] == "harbor.example/k8s/pause:3.10"
    assert not {"nodeSelector", "tolerations", "priorityClassName", "affinity"} & spec.keys()


def test_no_policy_of_the_platform_opens_it_a_network() -> None:
    docs = _docs(ON, *IMAGES)
    assert _excluded_from_the_platform_egress(docs)


def test_every_job_image_of_the_repository_has_the_no_op() -> None:
    """`/bin/true` is Debian's: every job image is built FROM the runner image (ADR 0056), itself Debian."""
    files = [*ROOT.glob("plugins/*/Dockerfile"), ROOT / "packages/render-check/Dockerfile"]
    for dockerfile in [*files, ROOT / "packages/make/Dockerfile"]:
        final = re.findall(r"^FROM (\S+)", dockerfile.read_text(), re.MULTILINE)[-1]
        assert final in {"${RUNNER_IMAGE}", "${RENDER_CHECK_IMAGE}"}, dockerfile
    runner = (ROOT / "docker" / "runner.Dockerfile").read_text()
    assert re.findall(r"^FROM (\S+).* AS runtime$", runner, re.MULTILINE)[0].startswith(
        "python:3.12-slim-bookworm"
    )
