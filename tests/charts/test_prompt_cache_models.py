"""S63-128: `global.promptCache.models` becomes `TRANIBOR_PROMPT_CACHE_MODELS` on the gateway-calling pods.

Without the variable, a gateway alias such as `platform/standard` carries no cache breakpoint even when it
routes to Claude (`tranibor_core.prompt_cache`). Default: nothing rendered. An `extraEnv` entry of the same
name is refused, as for every variable the chart sets.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
NAME = "TRANIBOR_PROMPT_CACHE_MODELS"
needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*sets: str) -> subprocess.CompletedProcess[str]:
    command = [
        "helm",
        "template",
        "t",
        str(CHART),
        "--set",
        "tranibor-orchestrator.runner.skipOperatorCheck=true",
    ]
    for value in sets:
        command += ["--set-string" if value.startswith("str:") else "--set", value.removeprefix("str:")]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=180)


def _found(stdout: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for doc in yaml.safe_load_all(stdout):
        if not doc or doc.get("kind") != "Deployment":
            continue
        name = doc["metadata"]["name"].removeprefix("t-").removeprefix("tranibor-")
        for container in doc["spec"]["template"]["spec"]["containers"]:
            for env in container.get("env", []):
                if env["name"] == NAME:
                    found.setdefault(name, []).append(env.get("value", ""))
    return found


@needs_helm
def test_the_default_renders_no_variable() -> None:
    result = _render()
    assert result.returncode == 0, result.stderr
    assert _found(result.stdout) == {}


@needs_helm
def test_the_listed_aliases_reach_the_api_and_the_workers() -> None:
    result = _render("global.promptCache.models={platform/standard,platform/strong}")
    assert result.returncode == 0, result.stderr
    found = _found(result.stdout)
    assert found.get("api") == ["platform/standard,platform/strong"], found
    assert any(name.startswith("orchestrator") for name in found), found
    assert all(values == ["platform/standard,platform/strong"] for values in found.values()), found


@needs_helm
def test_an_extra_env_of_the_same_name_is_refused() -> None:
    result = _render(
        "global.promptCache.models={platform/standard}",
        f"global.extraEnv[0].name={NAME}",
        "str:global.extraEnv[0].value=x",
    )
    assert result.returncode != 0
    assert NAME in result.stderr
