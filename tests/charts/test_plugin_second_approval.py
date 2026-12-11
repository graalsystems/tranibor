"""The chart renders the deployment's choice on the plugins' second approval (ADR 0287)."""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
NAME = "TRANIBOR_PLUGIN_SECOND_APPROVAL"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _env(*json_sets: str) -> dict[str, str]:
    command = ["helm", "template", "tranibor", str(CHART)]
    for value in json_sets:
        command += ["--set-json", value]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr[-600:]
    docs = [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]
    (api,) = [
        c
        for doc in docs
        if doc["kind"] in {"Deployment", "Rollout"} and doc["metadata"]["name"] == "tranibor-api"
        for c in doc["spec"]["template"]["spec"]["containers"]
        if c["name"] == "api"
    ]
    return {item["name"]: item.get("value", "") for item in api.get("env") or []}


def test_the_second_approval_is_on_by_default() -> None:
    assert _env()[NAME] == "true"


def test_the_second_approval_can_be_turned_off() -> None:
    assert _env("global.plugins.secondApproval=false")[NAME] == "false"
    assert _env("global.plugins.secondApproval=true")[NAME] == "true"


def test_an_extra_env_cannot_set_it_a_second_time() -> None:
    command = [
        "helm",
        "template",
        "tranibor",
        str(CHART),
        "--set-json",
        f'global.extraEnv=[{{"name":"{NAME}","value":"false"}}]',
    ]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode != 0 and "global.plugins.secondApproval" in rendered.stderr
