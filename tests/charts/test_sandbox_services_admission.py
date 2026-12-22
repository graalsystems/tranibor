"""A step's services pass the platform's admission rules, and the chart offers them (ADR 0312 §2).

The `k8s_job` pod with a PostgreSQL sidecar is judged by the same Python reading of the Kyverno rules the
chart's pods are (`tranibor-pod-security`'s `non-root`, `tranibor-image-tags`). It proves the rendered spec,
not a pod admitted by a real cluster.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
from typing import Any

import pytest
import yaml

from .test_pod_security import violations

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHART = ROOT / "charts" / "tranibor"
PROXY = "harbor.example/dockerhub/library/postgres"
BROWSER = "harbor.example/mcr/playwright"

needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _tag_rule() -> re.Pattern[str]:
    """The regular expression of `forbid-latest-tag`, read from the policy itself."""
    policy = (ROOT / "infra" / "policies" / "image-tags.yaml").read_text("utf-8")
    found = re.search(r"regex_match\('([^']+)'", policy)
    assert found is not None
    return re.compile(found.group(1))


def _job_pod() -> dict[str, Any]:
    from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
    from tranibor_core.domain import SandboxService, StageJobSpec
    from tranibor_core.egress_gate import EgressGate
    from tranibor_core.sandbox_services import offered

    browser, _ = offered(["playwright:1.66.1"], {"playwright": BROWSER})

    spec = StageJobSpec(
        run_id="r-1",
        project_slug="demo",
        namespace="proj-demo-runners",
        runner_image="registry.example/tranibor-runner:1.0",
        api_url="http://tranibor-api:8000",
        run_token="token",
        agent_isolation="container",
        services=[SandboxService(name="postgres", image=f"{PROXY}:16"), *browser],
    )
    executor = KubernetesJobExecutor(client=object(), egress_gate=EgressGate())  # type: ignore[arg-type]
    return dict(executor._job(spec, "run-r-1")["spec"]["template"]["spec"])


def test_the_pod_with_a_service_passes_the_non_root_rule() -> None:
    pod = _job_pod()
    names = {c["name"] for c in pod["initContainers"]}
    assert {"service-postgres", "service-playwright"} <= names
    assert violations(pod) == []


def test_the_services_image_is_not_refused_as_latest() -> None:
    rule = _tag_rule()
    images = [c["image"] for c in _job_pod()["initContainers"] if c["name"].startswith("service-")]
    assert images == [f"{PROXY}:16", f"{BROWSER}:v1.66.1-noble"]
    assert not any(rule.match(image) for image in images)
    assert rule.match(PROXY) and rule.match(f"{PROXY}:latest"), "the rule as read does refuse a moving image"


def _executor_env(*overrides: str) -> dict[str, str]:
    args = ["helm", "template", "tranibor", str(CHART), "--namespace", "tranibor"]
    for override in ("global.runner.executor=k8s_job", "global.rbac.jobRunner=true", *overrides):
        args += ["--set", override]
    rendered = subprocess.run(args, capture_output=True, text=True, check=True, timeout=120).stdout
    for doc in yaml.safe_load_all(rendered):
        if (
            doc
            and doc.get("kind") == "Deployment"
            and doc["metadata"]["name"].endswith("orchestrator-executor")
        ):
            (container,) = doc["spec"]["template"]["spec"]["containers"]
            return {e["name"]: e.get("value") for e in container["env"]}
    raise AssertionError("no executor worker rendered")


@needs_helm
def test_the_chart_offers_what_the_operator_names_and_nothing_by_default() -> None:
    assert "TRANIBOR_SANDBOX_SERVICE_IMAGES" not in _executor_env()
    env = _executor_env(f"tranibor-orchestrator.runner.sandboxServices.images.postgres={PROXY}")
    assert yaml.safe_load(env["TRANIBOR_SANDBOX_SERVICE_IMAGES"]) == {"postgres": PROXY}
    assert (env["TRANIBOR_SANDBOX_SERVICE_CPU"], env["TRANIBOR_SANDBOX_SERVICE_MEMORY"]) == ("500m", "512Mi")
