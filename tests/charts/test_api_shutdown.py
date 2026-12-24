# SPDX-License-Identifier: Apache-2.0
"""An API pod told to stop has the time to let the running discussion answers finish: the chart gives the
process its wait, delays the signal until the Service stopped sending, and sizes the grace period for both."""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


def _render(*values: str) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "tranibor", str(CHART), "--api-versions", "agents.x-k8s.io/v1alpha1"]
    command += ["--set", "tranibor-orchestrator.runner.skipOperatorCheck=true"]
    for value in values:
        command += ["--set", value]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _api_pod(*values: str) -> dict[str, Any]:
    rendered = _render(*values)
    assert rendered.returncode == 0, rendered.stderr
    for document in yaml.safe_load_all(rendered.stdout):
        if document and document["kind"] == "Deployment" and document["metadata"]["name"] == "tranibor-api":
            return dict(document["spec"]["template"]["spec"])
    raise AssertionError("no API deployment")


def _wait_of(pod: dict[str, Any]) -> int:
    env = {e["name"]: e.get("value") for e in pod["containers"][0]["env"]}
    return int(env["TRANIBOR_TURN_DRAIN_S"])


def test_the_grace_period_covers_the_delay_the_wait_and_the_settlement() -> None:
    pod = _api_pod()
    delay = int(pod["containers"][0]["lifecycle"]["preStop"]["exec"]["command"][1])
    assert (delay, _wait_of(pod), pod["terminationGracePeriodSeconds"]) == (5, 300, 360)


def test_a_grace_period_too_short_for_the_wait_is_refused() -> None:
    refused = _render("tranibor-api.shutdown.turnDrainSeconds=600")
    assert refused.returncode != 0 and "at least 650" in refused.stderr
    pod = _api_pod(
        "tranibor-api.shutdown.turnDrainSeconds=600",
        "tranibor-api.shutdown.terminationGracePeriodSeconds=660",
    )
    assert _wait_of(pod) == 600 and pod["terminationGracePeriodSeconds"] == 660
