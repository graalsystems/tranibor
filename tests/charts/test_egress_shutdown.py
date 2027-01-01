# SPDX-License-Identifier: Apache-2.0
"""An egress proxy pod told to stop lets the open tunnels finish (ADR TRANIBOR-24): the chart gives the
process its bound, delays the signal until the Service stopped sending, probes readiness on `/readyz`, and
sizes the grace period for all of it, or refuses to render."""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")

EGRESS_ON = "global.egress.enabled=true"


def _render(*values: str) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "tranibor", str(CHART), "--api-versions", "agents.x-k8s.io/v1alpha1"]
    command += ["--set", "tranibor-orchestrator.runner.skipOperatorCheck=true"]
    for value in values:
        command += ["--set", value]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _documents(*values: str) -> list[dict[str, Any]]:
    rendered = _render(*values)
    assert rendered.returncode == 0, rendered.stderr
    return [d for d in yaml.safe_load_all(rendered.stdout) if d]


def _egress(*values: str) -> dict[str, Any]:
    for document in _documents(EGRESS_ON, *values):
        if document["kind"] == "Deployment" and document["metadata"]["name"] == "tranibor-egress":
            return dict(document)
    raise AssertionError("no egress deployment")


def _container(deployment: dict[str, Any]) -> dict[str, Any]:
    return dict(deployment["spec"]["template"]["spec"]["containers"][0])


def _env(deployment: dict[str, Any]) -> dict[str, str]:
    return {e["name"]: e.get("value") for e in _container(deployment)["env"]}


def test_the_defaults_give_a_five_second_delay_a_five_minute_drain_and_a_grace_period_for_both() -> None:
    deployment = _egress()
    container = _container(deployment)

    assert deployment["spec"]["template"]["spec"]["terminationGracePeriodSeconds"] == 360
    assert container["lifecycle"]["preStop"]["exec"]["command"] == ["sleep", "5"]
    assert _env(deployment)["TRANIBOR_EGRESS_DRAIN_SECONDS"] == "300"
    assert container["readinessProbe"]["httpGet"]["path"] == "/readyz"
    assert container["livenessProbe"]["httpGet"]["path"] == "/healthz"


def test_a_grace_period_too_short_for_the_drain_is_refused_and_a_long_enough_one_renders() -> None:
    refused = _render(EGRESS_ON, "global.egress.shutdown.drainSeconds=600")
    assert refused.returncode != 0 and "at least 650" in refused.stderr

    deployment = _egress(
        "global.egress.shutdown.drainSeconds=600", "global.egress.shutdown.terminationGracePeriodSeconds=660"
    )

    assert _env(deployment)["TRANIBOR_EGRESS_DRAIN_SECONDS"] == "600"
    assert deployment["spec"]["template"]["spec"]["terminationGracePeriodSeconds"] == 660


def test_a_grace_period_below_the_margin_is_refused_whatever_the_drain() -> None:
    refused = _render(
        EGRESS_ON,
        "global.egress.shutdown.drainSeconds=0",
        "global.egress.shutdown.preStopSeconds=0",
        "global.egress.shutdown.terminationGracePeriodSeconds=44",
    )
    assert refused.returncode != 0 and "at least 45" in refused.stderr


def test_no_delay_renders_no_lifecycle_and_the_documented_way_back_to_closing_at_once_renders() -> None:
    deployment = _egress(
        "global.egress.shutdown.preStopSeconds=0",
        "global.egress.shutdown.drainSeconds=0",
        "global.egress.shutdown.terminationGracePeriodSeconds=45",
    )

    assert "lifecycle" not in _container(deployment)
    assert _env(deployment)["TRANIBOR_EGRESS_DRAIN_SECONDS"] == "0"


def test_the_new_pod_starts_first_nothing_waits_for_the_old_one() -> None:
    strategy = _egress()["spec"].get("strategy") or {}

    assert strategy.get("type") != "Recreate"


def test_with_the_egress_off_nothing_of_it_renders() -> None:
    names = {(d["kind"], d["metadata"]["name"]) for d in _documents()}

    assert ("Deployment", "tranibor-egress") not in names
    assert ("Service", "tranibor-egress") not in names


def _without_checksums(value: Any) -> Any:
    """The API pod's `checksum/config` hashes all of `.Values`: it moves with any value, nothing else may."""
    if isinstance(value, dict):
        return {k: _without_checksums(v) for k, v in value.items() if not str(k).startswith("checksum/")}
    if isinstance(value, list):
        return [_without_checksums(v) for v in value]
    return value


@pytest.mark.parametrize("egress", [[], [EGRESS_ON]])
def test_the_other_deployments_do_not_move_with_the_egress_shutdown_values(egress: list[str]) -> None:
    moved = [
        "global.egress.shutdown.drainSeconds=120",
        "global.egress.shutdown.preStopSeconds=9",
        "global.egress.shutdown.terminationGracePeriodSeconds=400",
    ]

    def others(*values: str) -> dict[tuple[str, str], Any]:
        return {
            (d["kind"], d["metadata"]["name"]): _without_checksums(d)
            for d in _documents(*egress, *values)
            if d["metadata"]["name"] != "tranibor-egress" and d["kind"] != "Secret"  # Secrets are generated
        }

    before, after = others(), others(*moved)

    assert before.keys() == after.keys()
    assert any(kind == "Deployment" for kind, _ in before), "the comparison must cover Deployments"
    assert [key for key in before if before[key] != after[key]] == []
