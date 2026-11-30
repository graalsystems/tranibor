# SPDX-License-Identifier: Apache-2.0
"""An executor whose agent pods cannot run under a RuntimeClass refuses it, one sentence for every caller
(finding #2361): Tekton's steps fail to load its entrypoint under gVisor."""

from __future__ import annotations

import pytest
from tranibor_core.runtime_class import executor_runtime_refusal


@pytest.mark.parametrize("runtime_class", ["gvisor", "runsc"])
def test_tekton_under_gvisor_is_refused_with_what_to_do(runtime_class: str) -> None:
    refusal = executor_runtime_refusal("tekton", runtime_class)
    assert refusal is not None
    for wanted in (f"`{runtime_class}`", "#2361", "runc or Kata", "global.runner.executor: k8s_job"):
        assert wanted in refusal, refusal


@pytest.mark.parametrize("runtime_class", [None, "", "kata", "kata-vm-isolation", "runc"])
def test_tekton_under_runc_or_kata_runs(runtime_class: str | None) -> None:
    assert executor_runtime_refusal("tekton", runtime_class) is None


@pytest.mark.parametrize("executor", ["k8s_job", "agent_sandbox", "aca", "local_docker"])
def test_the_other_executors_run_under_gvisor(executor: str) -> None:
    assert executor_runtime_refusal(executor, "gvisor") is None
