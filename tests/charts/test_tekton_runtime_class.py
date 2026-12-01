"""The chart refuses the `tekton` executor under gVisor (finding #2361): every step of its agent stage
fails to load Tekton's entrypoint there. Runc and Kata render, and `k8s_job` keeps gVisor."""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
BASE = ("global.rbac.jobRunner=true", "tranibor-orchestrator.runner.namespacePattern=tranibor")

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*overrides: str) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "tranibor", str(CHART), "--namespace", "tranibor"]
    for override in (*overrides, *BASE):
        command += ["--set", override]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)


@pytest.mark.parametrize("where", ["global.runner.runtimeClass", "tranibor-orchestrator.runner.runtimeClass"])
@pytest.mark.parametrize("runtime_class", ["gvisor", "runsc"])
def test_tekton_under_gvisor_is_refused_at_render(where: str, runtime_class: str) -> None:
    rendered = _render("global.runner.executor=tekton", f"{where}={runtime_class}")
    assert rendered.returncode != 0
    assert "#2361" in rendered.stderr and "global.runner.executor: k8s_job" in rendered.stderr


@pytest.mark.parametrize(
    ("executor", "runtime_class"),
    [("tekton", ""), ("tekton", "kata-vm-isolation"), ("tekton", "runc"), ("k8s_job", "gvisor")],
)
def test_the_other_pairs_render(executor: str, runtime_class: str) -> None:
    rendered = _render(f"global.runner.executor={executor}", f"global.runner.runtimeClass={runtime_class}")
    assert rendered.returncode == 0, rendered.stderr
