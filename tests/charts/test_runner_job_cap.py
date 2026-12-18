"""The `job` steps' own cap in the chart (S101-02, ADR 0332): `runner.maxActiveJobs`, beside `maxActive`.

Every worker is told `TRANIBOR_RUNNER_MAX_ACTIVE_JOBS`, which the executors read where they are built
(`packages/adapters/tests/test_admission_order.py`): 0 by default, no ceiling, so a deployment that says
nothing keeps its agents' cap and its jobs no longer wait behind them. Each test renders the chart with
`helm template`. Not proved here: a cluster.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
JOBS = "TRANIBOR_RUNNER_MAX_ACTIVE_JOBS"
AGENTS = "TRANIBOR_RUNNER_MAX_ACTIVE"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _workers(*sets: str) -> dict[str, dict[str, Any]]:
    """Each worker's first container's environment, by name."""
    command = ["helm", "template", "tranibor", str(CHART)]
    for value in sets:
        command += ["--set", value]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr[-800:]
    found: dict[str, dict[str, Any]] = {}
    for doc in yaml.safe_load_all(rendered.stdout):
        name = (doc or {}).get("metadata", {}).get("name", "")
        if (doc or {}).get("kind") == "Deployment" and name.startswith("tranibor-orchestrator"):
            env = doc["spec"]["template"]["spec"]["containers"][0].get("env") or []
            found[name] = {item["name"]: item.get("value") for item in env}
    assert found, "no worker rendered"
    return found


def test_by_default_every_worker_is_told_no_ceiling_for_jobs() -> None:
    assert {(env[AGENTS], env[JOBS]) for env in _workers().values()} == {("0", "0")}


def test_the_value_reaches_every_worker_apart_from_the_agents_cap() -> None:
    workers = _workers("orchestrator.runner.maxActive=3", "orchestrator.runner.maxActiveJobs=2")
    assert {(env[AGENTS], env[JOBS]) for env in workers.values()} == {("3", "2")}


def test_one_projects_share_reaches_every_worker() -> None:
    """`runner.maxActivePerProject` (ADR 0333): 0 by default, no share."""
    share = "TRANIBOR_RUNNER_MAX_ACTIVE_PER_PROJECT"
    assert {env[share] for env in _workers().values()} == {"0"}
    workers = _workers("orchestrator.runner.maxActive=20", "orchestrator.runner.maxActivePerProject=8")
    assert {(env[AGENTS], env[share]) for env in workers.values()} == {("20", "8")}
