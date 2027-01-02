# SPDX-License-Identifier: Apache-2.0
"""A `k8s_job` run whose Job never gets a pod (#4064): it fails when its Job does, and says why it waits."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_core.domain import WAITING_CAPACITY, ExecRef, StageJobSpec, utcnow

QUOTA = (
    'Error creating: pods "run-r-1-x7k2p" is forbidden: exceeded quota: runners, '
    "requested: limits.cpu=2, used: limits.cpu=11, limited: limits.cpu=12"
)
DEADLINE = {
    "type": "Failed",
    "status": "True",
    "reason": "DeadlineExceeded",
    "message": "Job was active too long",
}
ENDING = {"type": "FailureTarget", "status": "True", "reason": "DeadlineExceeded"}


def _spec(run_id: str) -> StageJobSpec:
    return StageJobSpec(
        run_id=run_id,
        project_slug="demo",
        namespace="tranibor",
        runner_image="harbor.example/runner:1",
        api_url="http://tranibor-api:8000",
        run_token="made-up",  # gitleaks:allow
    )


async def _started(
    cluster: FakeKubernetesApi, *, ago: timedelta = timedelta(minutes=5), **status: Any
) -> tuple[KubernetesJobExecutor, ExecRef]:
    """A Job the controller started `ago`, with no pod: what a full quota leaves."""
    executor = KubernetesJobExecutor(client=cluster)  # type: ignore[arg-type]
    ref = await executor.start(_spec("r-1"))
    start = (utcnow() - ago).strftime("%Y-%m-%dT%H:%M:%SZ")
    cluster.jobs[ref.name]["status"] = {"startTime": start, "ready": 0, **status}
    return executor, ref


def _event(cluster: FakeKubernetesApi, ref: ExecRef, message: str, **fields: Any) -> None:
    uid = cluster.jobs[ref.name]["metadata"]["uid"]
    cluster.store("events")[f"e{len(cluster.store('events'))}"] = {
        "metadata": {"uid": "event"},
        "involvedObject": {"kind": "Job", "name": ref.name, "uid": uid},
        "reason": "FailedCreate",
        "message": message,
        **fields,
    }


async def test_a_job_past_its_deadline_without_a_pod_has_failed() -> None:
    cluster = FakeKubernetesApi()
    executor, ref = await _started(cluster, conditions=[ENDING, DEADLINE], uncountedTerminatedPods={})
    status = await executor.status(ref)
    assert (status.state, status.reason) == ("failed", "DeadlineExceeded")
    assert "Job was active too long" in status.message


async def test_a_job_still_ending_has_not_failed_yet() -> None:
    cluster = FakeKubernetesApi()
    executor, ref = await _started(cluster, conditions=[ENDING])
    assert (await executor.status(ref)).state == "pending"


async def test_a_job_failed_without_a_pod_holds_no_place_of_the_cap() -> None:
    cluster = FakeKubernetesApi()
    _, ref = await _started(cluster, conditions=[DEADLINE])
    capped = KubernetesJobExecutor(client=cluster, max_active=1)  # type: ignore[arg-type]
    other = await capped.start(_spec("r-2"))
    assert not cluster.jobs[other.name]["spec"].get("suspend"), ref.name


async def test_a_job_the_quota_refuses_a_pod_says_so() -> None:
    cluster = FakeKubernetesApi()
    executor, ref = await _started(cluster)
    _event(cluster, ref, QUOTA)
    status = await executor.status(ref)
    assert (status.state, status.reason) == ("pending", WAITING_CAPACITY)
    assert status.message == (
        "waiting for capacity: exceeded quota limits.cpu (requested 2, used 11, limited 12)"
    )


async def test_another_refusal_is_said_without_the_pod_s_passing_name() -> None:
    cluster = FakeKubernetesApi()
    executor, ref = await _started(cluster)
    _event(
        cluster,
        ref,
        'Error creating: pods "run-r-1-old" is forbidden: old',
        lastTimestamp="2026-01-01T00:00:00Z",
    )
    _event(
        cluster,
        ref,
        'Error creating: pods "run-r-1-abcde" is forbidden: maximum memory usage per Container is 4Gi',
        lastTimestamp="2026-01-01T00:05:00Z",
    )
    status = await executor.status(ref)
    assert status.message == (
        "waiting for capacity: the pod was refused: maximum memory usage per Container is 4Gi"
    )


@pytest.mark.parametrize("case", ["early", "a pod", "an earlier Job's event", "no right to events"])
async def test_a_wait_nothing_explains_says_nothing(case: str) -> None:
    cluster = FakeKubernetesApi()
    ago = timedelta(seconds=5) if case == "early" else timedelta(minutes=5)
    executor, ref = await _started(cluster, ago=ago)
    _event(cluster, ref, QUOTA)
    if case == "a pod":
        cluster.store("pods")["p"] = {"metadata": {"uid": "pod", "name": "p"}}
    if case == "an earlier Job's event":
        cluster.store("events")["e0"]["involvedObject"]["uid"] = "an-earlier-job"
    if case == "no right to events":
        cluster.refuse[("GET", "/events")] = 403
    status = await executor.status(ref)
    assert (status.state, status.reason, status.message) == ("pending", None, "")
