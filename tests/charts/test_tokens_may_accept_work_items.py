"""The chart lets a person's own token accept a work item only when the deployment says so (ADR 0405)."""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
NAME = "TRANIBOR_TOKENS_MAY_ACCEPT_WORK_ITEMS"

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


def test_it_is_off_by_default() -> None:
    assert NAME not in _env()
    assert NAME not in _env("tranibor-api.tokensMayAcceptWorkItems=false")


def test_a_deployment_can_allow_it() -> None:
    assert _env("tranibor-api.tokensMayAcceptWorkItems=true")[NAME] == "true"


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
    assert rendered.returncode != 0 and "tranibor-api.tokensMayAcceptWorkItems" in rendered.stderr
