# SPDX-License-Identifier: Apache-2.0
"""An embedded gateway pod told to stop has the time to finish its model answers (ADR TRANIBOR-24): the chart
delays the signal until the Service stopped sending and sizes the grace period (the kubelet's kill is the
bound) for the longest answer the operator declares, or refuses to render."""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
L = "tranibor-litellm"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


def _render(*sets: str, values: pathlib.Path | None = None) -> subprocess.CompletedProcess[str]:
    cmd = ["helm", "template", "c", str(CHART), "--set", "global.gateway.embedded=true"]
    for value in sets:
        cmd += ["--set", value]
    if values is not None:
        cmd += ["-f", str(values)]
    return subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)


def _pod(*sets: str, values: pathlib.Path | None = None) -> dict[str, Any]:
    rendered = _render(*sets, values=values)
    assert rendered.returncode == 0, rendered.stderr
    for document in yaml.safe_load_all(rendered.stdout):
        if document and document["kind"] == "Deployment" and document["metadata"]["name"] == "c-litellm":
            return dict(document["spec"]["template"]["spec"])
    raise AssertionError("no gateway deployment")


def _from_upstream_values(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "values.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                L: {
                    "extraSecretEnv": [{"name": "PLATFORM_LLM_KEY", "secretName": "gw", "key": "k"}],
                    "models": [
                        {
                            "alias": "platform/claude-opus",
                            "model": "anthropic/tranibor-claude-opus",
                            "apiBase": "https://gw.example",
                            "apiKeyEnv": "PLATFORM_LLM_KEY",
                            "fromUpstream": True,
                        }
                    ],
                }
            }
        )
    )
    return path


def test_the_defaults_give_the_gateway_five_minutes_of_answers_and_a_delay_before_the_signal() -> None:
    pod = _pod()

    assert pod["terminationGracePeriodSeconds"] == 360
    assert pod["containers"][0]["name"] == "litellm"
    assert pod["containers"][0]["lifecycle"]["preStop"]["exec"]["command"] == ["sleep", "5"]


def test_the_init_container_that_reads_the_upstream_has_no_delay_and_no_wait(tmp_path: pathlib.Path) -> None:
    pod = _pod(values=_from_upstream_values(tmp_path))

    (init,) = pod["initContainers"]
    assert init["name"] == "from-upstream"
    assert "lifecycle" not in init
    assert pod["containers"][0]["lifecycle"]["preStop"]["exec"]["command"] == ["sleep", "5"]


def test_a_grace_period_too_short_for_the_longest_answer_is_refused_and_a_long_enough_one_renders() -> None:
    refused = _render(f"{L}.shutdown.drainSeconds=600")
    assert refused.returncode != 0 and "at least 650" in refused.stderr

    pod = _pod(f"{L}.shutdown.drainSeconds=600", f"{L}.shutdown.terminationGracePeriodSeconds=660")

    assert pod["terminationGracePeriodSeconds"] == 660


def test_no_delay_renders_no_lifecycle() -> None:
    pod = _pod(
        f"{L}.shutdown.preStopSeconds=0",
        f"{L}.shutdown.drainSeconds=0",
        f"{L}.shutdown.terminationGracePeriodSeconds=45",
    )

    assert "lifecycle" not in pod["containers"][0]


def test_the_new_pod_starts_first_nothing_waits_for_the_old_one() -> None:
    rendered = _render()
    deployment = next(
        d
        for d in yaml.safe_load_all(rendered.stdout)
        if d and d["kind"] == "Deployment" and d["metadata"]["name"] == "c-litellm"
    )

    assert (deployment["spec"].get("strategy") or {}).get("type") != "Recreate"
