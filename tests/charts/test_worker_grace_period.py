# SPDX-License-Identifier: Apache-2.0
"""Every worker pod lives longer than the drain its process gives its activities."""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest
import yaml
from tranibor_orchestrator.config import OrchestratorSettings

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"


@pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")
def test_a_worker_pod_outlives_its_drain() -> None:
    rendered = subprocess.run(
        ["helm", "template", "c", str(CHART)], capture_output=True, text=True, check=True
    )
    workers = [
        doc
        for doc in yaml.safe_load_all(rendered.stdout)
        if doc
        and doc.get("kind") == "Deployment"
        and doc["metadata"]["name"].startswith("tranibor-orchestrator-")
    ]
    assert workers
    drain = OrchestratorSettings.model_fields["worker_graceful_shutdown_s"].default
    for worker in workers:
        assert worker["spec"]["template"]["spec"]["terminationGracePeriodSeconds"] >= drain + 15
