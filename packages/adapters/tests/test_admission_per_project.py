"""One project's share of the agent slots (ADR 0333), on both queuing executors, against their fakes.

Found on a production instance on 2026-12-17/18: the `agent_sandbox` executor runs every project in the
release's namespace, and one project that had opened fifteen runs held every slot of `maxActive` while the
other projects' first steps waited behind it. `runner.maxActivePerProject` bounds what one project holds; a
run whose project holds its share is passed over, and the slot goes to the next run in admission order
(ADR 0332's order, which the share does not change).
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.executor.queue_order import PROJECT, next_in_line
from tranibor_adapters.fakes.agent_sandbox import FakeSandboxCluster
from tranibor_contracts import ExecutorKind
from tranibor_core.admission_order import AdmissionClass
from tranibor_core.domain import ExecRef, StageJobSpec

from .test_agent_sandbox import _executor, _ref
from .test_agent_sandbox import _spec as _sandbox_spec
from .test_k8s_job import _ClusterClient
from .test_k8s_job import _spec as _job_spec

FURTHER = AdmissionClass.FURTHER_ALONG


# ───────────────────────────── the rule ─────────────────────────────


def _waiting(name: str, project: str | None, at: str, admission: str = "other") -> dict[str, Any]:
    labels = {"tranibor/admission": admission, **({PROJECT: project} if project else {})}
    return {"metadata": {"name": name, "labels": labels, "creationTimestamp": at}}


def test_a_project_holding_its_share_is_passed_over_and_the_slot_goes_to_the_next() -> None:
    waiting = [_waiting("a-3", "a", "1"), _waiting("a-4", "a", "2"), _waiting("b-1", "b", "3")]
    assert next_in_line(waiting, 1, held={"a": 2}, per_project=2) == {"b-1"}
    assert next_in_line(waiting, 1, held={"a": 1}, per_project=2) == {"a-3"}, "below its share: the order"
    assert next_in_line(waiting, 1, held={"a": 2}) == {"a-3"}, "no share: ADR 0332's order alone"


def test_the_runs_chosen_in_one_pass_count_against_their_projects_share() -> None:
    """Three free slots, a project one below its share: one of its runs, then the others'."""
    waiting = [_waiting("a-1", "a", "1"), _waiting("a-2", "a", "2"), _waiting("b-1", "b", "3")]
    assert next_in_line(waiting, 3, held={"a": 1}, per_project=2) == {"a-1", "b-1"}


def test_the_share_does_not_change_the_order_between_the_others() -> None:
    waiting = [
        _waiting("a-1", "a", "1", "further-along"),
        _waiting("b-1", "b", "2", "finding"),
        _waiting("c-1", "c", "3", "further-along"),
    ]
    assert next_in_line(waiting, 1, held={"a": 1}, per_project=1) == {"c-1"}, "a finding stays last"


def test_a_run_whose_object_names_no_project_is_never_passed_over() -> None:
    """A Secret a release before ADR 0333 wrote carries no project: its share cannot be counted."""
    waiting = [_waiting("old-1", None, "1"), _waiting("old-2", None, "2")]
    assert next_in_line(waiting, 2, held={"": 9}, per_project=1) == {"old-1", "old-2"}


# ───────────────────────────── agent_sandbox ─────────────────────────────


def _sandbox(run_id: str, project: str, admission: AdmissionClass = AdmissionClass.OTHER) -> StageJobSpec:
    return _sandbox_spec(run_id).model_copy(update={"project_slug": project, "admission": admission})


async def _ends(cluster: FakeSandboxCluster, executor: Any, run_id: str) -> None:
    cluster.reconcile()
    await executor.status(_ref(run_id))
    cluster.finish(run_id)


async def test_sandbox_a_project_holding_its_share_lets_another_project_through() -> None:
    """The production case: one project's burst, then another project's first step."""
    cluster = FakeSandboxCluster()
    cluster.warm(6)
    executor = _executor(cluster, max_active=3, max_active_per_project=2)
    for run_id in ("a-1", "a-2", "a-3", "a-4"):
        await executor.start(_sandbox(run_id, "alpha"))
    other = await executor.start(_sandbox("b-1", "beta"))
    assert sorted(cluster.claims) == ["run-a-1", "run-a-2", "run-b-1"], "beta's run is not behind alpha's"
    said = (await executor.status(_ref("a-3"))).message
    assert (
        said
        == "waiting for a slot (3 of 3 runner slots taken in the namespace; its project holds 2 of its 2)"
    )
    assert "run-b-1" in cluster.claims and (await executor.status(other)).message == ""

    await _ends(cluster, executor, "b-1")
    assert "waiting for a slot" in (await executor.status(_ref("a-3"))).message, "alpha still holds its share"
    await _ends(cluster, executor, "a-1")
    assert (await executor.status(_ref("a-3"))).message == "", "alpha below its share: its oldest run"
    assert "waiting for a slot" in (await executor.status(_ref("a-4"))).message


async def test_sandbox_a_share_without_a_namespace_cap() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(4)
    executor = _executor(cluster, max_active_per_project=1)
    await executor.start(_sandbox("a-1", "alpha"))
    await executor.start(_sandbox("a-2", "alpha"))
    await executor.start(_sandbox("b-1", "beta"))
    assert sorted(cluster.claims) == ["run-a-1", "run-b-1"]
    assert (await executor.status(_ref("a-2"))).message == "waiting for a slot (its project holds 1 of its 1)"
    await _ends(cluster, executor, "a-1")
    assert (await executor.status(_ref("a-2"))).message == ""


async def test_sandbox_a_job_step_takes_no_share() -> None:
    """The share bounds the agents' slots; a `job` step has its own cap (ADR 0332)."""
    from tranibor_core.admission_order import Slot

    cluster = FakeSandboxCluster()
    cluster.warm(3)
    executor = _executor(cluster, max_active_per_project=1)
    await executor.start(_sandbox("a-1", "alpha"))
    await executor.start(_sandbox("a-job", "alpha").model_copy(update={"slot": Slot.JOB}))
    assert sorted(cluster.claims) == ["run-a-1", "run-a-job"]


# ───────────────────────────── k8s_job ─────────────────────────────


def _job(run_id: str, project: str) -> StageJobSpec:
    return _job_spec().model_copy(update={"run_id": run_id, "project_slug": project})


def _k8s_ref(run_id: str) -> ExecRef:
    return ExecRef(kind=ExecutorKind.K8S_JOB, name=f"run-{run_id}", namespace="tranibor", run_id=run_id)


def _suspended(client: Any, run_id: str) -> bool:
    return bool(client.jobs[f"run-{run_id}"]["spec"].get("suspend"))


async def test_k8s_job_a_project_holding_its_share_lets_another_project_through() -> None:
    """A namespace pattern the projects share (`runner.namespacePattern` without `{slug}`)."""
    client = _ClusterClient()
    executor = KubernetesJobExecutor(client=client, max_active=3, max_active_per_project=2)  # type: ignore[arg-type]
    for run_id in ("a-1", "a-2", "a-3"):
        await executor.start(_job(run_id, "alpha"))
    await executor.start(_job("b-1", "beta"))
    assert [_suspended(client, r) for r in ("a-1", "a-2", "a-3", "b-1")] == [False, False, True, False]
    said = (await executor.status(_k8s_ref("a-3"))).message
    assert said == "waiting for a slot (cap 3 per namespace, 2 per project)"

    client.jobs["run-b-1"]["status"] = {"succeeded": 1}
    await executor.status(_k8s_ref("a-3"))
    assert _suspended(client, "a-3"), "alpha still holds its share"
    client.jobs["run-a-1"]["status"] = {"succeeded": 1}
    await executor.status(_k8s_ref("a-3"))
    assert not _suspended(client, "a-3")


# ───────────────────────────── the deployment's value ─────────────────────────────


@pytest.mark.parametrize("kind", ["k8s_job", "agent_sandbox"])
def test_the_share_is_the_deployments(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """`runner.maxActivePerProject`, which the chart sets as `TRANIBOR_RUNNER_MAX_ACTIVE_PER_PROJECT`; a
    connector's configuration does not set it."""
    from tranibor_adapters import build

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_RUNNER_MAX_ACTIVE_PER_PROJECT", "4")
    config = {"kubernetes": {"token": "t", "verify": False}, "max_active_per_project": 9}
    assert build("runtime", kind, config).max_active_per_project == 4
    monkeypatch.delenv("TRANIBOR_RUNNER_MAX_ACTIVE_PER_PROJECT")
    assert build("runtime", kind, config).max_active_per_project == 0, "unset: no share"
