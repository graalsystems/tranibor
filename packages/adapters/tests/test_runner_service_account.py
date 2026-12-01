"""ADR 0226 (R9b): a runner's pod runs as `tranibor-runner`, and only as it, since 0.32.0.

For the window (0.30.x and 0.31.x) the `k8s_job` and `tekton` executors asked the namespace whether it had
the new account and fell back on the former one when it did not. That lookup is gone: the executor names
`tranibor-runner` (or the account the deployment configured) without asking, in `k8s_job` and `tekton`
alike, and never names the former account.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.executor.tekton import (
    CORE_API,
    RUNNER_SERVICE_ACCOUNT,
    TEKTON_API,
    KubernetesClient,
    TektonExecutor,
)
from tranibor_core.domain import StageJobSpec

from ._transport import Wire

NS = "proj-billing-runners"


def _spec() -> StageJobSpec:
    return StageJobSpec(
        run_id="r-1",
        project_slug="billing",
        namespace=NS,
        runner_image="registry.example/tranibor-runner:0.30.0",
        api_url="http://tranibor-api:8000",
        run_token="token",
    )


def _client(wire: Wire) -> KubernetesClient:
    return KubernetesClient("https://k8s.test", token="sa", client=wire.client())


def _asked_for_an_account(wire: Wire) -> bool:
    return any("/serviceaccounts" in r.url.path for r in wire.requests)


@pytest.mark.parametrize(
    ("configured", "expected"), [(None, RUNNER_SERVICE_ACCOUNT), ("house-runner", "house-runner")]
)
async def test_a_job_runs_as_the_runners_account_without_asking_the_namespace(
    configured: str | None, expected: str
) -> None:
    jobs = f"/apis/batch/v1/namespaces/{NS}/jobs"
    routes: dict[tuple[str, str], Any] = {
        ("POST", f"{CORE_API}/namespaces/{NS}/secrets"): (201, {}),
        ("POST", jobs): (201, {"metadata": {"uid": "u-1"}}),
    }
    wire = Wire(routes)
    await KubernetesJobExecutor(client=_client(wire), service_account=configured).start(_spec())
    job = next(r for r in wire.requests if r.method == "POST" and r.url.path == jobs)
    pod = json.loads(job.content)["spec"]["template"]["spec"]
    assert pod["serviceAccountName"] == expected
    assert pod["automountServiceAccountToken"] is False
    assert not _asked_for_an_account(wire), "the namespace is no longer asked which account it has"


@pytest.mark.parametrize(
    ("configured", "expected"), [(None, RUNNER_SERVICE_ACCOUNT), ("house-runner", "house-runner")]
)
async def test_a_pipeline_run_runs_as_the_runners_account_without_asking_the_namespace(
    configured: str | None, expected: str
) -> None:
    routes: dict[tuple[str, str], Any] = {
        ("POST", f"{CORE_API}/namespaces/{NS}/secrets"): (201, {}),
        ("POST", f"{TEKTON_API}/namespaces/{NS}/pipelineruns"): (201, {}),
    }
    wire = Wire(routes)
    await TektonExecutor(_client(wire), service_account=configured).start(_spec())
    assert wire.body(-1)["spec"]["taskRunTemplate"]["serviceAccountName"] == expected
    assert not _asked_for_an_account(wire), "the namespace is no longer asked which account it has"


def test_the_former_account_is_named_nowhere_in_the_executors() -> None:
    from pathlib import Path

    import tranibor_adapters.executor as executor

    folder = Path(executor.__file__).parent
    for name in ("k8s_job.py", "tekton.py"):
        assert "choregos-runner" not in (folder / name).read_text(encoding="utf-8"), name
