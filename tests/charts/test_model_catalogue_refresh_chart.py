"""S106-08 (ADR 0350): the daily refresh of the model catalogues is a CronJob that is off by default."""

from __future__ import annotations

import importlib
import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
NAME = "tranibor-model-catalogue-refresh"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _docs(*overrides: str) -> list[dict[str, Any]]:
    command = ["helm", "template", "tranibor", str(CHART)]
    for override in overrides:
        command += ["--set", override]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr[-400:]
    return [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]


def _job(docs: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((d for d in docs if d["kind"] == "CronJob" and d["metadata"]["name"] == NAME), None)


def test_the_refresh_is_off_by_default() -> None:
    assert _job(_docs()) is None


def test_enabled_it_runs_the_command_on_its_schedule() -> None:
    job = _job(_docs("api.modelCatalogueRefresh.enabled=true"))
    assert job is not None
    assert job["spec"]["schedule"] == "17 3 * * *"
    assert job["spec"]["concurrencyPolicy"] == "Forbid"
    pod = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False and pod["enableServiceLinks"] is False
    (container,) = pod["containers"]
    assert container["command"] == ["python", "-m", "tranibor_api.model_refresh"]
    importlib.import_module(container["command"][2])
    assert "TRANIBOR_DATABASE_URL" in {item["name"] for item in container["env"]}


def test_the_schedule_is_a_value() -> None:
    job = _job(
        _docs("api.modelCatalogueRefresh.enabled=true", "api.modelCatalogueRefresh.schedule=5 4 * * 1")
    )
    assert job is not None and job["spec"]["schedule"] == "5 4 * * 1"


def test_it_reads_the_gateway_and_opens_a_sealed_key_with_the_references_of_the_api() -> None:
    """Without these two, every item of the first two nights failed before any call (S106-32)."""
    docs = _docs("api.modelCatalogueRefresh.enabled=true")
    job = _job(docs)
    assert job is not None
    (container,) = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"]
    api = next(d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "tranibor-api")
    of_the_api = {item["name"]: item for item in api["spec"]["template"]["spec"]["containers"][0]["env"]}
    of_the_job = {item["name"]: item for item in container["env"]}
    for name in ("TRANIBOR_GATEWAY_MASTER_KEY", "TRANIBOR_SECRETS_KEKS"):
        assert "secretKeyRef" in of_the_api[name]["valueFrom"]
        assert of_the_job.get(name) == of_the_api[name], name
