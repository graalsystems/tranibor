"""The queue admits a work item further along first, a finding an agent opened last, and a job step has a cap
of its own (ADR 0332, S101-02), on both queuing executors, against their fakes.

Found on a production instance on 2026-12-17: three agent slots, fifteen runs of one project in flight, and a
ticket's release notes waited behind the triage and the plan of six findings the agents had opened. A
deterministic `job` step took the same slot as an agent.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.fakes.agent_sandbox import FakeSandboxCluster
from tranibor_contracts import ExecutorKind
from tranibor_core.admission_order import AdmissionClass, Slot, admission_class, admission_rank, slot_of
from tranibor_core.domain import ExecRef, StageJobSpec

from .test_agent_sandbox import _executor, _ref
from .test_agent_sandbox import _spec as _sandbox_spec
from .test_k8s_job import _ClusterClient
from .test_k8s_job import _spec as _job_spec

FURTHER = AdmissionClass.FURTHER_ALONG
OTHER = AdmissionClass.OTHER
FINDING = AdmissionClass.FINDING


# ───────────────────────────── the rule ─────────────────────────────


def test_the_class_of_a_run() -> None:
    def of(approved: bool, past: bool, finding: bool) -> AdmissionClass:
        return admission_class(approved_by_a_person=approved, past_a_step=past, opened_as_finding=finding)

    assert of(False, False, False) == OTHER, "a work item's first step"
    assert of(False, True, False) == FURTHER, "past its first step"
    assert of(True, False, False) == FURTHER, "a person approved something of it"
    assert of(False, False, True) == FINDING
    assert of(False, True, True) == FINDING, "a finding past a step is still one nobody asked for"
    assert of(True, True, True) == FURTHER, "a finding a person approved is real work"


def test_a_run_without_labels_is_an_agents_run_of_class_other() -> None:
    """An object a release before ADR 0332 wrote has neither label."""
    assert admission_rank(None) == admission_rank("other") == admission_rank("nonsense")
    assert admission_rank("further-along") < admission_rank("other") < admission_rank("finding")
    assert slot_of(None) == slot_of("agent") == slot_of("nonsense") == Slot.AGENT
    assert slot_of("job") == Slot.JOB


# ───────────────────────────── agent_sandbox ─────────────────────────────


async def _ends(cluster: FakeSandboxCluster, executor: Any, run_id: str) -> None:
    """The run's sandbox comes up, gets its run, and its runner exits."""
    cluster.reconcile()
    await executor.status(_ref(run_id))
    cluster.finish(run_id)


def _sandbox(run_id: str, admission: AdmissionClass = OTHER, slot: Slot = Slot.AGENT) -> StageJobSpec:
    return _sandbox_spec(run_id).model_copy(update={"admission": admission, "slot": slot})


async def test_sandbox_a_work_item_further_along_is_admitted_first_and_a_finding_last() -> None:
    """The production case: a finding's triage and another ticket's plan queued first, then a ticket's
    release notes; the slot that frees up goes to the release notes, and the finding waits for the rest."""
    cluster = FakeSandboxCluster()
    cluster.warm(4)
    executor = _executor(cluster, max_active=1)
    running = await executor.start(_sandbox("r-1"))
    finding = await executor.start(_sandbox("r-finding", FINDING))
    other = await executor.start(_sandbox("r-other", OTHER))
    notes = await executor.start(_sandbox("r-notes", FURTHER))
    assert list(cluster.claims) == ["run-r-1"]
    said = (await executor.status(notes)).message
    assert said == "waiting for a slot (1 of 1 runner slots taken in the namespace)", "first in line"
    assert "2 queued before it" in (await executor.status(finding)).message, "last, though it came first"

    cluster.reconcile()
    await executor.status(running)
    cluster.finish("r-1")
    for ref in (finding, other):
        assert "waiting for a slot" in (await executor.status(ref)).message, f"{ref.name} jumped the queue"
    assert (await executor.status(notes)).message == "", "the release notes take the slot"
    assert sorted(cluster.claims) == ["run-r-1", "run-r-notes"]

    cluster.reconcile()
    await executor.status(notes)
    cluster.finish("r-notes")
    assert "waiting for a slot" in (await executor.status(finding)).message
    assert (await executor.status(other)).message == "", "then the other run, and the finding last"


async def test_sandbox_first_come_first_served_within_a_class() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(3)
    executor = _executor(cluster, max_active=1)
    await executor.start(_sandbox("r-1"))
    older = await executor.start(_sandbox("r-older", FURTHER))
    newer = await executor.start(_sandbox("r-newer", FURTHER))
    await _ends(cluster, executor, "r-1")
    assert "1 queued before it" in (await executor.status(newer)).message
    assert (await executor.status(older)).message == ""


async def test_sandbox_a_new_run_does_not_take_a_free_slot_from_a_waiting_one_ranked_before_it() -> None:
    """A slot freed between two polls: the run that starts in that window is queued behind the waiting run
    of a better class, and goes ahead of a waiting one of a lesser class."""
    cluster = FakeSandboxCluster()
    cluster.warm(4)
    executor = _executor(cluster, max_active=1)
    await executor.start(_sandbox("r-1"))
    await executor.start(_sandbox("r-further", FURTHER))
    await _ends(cluster, executor, "r-1")  # nobody polled the waiting run yet
    await executor.start(_sandbox("r-new", OTHER))
    assert "run-r-new" not in cluster.claims, "it would have jumped a run further along"

    cluster2 = FakeSandboxCluster()
    cluster2.warm(4)
    executor2 = _executor(cluster2, max_active=1)
    await executor2.start(_sandbox("r-1"))
    await executor2.start(_sandbox("r-finding", FINDING))
    await _ends(cluster2, executor2, "r-1")
    await executor2.start(_sandbox("r-new", FURTHER))
    assert "run-r-new" in cluster2.claims and "run-r-finding" not in cluster2.claims


async def test_sandbox_an_admitted_run_keeps_its_slot() -> None:
    """No preemption: a finding already running keeps its sandbox when a run further along arrives."""
    cluster = FakeSandboxCluster()
    cluster.warm(2)
    executor = _executor(cluster, max_active=1)
    finding = await executor.start(_sandbox("r-finding", FINDING))
    cluster.reconcile()
    assert (await executor.status(finding)).state == "running"
    later = await executor.start(_sandbox("r-further", FURTHER))
    assert (await executor.status(finding)).state == "running"
    assert "waiting for a slot" in (await executor.status(later)).message
    assert "run-r-finding" in cluster.claims and "run-r-further" not in cluster.claims


async def test_sandbox_a_resumed_sandbox_is_not_queued_behind_a_run_further_along() -> None:
    """#3300 still holds: a person answered, the sandbox comes back at once, whatever waits in the queue."""
    cluster = FakeSandboxCluster()
    cluster.warm(3)
    executor = _executor(cluster, max_active=1)
    asked = await executor.start(_sandbox("r-asked", FINDING))
    cluster.reconcile()
    await executor.status(asked)
    cluster.finish("r-asked")
    assert await executor.suspend(asked, datetime(2026, 12, 18, tzinfo=UTC)) is True
    busy = await executor.start(_sandbox("r-busy"))
    waiting = await executor.start(_sandbox("r-further", FURTHER))
    assert "run-r-busy" in cluster.claims and "run-r-further" not in cluster.claims

    assert await executor.resume(asked, "second", datetime(2026, 12, 18, 1, tzinfo=UTC)) is True
    cluster.reconcile()
    assert (await executor.status(asked)).state == "running"
    assert "2 of 1 runner slots taken" in (await executor.status(waiting)).message
    cluster.reconcile()
    await executor.status(busy)
    cluster.finish("r-busy")
    cluster.finish("r-asked")
    assert (await executor.status(waiting)).message == ""


async def test_sandbox_a_job_step_has_its_own_cap() -> None:
    """Every agent slot taken, a job runs at once; a job waits behind jobs only; its end frees a job's slot,
    never an agent's."""
    cluster = FakeSandboxCluster()
    cluster.warm(6)
    executor = _executor(cluster, max_active=1, max_active_jobs=1)
    await executor.start(_sandbox("r-agent"))
    await executor.start(_sandbox("r-job", slot=Slot.JOB))
    assert sorted(cluster.claims) == ["run-r-agent", "run-r-job"], "the job does not wait behind the agent"
    assert cluster.claims["run-r-job"]["metadata"]["labels"]["tranibor/slot"] == "job"

    agent2 = await executor.start(_sandbox("r-agent-2", FURTHER))
    job2 = await executor.start(_sandbox("r-job-2", slot=Slot.JOB))
    assert "run-r-agent-2" not in cluster.claims and "run-r-job-2" not in cluster.claims
    assert (await executor.status(job2)).message == (
        "waiting for a slot (1 of 1 job slots taken in the namespace)"
    )
    assert (await executor.status(agent2)).message == (
        "waiting for a slot (1 of 1 runner slots taken in the namespace)"
    ), "the running job takes none of the agents' slots"

    cluster.reconcile()
    await executor.status(_ref("r-job"))
    cluster.finish("r-job")
    assert "waiting for a slot" in (await executor.status(agent2)).message, "a job's end frees no agent slot"
    assert (await executor.status(job2)).message == ""


async def test_sandbox_without_a_jobs_cap_a_job_never_waits() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(4)
    executor = _executor(cluster, max_active=1)
    await executor.start(_sandbox("r-agent"))
    for name in ("r-job-1", "r-job-2"):
        await executor.start(_sandbox(name, slot=Slot.JOB))
    assert sorted(cluster.claims) == ["run-r-agent", "run-r-job-1", "run-r-job-2"]
    assert cluster.secrets["run-r-job-1"]["metadata"]["labels"]["tranibor/queued"] == "false"


async def test_sandbox_a_claim_written_before_adr_0332_counts_as_an_agent() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(3)
    executor = _executor(cluster, max_active=1, max_active_jobs=1)
    await executor.start(_sandbox("r-old"))
    for key in ("tranibor/slot", "tranibor/admission"):
        del cluster.claims["run-r-old"]["metadata"]["labels"][key]
    agent = await executor.start(_sandbox("r-agent"))
    await executor.start(_sandbox("r-job", slot=Slot.JOB))
    assert "waiting for a slot" in (await executor.status(agent)).message
    assert "run-r-job" in cluster.claims


# ───────────────────────────── k8s_job ─────────────────────────────


def _job(run_id: str, admission: AdmissionClass = OTHER, slot: Slot = Slot.AGENT) -> StageJobSpec:
    return _job_spec().model_copy(update={"run_id": run_id, "admission": admission, "slot": slot})


def _k8s_ref(run_id: str) -> ExecRef:
    return ExecRef(kind=ExecutorKind.K8S_JOB, name=f"run-{run_id}", namespace="tranibor", run_id=run_id)


def _suspended(client: Any, run_id: str) -> bool:
    return bool(client.jobs[f"run-{run_id}"]["spec"].get("suspend"))


async def test_k8s_job_a_work_item_further_along_is_admitted_first_and_a_finding_last() -> None:
    client = _ClusterClient()
    executor = KubernetesJobExecutor(client=client, max_active=1)  # type: ignore[arg-type]
    await executor.start(_job("r-1"))
    await executor.start(_job("r-finding", FINDING))
    await executor.start(_job("r-other", OTHER))
    await executor.start(_job("r-notes", FURTHER))
    await executor.start(_job("r-notes-2", FURTHER))
    assert all(_suspended(client, r) for r in ("r-finding", "r-other", "r-notes", "r-notes-2"))
    assert client.jobs["run-r-notes"]["metadata"]["labels"]["tranibor/admission"] == "further-along"

    client.jobs["run-r-1"]["status"] = {"succeeded": 1}
    for run_id in ("r-finding", "r-other", "r-notes-2"):
        await executor.status(_k8s_ref(run_id))
        assert _suspended(client, run_id), f"{run_id} jumped the queue"
    await executor.status(_k8s_ref("r-notes"))
    assert not _suspended(client, "r-notes"), "the oldest run further along goes through"

    client.jobs["run-r-notes"]["status"] = {"succeeded": 1}
    await executor.status(_k8s_ref("r-notes-2"))
    client.jobs["run-r-notes-2"]["status"] = {"succeeded": 1}
    await executor.status(_k8s_ref("r-finding"))
    assert _suspended(client, "r-finding"), "the finding comes last"
    await executor.status(_k8s_ref("r-other"))
    assert not _suspended(client, "r-other")


async def test_k8s_job_a_new_run_does_not_take_a_free_place_from_a_waiting_one_ranked_before_it() -> None:
    client = _ClusterClient()
    executor = KubernetesJobExecutor(client=client, max_active=1)  # type: ignore[arg-type]
    await executor.start(_job("r-1"))
    await executor.start(_job("r-finding", FINDING))
    await executor.start(_job("r-further", FURTHER))
    client.jobs["run-r-1"]["status"] = {"succeeded": 1}  # nobody polled the waiting runs yet
    await executor.start(_job("r-new", OTHER))
    assert _suspended(client, "r-new"), "it would have jumped a run further along"
    await executor.status(_k8s_ref("r-further"))
    assert not _suspended(client, "r-further")


async def test_k8s_job_an_admitted_run_keeps_its_place() -> None:
    client = _ClusterClient()
    executor = KubernetesJobExecutor(client=client, max_active=1)  # type: ignore[arg-type]
    await executor.start(_job("r-finding", FINDING))
    await executor.start(_job("r-further", FURTHER))
    assert not _suspended(client, "r-finding") and _suspended(client, "r-further")
    await executor.status(_k8s_ref("r-further"))
    assert not _suspended(client, "r-finding"), "never suspended again"


async def test_k8s_job_a_job_step_has_its_own_cap() -> None:
    client = _ClusterClient()
    executor = KubernetesJobExecutor(client=client, max_active=1, max_active_jobs=1)  # type: ignore[arg-type]
    await executor.start(_job("r-agent"))
    await executor.start(_job("r-job", slot=Slot.JOB))
    assert not _suspended(client, "r-job"), "the job does not wait behind the agent"
    await executor.start(_job("r-agent-2", FURTHER))
    await executor.start(_job("r-job-2", slot=Slot.JOB))
    assert _suspended(client, "r-agent-2") and _suspended(client, "r-job-2")
    said = (await executor.status(_k8s_ref("r-job-2"))).message
    assert said == "waiting for a slot of a job (cap 1 per namespace)"

    client.jobs["run-r-job"]["status"] = {"succeeded": 1}
    await executor.status(_k8s_ref("r-agent-2"))
    assert _suspended(client, "r-agent-2"), "a job's end frees no agent slot"
    await executor.status(_k8s_ref("r-job-2"))
    assert not _suspended(client, "r-job-2")


async def test_k8s_job_without_a_jobs_cap_a_job_never_waits() -> None:
    client = _ClusterClient()
    executor = KubernetesJobExecutor(client=client, max_active=1)  # type: ignore[arg-type]
    await executor.start(_job("r-agent"))
    for run_id in ("r-job-1", "r-job-2"):
        await executor.start(_job(run_id, slot=Slot.JOB))
        assert not _suspended(client, run_id)
    await executor.start(_job("r-agent-2"))
    assert _suspended(client, "r-agent-2"), "the jobs running take none of the agents' slots either"


# ───────────────────────────── the deployment's value ─────────────────────────────


@pytest.mark.parametrize("kind", ["k8s_job", "agent_sandbox"])
def test_the_jobs_cap_is_the_deployments(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """`runner.maxActiveJobs`, which the chart sets as `TRANIBOR_RUNNER_MAX_ACTIVE_JOBS`, read where the
    executor is built; a connector's configuration does not set it."""
    from tranibor_adapters import build

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_RUNNER_MAX_ACTIVE", "3")
    monkeypatch.setenv("TRANIBOR_RUNNER_MAX_ACTIVE_JOBS", "2")
    config = {"kubernetes": {"token": "t", "verify": False}, "max_active_jobs": 9}
    executor = build("runtime", kind, config)
    assert (executor.max_active, executor.max_active_jobs) == (3, 2)
    monkeypatch.delenv("TRANIBOR_RUNNER_MAX_ACTIVE_JOBS")
    assert build("runtime", kind, config).max_active_jobs == 0, "unset: no ceiling"
