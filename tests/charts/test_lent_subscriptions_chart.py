"""Lent subscriptions in the platform's chart (S89-92, ADR 0297 §4): one switch, off by default.

`global.lentSubscriptions.enabled=true` tells the API and every worker `TRANIBOR_LENT_SUBSCRIPTIONS=true`,
and nothing else changes: no route, no door, no Secret. Off, which the staging and prod presets keep, the
variable is not rendered, and the API's own `Settings` read that as off. The chart never names the
variable a vendor's CLI reads its token from: that one is written per run, in the run's own Secret, by the
executor (`tests/dev/test_no_platform_held_subscription.py` scans the chart for it).

Each test renders the chart with `helm template`. Not proved here: a cluster.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
SWITCH = "TRANIBOR_LENT_SUBSCRIPTIONS"
ON = "global.lentSubscriptions.enabled=true"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*json_sets: str, values: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "tranibor", str(CHART)]
    for file in values:
        command += ["-f", str(CHART / "values" / file)]
    for value in json_sets:
        command += ["--set-json", value]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _envs(*json_sets: str, values: tuple[str, ...] = ()) -> dict[str, dict[str, Any]]:
    """Each workload's first container's environment, by `Kind/name`."""
    rendered = _render(*json_sets, values=values)
    assert rendered.returncode == 0, rendered.stderr[-800:]
    found: dict[str, dict[str, Any]] = {}
    for doc in yaml.safe_load_all(rendered.stdout):
        spec = (doc or {}).get("spec") or {}
        template = spec.get("jobTemplate", {}).get("spec", {}).get("template") or spec.get("template")
        if isinstance(template, dict) and "containers" in (template.get("spec") or {}):
            env = template["spec"]["containers"][0].get("env") or []
            found[f"{doc['kind']}/{doc['metadata']['name']}"] = {item["name"]: item for item in env}
    return found


def _stable(output: str) -> str:
    # The codec's master key is drawn at random on every render (ADR 0220): the only line that differs.
    return re.sub(r'keys: "v1:[^"]*"', 'keys: "<drawn>"', output)


def test_on_the_api_and_every_worker_are_told() -> None:
    envs = _envs(ON)
    told = {name for name, env in envs.items() if SWITCH in env}
    assert "Deployment/tranibor-api" in told
    workers = {name for name in envs if name.startswith("Deployment/tranibor-orchestrator")}
    assert workers and workers <= told, "placement and the start of a run both read it"
    assert all(envs[name][SWITCH] == {"name": SWITCH, "value": "true"} for name in told)


@pytest.mark.parametrize("values", [(), ("prod.yaml",), ("staging.yaml",)])
def test_off_by_default_and_in_the_presets_nothing_is_rendered(values: tuple[str, ...]) -> None:
    assert not [name for name, env in _envs(values=values).items() if SWITCH in env]


def test_off_the_api_s_own_settings_read_it_as_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import Settings

    monkeypatch.delenv(SWITCH, raising=False)
    assert Settings().lent_subscriptions is False
    monkeypatch.setenv(SWITCH, _envs(ON)["Deployment/tranibor-api"][SWITCH]["value"])
    assert Settings().lent_subscriptions is True


def test_the_switch_changes_nothing_but_that_variable() -> None:
    off, on = _stable(_render().stdout), _stable(_render(ON).stdout)
    differing = [
        line
        for line in set(on.splitlines()) ^ set(off.splitlines())
        if "checksum/" not in line and SWITCH not in line and line.strip() != 'value: "true"'
    ]
    assert differing == [], differing
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in on, "the chart names no vendor's token variable"


def test_the_chart_owns_the_variable_once_it_sets_it() -> None:
    """`global.extraEnv` may not set what the chart sets: two sources for one switch is how it drifts."""
    clash = 'global.extraEnv=[{"name":"TRANIBOR_LENT_SUBSCRIPTIONS","value":"false"}]'
    refused = _render(ON, clash)
    assert refused.returncode != 0 and SWITCH in refused.stderr
    assert _render(clash).returncode == 0, "while the chart does not set it, the operator still may"
