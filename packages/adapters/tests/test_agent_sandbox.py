"""The `agent_sandbox` executor (S35-02, ADR 0016), against the scriptable fake cluster.

What is proved without a cluster: a warm sandbox holds no token before a claim binds it; the
token reaches exactly the pod bound to its run, once; a sandbox serves one run and is never
handed out again; the queue holds runs without a claim and admits them in arrival order; the
policy's RuntimeClass is never silently dropped; what the executor writes fits the pinned CRDs.
What only a cluster proves is in `tests/cluster/test_agent_sandbox.py`.
"""

from __future__ import annotations

import base64
import importlib.util
import pathlib
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import httpx
import pytest
from tranibor_adapters.errors import ConfigurationError, UpstreamError
from tranibor_adapters.executor.agent_sandbox import AgentSandboxExecutor
from tranibor_adapters.executor.label_value import label_value
from tranibor_adapters.fakes.agent_sandbox import FakeSandboxCluster
from tranibor_contracts import ExecutorKind
from tranibor_core.domain import NODE_LOST, WAITING_CAPACITY, ExecRef, StageJobSpec, utcnow

ROOT = pathlib.Path(__file__).resolve().parents[3]


def _crds() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "agent_sandbox_crds", ROOT / "tests" / "fixtures" / "agent_sandbox" / "crds.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _spec(run_id: str, token: str = "token-1", **extra: Any) -> StageJobSpec:
    return StageJobSpec(
        run_id=run_id,
        project_slug="demo",
        namespace="tranibor",
        runner_image="harbor.example/choregos-runner:0.17.12",
        api_url="http://choregos-api:8000/api/v1/internal",
        run_token=token,
        env={"HTTP_PROXY": "http://proxy:3128"},
        labels={"choregos/work-item": "DEMO-1"},
        **extra,
    )


def _executor(cluster: FakeSandboxCluster, **options: Any) -> AgentSandboxExecutor:
    return AgentSandboxExecutor(
        client=cluster,  # type: ignore[arg-type]
        http=httpx.AsyncClient(transport=cluster.transport),
        **options,
    )


def _ref(run_id: str) -> ExecRef:
    return ExecRef(kind=ExecutorKind.AGENT_SANDBOX, name=f"run-{run_id}", namespace="tranibor", run_id=run_id)


def _tokens_seen(cluster: FakeSandboxCluster) -> dict[str, list[str]]:
    return {
        pod.name: [a["run_token"] for a in pod.assignments] for pod in cluster.all_pods() if pod.assignments
    }


async def test_a_warm_sandbox_holds_no_token_until_a_claim_binds_it() -> None:
    cluster = FakeSandboxCluster()
    warm = cluster.warm(2)
    executor = _executor(cluster)

    ref = await executor.start(_spec("r-1", token="secret-r1"))
    # Claimed but not yet bound by the controller: nothing has left the run's Secret.
    assert (await executor.status(ref)).state == "pending"
    assert _tokens_seen(cluster) == {}

    cluster.reconcile()
    sandbox = cluster.sandbox_of("r-1")
    assert sandbox is not None and sandbox.name in warm, "a warm sandbox is adopted"
    status = await executor.status(ref)
    assert status.state == "running"
    # Exactly one pod has the token: the one bound to THIS run's claim. The other warm one: nothing.
    assert _tokens_seen(cluster) == {sandbox.name: ["secret-r1"]}
    pushed = sandbox.pods[0].assignments[0]
    assert pushed["run_id"] == "r-1"
    assert pushed["api_url"] == "http://choregos-api:8000/api/v1/internal"
    assert pushed["env"]["HTTP_PROXY"] == "http://proxy:3128"


async def test_the_assignment_is_pushed_once() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    for _ in range(3):
        assert (await executor.status(ref)).state == "running"
    pod = cluster.pod_of("r-1")
    assert pod is not None and len(pod.assignments) == 1


async def test_a_sandbox_serves_one_run_and_is_never_handed_out_again() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    first = await executor.start(_spec("r-1", token="t1"))
    cluster.reconcile()
    await executor.status(first)
    used = cluster.sandbox_of("r-1")
    assert used is not None

    cluster.finish("r-1", exit_code=0)
    assert (await executor.status(first)).state == "succeeded"
    await executor.cancel(first)  # what the controller's ttlSecondsAfterFinished does later
    assert used.name in cluster.deleted

    second = await executor.start(_spec("r-2", token="t2"))
    cluster.reconcile()
    await executor.status(second)
    fresh = cluster.sandbox_of("r-2")
    assert fresh is not None and fresh.name != used.name
    assert fresh.cold, "the pool was empty: a cold start from the template, never a used sandbox"
    for pod in cluster.all_pods():
        assert len({a["run_id"] for a in pod.assignments}) <= 1, f"{pod.name} served two runs"


async def test_a_sandbox_that_already_serves_another_run_fails_the_run() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    sandbox = cluster.sandbox_of("r-1")
    assert sandbox is not None and sandbox.pod is not None
    sandbox.pod.assignments.append({"run_id": "intruder", "run_token": "x"})
    with pytest.raises(UpstreamError, match="already serves another run"):
        await executor.status(ref)


async def test_a_run_with_a_policy_runtime_class_the_pool_lacks_is_refused() -> None:
    """`sandbox.runtime: gvisor` must not be bypassed by a pool made without it."""
    cluster = FakeSandboxCluster()
    with pytest.raises(ConfigurationError, match="RuntimeClass"):
        await _executor(cluster).start(_spec("r-1", runtime_class="gvisor"))
    assert cluster.claims == {} and cluster.secrets == {}
    await _executor(cluster, runtime_class="gvisor").start(_spec("r-2", runtime_class="gvisor"))
    assert "run-r-2" in cluster.claims


async def test_the_token_lives_in_a_secret_owned_by_the_claim() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    await executor.start(_spec("r-1", token="secret-r1"))
    secret = cluster.secrets["run-r-1"]
    assert base64.b64decode(secret["data"]["token"]).decode() == "secret-r1"
    (owner,) = secret["metadata"]["ownerReferences"]
    assert (owner["kind"], owner["name"]) == ("SandboxClaim", "run-r-1")
    claim = cluster.claims["run-r-1"]
    assert "secret-r1" not in str(claim), (
        "a token in the claim's spec would be readable by anyone who reads claims"
    )
    cluster.expire("r-1")
    assert "run-r-1" not in cluster.secrets, "the claim's end takes the token with it"


async def test_renew_replaces_the_token_before_the_push() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1", token="old"))
    await executor.renew(ref, "fresh")
    cluster.reconcile()
    await executor.status(ref)
    pod = cluster.pod_of("r-1")
    assert pod is not None and [a["run_token"] for a in pod.assignments] == ["fresh"]


async def test_start_is_idempotent() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    await executor.start(_spec("r-1"))
    await executor.start(_spec("r-1"))
    assert list(cluster.claims) == ["run-r-1"]
    assert [m for m, p in cluster.calls if p.endswith("/sandboxclaims")].count("POST") == 1


async def test_a_start_replayed_after_a_refused_handover_still_gives_the_token_to_the_claim() -> None:
    """S22-34: the claim is made, then handing it the Secret fails (a 403, a timeout). The
    activity retries, finds the claim and returns: before, the Secret then stayed ownerless and
    outlived the run (the dev tenant's leak, seen with `k8s_job` on 2026-09-27)."""
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    cluster.refuse[("PATCH", "/secrets/run-r-1")] = 403
    with pytest.raises(UpstreamError):
        await executor.start(_spec("r-1"))
    assert "run-r-1" in cluster.claims and "run-r-1" in cluster.secrets, "the claim exists: its token stays"

    await executor.start(_spec("r-1"))  # the activity's retry
    (owner,) = cluster.secrets["run-r-1"]["metadata"]["ownerReferences"]
    assert (owner["kind"], owner["name"]) == ("SandboxClaim", "run-r-1")
    cluster.expire("r-1")
    assert "run-r-1" not in cluster.secrets, "the claim's end takes the token with it"


async def test_a_claim_that_cannot_be_made_leaves_no_token_behind() -> None:
    """S22-34: the Secret is written, then the claim is refused (quota, admission, RBAC). The
    run fails, and nothing will ever own that Secret: it is deleted on the spot."""
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    cluster.refuse[("POST", "/sandboxclaims")] = 403
    with pytest.raises(UpstreamError):
        await executor.start(_spec("r-1"))
    assert cluster.claims == {} and cluster.secrets == {}


async def test_renewing_a_token_keeps_it_owned_by_the_claim() -> None:
    """A PUT replaces the metadata: a renewal that dropped the owner reference would make the
    token outlive its run — what `k8s_job`'s renewal did to queued runs (S22-34)."""
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1", token="old"))
    await executor.renew(ref, "fresh")
    cluster.expire("r-1")
    assert "run-r-1" not in cluster.secrets


async def test_the_queue_holds_runs_without_a_claim_and_admits_in_arrival_order() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(3)
    executor = _executor(cluster, max_active=1)
    first = await executor.start(_spec("r-1"))
    second = await executor.start(_spec("r-2"))
    third = await executor.start(_spec("r-3"))
    assert list(cluster.claims) == ["run-r-1"], "beyond the cap: no claim, so no pod and no image pull"

    waiting = await executor.status(third)
    assert waiting.state == "pending" and "waiting for a slot" in waiting.message
    assert list(cluster.claims) == ["run-r-1"], "the third does not jump the second"

    cluster.reconcile()
    await executor.status(first)
    cluster.finish("r-1")
    await executor.status(third)
    assert sorted(cluster.claims) == ["run-r-1"], "still not the third's turn"
    admitted = await executor.status(second)
    assert admitted.state == "pending" and not admitted.message
    assert sorted(cluster.claims) == ["run-r-1", "run-r-2"]


async def _asked(cluster: FakeSandboxCluster, executor: AgentSandboxExecutor) -> ExecRef:
    """A run whose agent asked a question: pushed, then its runner exited after posting."""
    ref = await executor.start(_spec("r-1", token="first"))
    cluster.reconcile()
    await executor.status(ref)
    cluster.finish("r-1")
    return ref


async def test_suspend_keeps_the_sandbox_and_its_volume_without_a_pod() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await _asked(cluster, executor)
    sandbox = cluster.sandbox_of("r-1")
    assert sandbox is not None
    sandbox.volume["work.md"] = "half done"
    until = datetime(2026, 10, 14, 12, 0, tzinfo=UTC)

    assert await executor.suspend(ref, until) is True
    assert sandbox.pod is None and sandbox.name in cluster.sandboxes, "the pod goes, the sandbox stays"
    lifecycle = cluster.claims["run-r-1"]["spec"]["lifecycle"]
    assert lifecycle["shutdownTime"] == "2026-10-14T12:00:00Z", "the bound is the controller's to hold"
    assert "ttlSecondsAfterFinished" not in lifecycle, "the finished-pod clock would delete it in an hour"
    status = await executor.status(ref)
    assert status.state == "pending" and "suspended" in status.message
    assert (
        _crds().problems(
            {k: v for k, v in cluster.claims["run-r-1"].items() if k != "status"}
            | {"metadata": {"name": "run-r-1", "namespace": "tranibor"}}
        )
        == []
    )


async def test_resume_gives_the_same_run_a_new_pod_on_the_same_volume_with_a_fresh_token() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await _asked(cluster, executor)
    sandbox = cluster.sandbox_of("r-1")
    assert sandbox is not None
    sandbox.volume["work.md"] = "half done"
    await executor.suspend(ref, datetime(2026, 10, 14, tzinfo=UTC))

    assert await executor.resume(ref, "second", datetime(2026, 10, 14, 1, tzinfo=UTC)) is True
    cluster.reconcile()
    assert (await executor.status(ref)).state == "running"
    assert cluster.sandbox_of("r-1") is sandbox and sandbox.volume == {"work.md": "half done"}
    first_pod, second_pod = sandbox.pods
    assert [a["run_token"] for a in first_pod.assignments] == ["first"]
    assert [(a["run_id"], a["run_token"]) for a in second_pod.assignments] == [("r-1", "second")]
    assert cluster.claims["run-r-1"]["spec"]["lifecycle"]["ttlSecondsAfterFinished"] == executor.ttl_seconds


async def test_past_the_bound_there_is_nothing_to_resume() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await _asked(cluster, executor)
    await executor.suspend(ref, datetime(2026, 10, 14, tzinfo=UTC))
    sandbox = cluster.sandbox_of("r-1")
    assert sandbox is not None
    cluster.expire("r-1")  # the claim's shutdownTime passed: the controller deleted everything
    assert sandbox.name in cluster.deleted and "run-r-1" not in cluster.secrets
    assert await executor.resume(ref, "second", datetime(2026, 10, 14, 1, tzinfo=UTC)) is False


async def _suspended(cluster: FakeSandboxCluster, executor: AgentSandboxExecutor, run_id: str) -> ExecRef:
    """A run admitted, pushed, whose agent asked a question: its sandbox is suspended, no pod."""
    ref = await executor.start(_spec(run_id, token="first"))
    cluster.reconcile()
    assert (await executor.status(ref)).state == "running"
    cluster.finish(run_id)
    assert await executor.suspend(ref, datetime(2026, 12, 18, tzinfo=UTC)) is True
    assert cluster.pod_of(run_id) is None
    return ref


async def test_suspended_sandboxes_take_no_slot() -> None:
    """#3298: three runs waiting for answers held the three slots of a production instance for
    4 h 30, and six runs queued behind them beside idle warm sandboxes. The cap is about pods."""
    cluster = FakeSandboxCluster()
    cluster.warm(4)
    executor = _executor(cluster, max_active=2)
    await _suspended(cluster, executor, "r-1")
    await _suspended(cluster, executor, "r-2")

    await executor.start(_spec("r-3"))
    assert "run-r-3" in cluster.claims, "two suspended sandboxes, no pod: the next run is not queued"
    cluster.reconcile()
    assert (await executor.status(_ref("r-3"))).state == "running"


async def test_a_queued_run_is_admitted_once_the_running_one_is_suspended() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(3)
    executor = _executor(cluster, max_active=1)
    first = await executor.start(_spec("r-1", token="first"))
    cluster.reconcile()
    await executor.status(first)
    second = await executor.start(_spec("r-2"))
    waiting = await executor.status(second)
    assert waiting.state == "pending"
    assert waiting.message == "waiting for a slot (1 of 1 runner slots taken in the namespace)"

    cluster.finish("r-1")
    await executor.suspend(first, datetime(2026, 12, 18, tzinfo=UTC))
    admitted = await executor.status(second)
    assert admitted.state == "pending" and not admitted.message
    assert "run-r-2" in cluster.claims

    third = await executor.start(_spec("r-3"))
    fourth = await executor.start(_spec("r-4"))
    said = (await executor.status(fourth)).message
    assert said == (
        "waiting for a slot (1 of 1 runner slots taken in the namespace; 1 queued before it; "
        "1 suspended, waiting for an answer, take none)"
    ), "the waiting run says why it waits"
    assert "run-r-3" not in cluster.claims and third.name == "run-r-3"


async def test_a_resumed_sandbox_gets_its_pod_back_even_when_every_slot_is_taken() -> None:
    """The person answered: the run does not wait behind the queue. The soft cap is exceeded until
    a run ends, and the queue admits nothing more until the pods are back under it."""
    cluster = FakeSandboxCluster()
    cluster.warm(3)
    executor = _executor(cluster, max_active=1)
    asked = await _suspended(cluster, executor, "r-1")
    other = await executor.start(_spec("r-2"))
    cluster.reconcile()
    assert (await executor.status(other)).state == "running", "the freed slot went to the next run"
    later = await executor.start(_spec("r-3"))
    assert "run-r-3" not in cluster.claims

    assert await executor.resume(asked, "second", datetime(2026, 12, 18, 1, tzinfo=UTC)) is True
    cluster.reconcile()
    assert (await executor.status(asked)).state == "running", "answered: back at once, not queued"
    assert [a["run_token"] for a in cluster.sandbox_of("r-1").pods[-1].assignments] == ["second"]  # type: ignore[union-attr]
    assert "2 of 1 runner slots taken" in (await executor.status(later)).message

    cluster.finish("r-2")
    assert "1 of 1 runner slots taken" in (await executor.status(later)).message, "still over the cap"
    cluster.finish("r-1")
    admitted = await executor.status(later)
    assert admitted.state == "pending" and not admitted.message
    assert "run-r-3" in cluster.claims


async def test_logs_are_the_runner_pod_log() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    pod = cluster.pod_of("r-1")
    assert pod is not None
    pod.log.extend(["runner: started", "runner: result posted"])
    lines = [line async for line in executor.logs(ref)]
    assert lines[0].startswith("choregos-assignment-key: "), "the public key, printed at boot"
    assert lines[1:] == ["runner: started", "runner: result posted"]
    assert [line async for line in executor.logs(_ref("absent"))] == []


async def test_every_pod_log_read_names_the_runner_container() -> None:
    """ADR 0146: with the agent in a container of its own the pod has two, and the API server
    refuses a log request that does not choose (the assignment key would never be read)."""
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    asked: list[tuple[str, dict[str, Any]]] = []
    real = cluster.request

    async def recording(method: str, path: str, **kwargs: Any) -> Any:
        if path.endswith("/log"):
            asked.append((path, kwargs.get("params") or {}))
        return await real(method, path, **kwargs)

    cluster.request = recording  # type: ignore[method-assign]
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    await executor.status(ref)  # reads the key for the assignment
    _ = [line async for line in executor.logs(ref)]

    assert len(asked) >= 2, asked
    assert all(params == {"container": "runner"} for _, params in asked), asked


async def test_the_bytes_on_the_wire_never_contain_the_token_or_a_secret() -> None:
    """Sealed to the pod's key (ADR 0053): an eavesdropper on the pod network reads the run id."""
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    cluster.secrets["git-credentials"] = {
        "metadata": {"name": "git-credentials"},
        "data": {"GIT_TOKEN": base64.b64encode(b"ghp_secretvalue").decode()},
    }
    executor = _executor(cluster, env_from_secrets=["git-credentials"])
    ref = await executor.start(_spec("r-1", token="secret-r1"))
    cluster.reconcile()
    assert (await executor.status(ref)).state == "running"
    pod = cluster.pod_of("r-1")
    assert pod is not None and pod.wire, "something was pushed"
    for body in pod.wire:
        for clear in (b"secret-r1", b"ghp_secretvalue", b"proxy:3128", base64.b64encode(b"secret-r1")):
            assert clear not in body, f"{clear!r} crossed the pod network in clear"
    assert pod.assignments[0]["run_token"] == "secret-r1", "and the pod, only it, opened it"
    assert pod.private is None, "its key is dropped once used"


async def test_a_pod_that_never_printed_a_key_gets_nothing() -> None:
    cluster = FakeSandboxCluster()
    cluster.publish_keys = False
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1", token="secret-r1"))
    cluster.reconcile()
    for _ in range(3):
        assert (await executor.status(ref)).state == "pending"
    pod = cluster.pod_of("r-1")
    assert pod is not None and pod.wire == [] and pod.assignments == []
    assert "assigned-at" not in str(cluster.claims["run-r-1"])


async def test_a_failed_pod_says_why() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    await executor.status(ref)
    cluster.finish("r-1", exit_code=3)
    status = await executor.status(ref)
    assert status.state == "failed" and status.exit_code == 3
    assert "runner exited with 3" in status.message


async def _running(cluster: FakeSandboxCluster) -> tuple[AgentSandboxExecutor, ExecRef]:
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    assert (await executor.status(ref)).state == "running"
    return executor, ref


async def test_a_pod_that_vanished_is_not_said_to_be_running() -> None:
    cluster = FakeSandboxCluster()
    executor, ref = await _running(cluster)
    cluster.lose_node("r-1")
    status = await executor.status(ref)
    assert status.state == "unknown" and status.reason == NODE_LOST and "gone" in status.message


async def test_a_new_pod_under_the_same_name_is_not_the_run_s() -> None:
    cluster = FakeSandboxCluster()
    executor, ref = await _running(cluster)
    cluster.lose_node("r-1")
    cluster.reconcile()  # the operator's new pod, ready and waiting for an assignment
    status = await executor.status(ref)
    assert status.reason == NODE_LOST and "replaced" in status.message
    pod = cluster.pod_of("r-1")
    assert pod is not None and pod.assignments == [], "the run is not pushed to it"


async def test_an_evicted_pod_is_a_lost_one() -> None:
    cluster = FakeSandboxCluster()
    executor, ref = await _running(cluster)
    pod = cluster.pod_of("r-1")
    assert pod is not None
    pod.disrupted = "DeletionByTaintManager"
    assert (await executor.status(ref)).reason == NODE_LOST
    pod.disrupted = "TerminationByKubelet"  # may be the agent's own disk use: the pod's end decides
    assert (await executor.status(ref)).state == "running"


async def test_a_pod_the_api_refuses_to_show_concludes_nothing() -> None:
    cluster = FakeSandboxCluster()
    executor, ref = await _running(cluster)
    cluster.refuse[("GET", f"/pods/{cluster.sandbox_of('r-1').name}")] = 503  # type: ignore[union-attr]
    assert (await executor.status(ref)).state == "running"


async def test_deployment_wide_secrets_reach_the_run_not_the_warm_pod() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    cluster.secrets["git-credentials"] = {
        "metadata": {"name": "git-credentials"},
        "data": {"GIT_TOKEN": base64.b64encode(b"ghp_x").decode()},
    }
    executor = _executor(cluster, env_from_secrets=["git-credentials"])
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    await executor.status(ref)
    pod = cluster.pod_of("r-1")
    assert pod is not None and pod.assignments[0]["env"]["GIT_TOKEN"] == "ghp_x"


async def test_cancel_deletes_claim_sandbox_and_secret() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster, max_active=1)
    running = await executor.start(_spec("r-1"))
    queued = await executor.start(_spec("r-2"))
    cluster.reconcile()
    await executor.cancel(running)
    await executor.cancel(queued)
    assert cluster.claims == {} and cluster.secrets == {} and cluster.sandboxes == {}


async def test_what_the_executor_writes_fits_the_pinned_crds() -> None:
    cluster = FakeSandboxCluster()
    await _executor(cluster).start(_spec("r-1"))
    claim = cluster.claims["run-r-1"]
    written = {k: v for k, v in claim.items() if k != "status"}
    written["metadata"] = {
        k: v for k, v in claim["metadata"].items() if k not in {"uid", "creationTimestamp"}
    }
    assert _crds().problems(written) == []


def test_the_executor_speaks_the_pinned_release() -> None:
    from tranibor_adapters.executor import agent_sandbox

    pinned = _crds().pinned()
    assert pinned["release"] == agent_sandbox.AGENT_SANDBOX_RELEASE
    kinds = pinned["kinds"]
    assert f"/apis/{kinds['Sandbox']['group']}/{kinds['Sandbox']['version']}" == agent_sandbox.SANDBOX_API
    claim = kinds["SandboxClaim"]
    assert f"/apis/{claim['group']}/{claim['version']}" == agent_sandbox.EXTENSIONS_API


#: The REST verb → the RBAC verb it needs. A `GET` on a collection needs `list`.
_RBAC = {"POST": "create", "PUT": "update", "PATCH": "patch", "DELETE": "delete"}


def _granted() -> dict[str, set[str]]:
    import yaml

    role = ROOT / "charts/tranibor/charts/orchestrator/templates/rbac-jobs.yaml"
    text = role.read_text(encoding="utf-8")
    start = text.index("rules:")
    lines = text[start : text.index("---", start)].splitlines()
    block = "\n".join(line for line in lines if not line.strip().startswith("{{"))
    granted: dict[str, set[str]] = {}
    for rule in yaml.safe_load(block)["rules"]:
        for resource in rule["resources"]:
            granted.setdefault(resource, set()).update(rule["verbs"])
    return granted


async def test_the_role_grants_every_verb_the_executor_uses() -> None:
    """Twice a missing verb killed tickets with a 403 (`test_rbac_du_job`). Here the calls are
    not read in the source: the executor is driven through whole runs, queue, renew, logs and
    cancel included, and every call it made is checked against the chart's Role."""
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster, max_active=1)
    first = await executor.start(_spec("r-1"))
    second = await executor.start(_spec("r-2"))
    await executor.renew(second, "fresh")
    cluster.reconcile()
    await executor.status(first)
    _ = [line async for line in executor.logs(first)]
    cluster.finish("r-1", exit_code=2)
    await executor.status(first)
    await executor.status(second)
    await executor.cancel(first)
    await executor.cancel(second)

    used: set[tuple[str, str]] = set()
    for method, path in cluster.calls:
        parts = path.strip("/").split("/")
        at = parts.index("namespaces") + 2
        resource = "pods/log" if parts[-1] == "log" else parts[at]
        verb = _RBAC.get(method) or ("get" if len(parts) > at + 1 else "list")
        used.add((resource, verb))
    assert {r for r, _ in used} >= {"sandboxclaims", "sandboxes", "secrets", "pods", "pods/log"}, used
    granted = _granted()
    missing = sorted((r, v) for r, v in used if v not in granted.get(r, set()))
    assert missing == [], f"the executor does {missing}; the Role does not grant it: a 403 kills the ticket"


async def test_a_run_with_an_image_the_pool_was_not_made_from_is_refused() -> None:
    """A job naming its own image must not silently run in the pool's image (ADR 0056)."""
    cluster = FakeSandboxCluster()
    pool = "harbor.example/choregos-runner:0.17.12"
    executor = _executor(cluster, pool_image=pool)
    with pytest.raises(ConfigurationError, match="image"):
        await executor.start(
            _spec("r-1").model_copy(update={"runner_image": "harbor.example/jobs/etl@sha256:abc"})
        )
    assert cluster.claims == {} and cluster.secrets == {}
    await executor.start(_spec("r-2"))  # the pool's own image: honoured
    assert "run-r-2" in cluster.claims


def test_the_factory_reads_the_pool_image_from_the_runner_image_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_adapters import build

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_RUNNER_IMAGE", "harbor.example/choregos-runner:0.17.12")
    executor = build(
        "runtime",
        "agent_sandbox",
        {"kubernetes": {"base_url": "https://k8s.test", "token": "t", "verify": False}},
    )
    assert executor.pool_image == "harbor.example/choregos-runner:0.17.12"


async def test_a_finished_sandbox_gives_its_volume_back_in_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    """An hour per finished stage filled the dev tenant's PVC quota after one ticket (2026-10-15):
    the claim's clock is short by default, and the deployment sets it."""
    from tranibor_adapters.registry import build

    kubernetes = {"kubernetes": {"token": "t", "verify": False}}
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)  # the real executor, not its fake
    monkeypatch.delenv("TRANIBOR_SANDBOX_TTL_SECONDS", raising=False)
    assert build("runtime", "agent_sandbox", kubernetes).ttl_seconds <= 600
    monkeypatch.setenv("TRANIBOR_SANDBOX_TTL_SECONDS", "120")
    executor = build("runtime", "agent_sandbox", kubernetes)
    assert executor.ttl_seconds == 120

    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster, ttl_seconds=120)
    await executor.start(_spec("r-1"))
    assert cluster.claims["run-r-1"]["spec"]["lifecycle"]["ttlSecondsAfterFinished"] == 120


# ───────────────────── the window's names, gone in 0.34.0 (ADR 0226, R9b) ─────────────────────


async def test_the_queue_and_the_assignment_are_written_under_the_new_names_alone() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(2)
    executor = _executor(cluster, max_active=1)
    first = await executor.start(_spec("r-1"))
    await executor.start(_spec("r-2"))
    waiting = cluster.secrets["run-r-2"]["metadata"]["labels"]
    assert waiting["tranibor/queued"] == "true" and "choregos/queued" not in waiting
    cluster.reconcile()
    await executor.status(first)
    stamps = cluster.claims["run-r-1"]["metadata"]["annotations"]
    assert stamps["tranibor/assigned-at"] and "choregos/assigned-at" not in stamps
    owned = cluster.secrets["run-r-1"]["metadata"]["labels"]
    assert owned["tranibor/queued"] == "false" and "choregos/queued" not in owned


async def test_a_run_queued_by_the_previous_release_is_read_by_its_new_label() -> None:
    """0.33.x wrote both keys and read the former first. Since 0.34.0 the former one is not read: a value left
    under it alone says nothing, and taking a run off the queue deletes it, so a worker of 0.33.x still
    running during the rolling upgrade does not read the run as queued any more."""
    cluster = FakeSandboxCluster()
    cluster.warm(2)
    executor = _executor(cluster, max_active=1)
    first = await executor.start(_spec("r-1"))
    second = await executor.start(_spec("r-2"))
    labels = cluster.secrets["run-r-2"]["metadata"]["labels"]
    labels["choregos/queued"] = "true"  # as 0.33.x wrote it, beside the new key
    assert (await executor.status(second)).state == "pending"
    cluster.reconcile()
    await executor.status(first)
    cluster.finish("r-1")
    await executor.status(first)
    await executor.status(second)
    assert "run-r-2" in cluster.claims, "admitted once the slot is free"
    owned = cluster.secrets["run-r-2"]["metadata"]["labels"]
    assert owned["tranibor/queued"] == "false" and "choregos/queued" not in owned


async def test_a_former_queued_label_alone_does_not_queue_a_run() -> None:
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    del cluster.claims["run-r-1"]
    labels = cluster.secrets["run-r-1"]["metadata"]["labels"]
    del labels["tranibor/queued"]
    labels["choregos/queued"] = "true"
    assert (await executor.status(ref)).state == "unknown", "the former key is not read any more"


async def test_an_assignment_stamped_under_the_former_key_alone_is_not_read() -> None:
    """The stamp is read under `tranibor/assigned-at` only; the push itself is held once by the sandbox."""
    cluster = FakeSandboxCluster()
    cluster.warm(1)
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    await executor.status(ref)
    annotations = cluster.claims["run-r-1"]["metadata"]["annotations"]
    annotations["choregos/assigned-at"] = annotations.pop("tranibor/assigned-at")
    await executor.status(ref)
    stamps = cluster.claims["run-r-1"]["metadata"]["annotations"]
    assert "tranibor/assigned-at" in stamps and "choregos/assigned-at" not in stamps


@pytest.mark.parametrize(
    ("configured", "deployment", "pool"),
    [
        (None, None, "tranibor-runner"),
        ("", "", "tranibor-runner"),
        (None, "house-pool", "house-pool"),
        ("mine", "house-pool", "mine"),
    ],
)
def test_the_warm_pool_is_tranibor_runner_unless_one_is_chosen(
    configured: str | None, deployment: str | None, pool: str
) -> None:
    from tranibor_adapters.executor.agent_sandbox import warm_pool_of

    assert warm_pool_of(configured, deployment) == pool


@pytest.mark.parametrize("deployment", [None, "house-pool"])
def test_a_connector_that_names_the_former_pool_is_refused_with_the_new_name(deployment: str | None) -> None:
    """The former pool is no longer rendered (0.34.0): a claim made from it would never bind."""
    from tranibor_adapters.errors import ConfigurationError
    from tranibor_adapters.executor.agent_sandbox import warm_pool_of

    with pytest.raises(ConfigurationError, match="`tranibor-runner`"):
        warm_pool_of("choregos-runner", deployment)


def test_the_factory_and_the_form_default_to_the_new_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_adapters.registry import build
    from tranibor_adapters.specs import _SHIPPED_SPECS

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.delenv("TRANIBOR_SANDBOX_WARM_POOL", raising=False)
    kube = {"kubernetes": {"base_url": "https://k8s.test", "token": "t", "verify": False}}
    executor = build("runtime", "agent_sandbox", kube)
    assert executor.warm_pool == "tranibor-runner"
    schema = _SHIPPED_SPECS[("runtime", "agent_sandbox")].config_schema
    assert schema["properties"]["warm_pool"]["default"] == "tranibor-runner"


async def test_a_run_is_admitted_when_its_claim_is_made_not_when_it_was_queued() -> None:
    """ADR 0326: the claim is the run's slot. A run queued beyond the cap says no admission; once its claim
    exists, every status says when the claim was made, whatever its sandbox does since."""
    cluster = FakeSandboxCluster()
    cluster.warm(2)
    executor = _executor(cluster, max_active=1)
    first = await executor.start(_spec("r-1"))
    second = await executor.start(_spec("r-2"))
    cluster.reconcile()

    running = await executor.status(first)
    made = cluster.claims["run-r-1"]["metadata"]["creationTimestamp"]
    assert running.admitted_at == datetime.fromisoformat(made.replace("Z", "+00:00"))
    assert (await executor.status(second)).admitted_at is None, "waiting for a slot: not admitted"

    cluster.finish("r-1")
    admitted = await executor.status(second)  # the poll that makes its claim says so at once
    assert admitted.state == "pending" and "run-r-2" in cluster.claims
    assert admitted.admitted_at is not None
    later = cluster.claims["run-r-2"]["metadata"]["creationTimestamp"]
    claimed = await executor.status(second)
    assert claimed.admitted_at == datetime.fromisoformat(later.replace("Z", "+00:00"))
    assert claimed.admitted_at > running.admitted_at


# ───────────────── an admitted run that cannot start says why (2026-12-18) ─────────────────

QUOTA = (
    'pods "tranibor-runner-0001" is forbidden: exceeded quota: tranibor-quota, requested: '
    "limits.cpu=3, used: limits.cpu=94, limited: limits.cpu=96"
)


async def _admitted_cold(cluster: FakeSandboxCluster) -> tuple[AgentSandboxExecutor, ExecRef]:
    """A run admitted with an empty warm pool: its sandbox is made from the template, now."""
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.reconcile()
    return executor, ref


async def test_a_sandbox_the_quota_refuses_says_which_resource() -> None:
    """The namespace's quota refused the pod: the controller wrote it into the sandbox's `Ready`, and the run
    said "pending" and nothing else. In prod on 2026-12-18 a quota a tenth of a CPU short held sandboxes
    without a pod, and nobody could tell from the run."""
    cluster = FakeSandboxCluster()
    cluster.quota_refusal = QUOTA
    executor, ref = await _admitted_cold(cluster)
    status = await executor.status(ref)
    assert status.state == "pending"
    assert status.reason == WAITING_CAPACITY
    assert status.message == (
        "waiting for capacity: exceeded quota limits.cpu (requested 3, used 94, limited 96)"
    )


async def test_a_pod_no_node_takes_says_so() -> None:
    cluster = FakeSandboxCluster()
    cluster.unschedulable = (
        "0/3 nodes are available: 3 Insufficient cpu. preemption: 0/3 nodes are available: "
        "3 No preemption victims found for incoming pod."
    )
    executor, ref = await _admitted_cold(cluster)
    status = await executor.status(ref)
    assert (status.state, status.reason) == ("pending", WAITING_CAPACITY)
    assert status.message == "waiting for capacity: no node fits the sandbox (3 Insufficient cpu)"


async def test_a_workspace_volume_not_bound_says_so() -> None:
    cluster = FakeSandboxCluster()
    cluster.unschedulable = (
        "0/3 nodes are available: pod has unbound immediate PersistentVolumeClaims. preemption: "
        "0/3 nodes are available: 3 Preemption is not helpful for scheduling."
    )
    executor, ref = await _admitted_cold(cluster)
    status = await executor.status(ref)
    assert status.message == "waiting for capacity: the workspace volume is not bound yet"


async def test_a_sandbox_still_starting_is_not_read_further_in_its_first_minute() -> None:
    """A cold start binds a volume and pulls an image in well under a minute: until then the status reads
    nothing more than it did, and says nothing."""
    cluster = FakeSandboxCluster()
    cluster.unschedulable = "0/3 nodes are available: 3 Insufficient cpu."
    executor = _executor(cluster)
    ref = await executor.start(_spec("r-1"))
    cluster.claims["run-r-1"]["metadata"]["creationTimestamp"] = utcnow().isoformat()
    cluster.reconcile()
    cluster.calls.clear()
    status = await executor.status(ref)
    assert (status.state, status.message, status.reason) == ("pending", "", None)
    assert not [path for _, path in cluster.calls if "/pods/" in path], "no pod read before a minute"


# ───────────────── two runs never share a name (ADR TRANIBOR-14) ─────────────────

WORK_ITEM = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
LONG_STEP = f"{WORK_ITEM}-t-check-corrected-spec"


def _mutations(cluster: FakeSandboxCluster) -> list[tuple[str, str]]:
    return [(m, p) for m, p in cluster.calls if m in ("POST", "PUT", "PATCH")]


async def test_two_attempts_of_a_step_with_a_long_name_get_two_claims() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    refs = [await executor.start(_spec(f"{LONG_STEP}-{attempt}")) for attempt in (1, 2)]
    assert refs[0].name != refs[1].name
    assert sorted(cluster.claims) == sorted(ref.name for ref in refs)
    assert sorted(cluster.secrets) == sorted(ref.name for ref in refs)
    for ref in refs:
        assert len(ref.name) <= 63 and ref.name.startswith(f"run-{WORK_ITEM}-")


async def test_a_replayed_start_of_a_digest_name_creates_nothing_more() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    first = await executor.start(_spec(f"{LONG_STEP}-1"))
    cluster.calls.clear()
    second = await executor.start(_spec(f"{LONG_STEP}-1"))
    assert second.name == first.name and len(cluster.claims) == 1 and len(cluster.secrets) == 1
    assert not [c for c in cluster.calls if c[0] in ("POST", "PUT")]


def _foreign(
    cluster: FakeSandboxCluster, kind: str, name: str, run_id: str | None, queued: str = "false"
) -> None:
    labels = {"tranibor/run-id": run_id} if run_id is not None else {}
    obj = {"metadata": {"name": name, "namespace": "tranibor", "uid": "u-1", "labels": labels}}
    if kind == "claim":
        cluster.claims[name] = obj
    else:
        obj["metadata"]["labels"]["tranibor/queued"] = queued
        cluster.secrets[name] = obj


@pytest.mark.parametrize("kind", ["claim", "secret"])
@pytest.mark.parametrize("queued", ["false", "true"])
async def test_an_object_of_another_run_is_refused_not_adopted(kind: str, queued: str) -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    name = executor._name("r-1")
    _foreign(cluster, kind, name, "r-other", queued)
    with pytest.raises(ConfigurationError, match="r-other") as error:
        await executor.start(_spec("r-1"))
    assert "r-1" in str(error.value) and name in str(error.value)
    assert _mutations(cluster) == []


async def test_a_secret_of_another_run_is_refused_even_beside_a_claim_of_this_one() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    name = executor._name("r-1")
    _foreign(cluster, "claim", name, "r-1")
    _foreign(cluster, "secret", name, "r-other")
    with pytest.raises(ConfigurationError, match="r-other"):
        await executor.start(_spec("r-1"))
    assert _mutations(cluster) == []


async def test_an_object_of_this_run_or_without_a_label_is_adopted() -> None:
    odd = "a" * 20 + "!x-1"  # a label value changes it
    for run_id, label in [("r-1", "r-1"), ("r-1", None), (odd, label_value(odd))]:
        cluster = FakeSandboxCluster()
        executor = _executor(cluster)
        name = executor._name(run_id)
        _foreign(cluster, "claim", name, label)
        _foreign(cluster, "secret", name, run_id if label is not None else None)
        ref = await executor.start(_spec(run_id))
        assert ref.name == name and len(cluster.claims) == 1


async def test_a_run_in_flight_keeps_the_name_it_was_given() -> None:
    cluster = FakeSandboxCluster()
    executor = _executor(cluster)
    old = f"run-{LONG_STEP}"  # what 0.34.11 stored for attempt 1 of a 22-character step
    run_id = f"{LONG_STEP}-1"
    ref = ExecRef(kind=ExecutorKind.AGENT_SANDBOX, name=old, namespace="tranibor", run_id=run_id)
    cluster.claims[old] = {"metadata": {"name": old, "uid": "u-1"}}
    await executor.status(ref)
    await executor.cancel(ref)
    assert all(old in path for method, path in cluster.calls if "sandboxclaims" in path)
    assert not [1 for method, path in cluster.calls if method == "POST"]
    assert old not in cluster.claims
