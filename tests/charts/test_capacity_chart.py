"""The runs' capacity in the chart (ADR 0340): its dashboard, its alerts, and the link the console shows.

Each test renders the chart with `helm template`. Not proved here: a cluster, a Grafana.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
URL = "TRANIBOR_CAPACITY_DASHBOARD_URL"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _objects(*sets: str) -> dict[str, dict[str, Any]]:
    command = ["helm", "template", "tranibor", str(CHART), "--set", "monitoring.skipCrdCheck=true"]
    for value in sets:
        command += ["--set", value]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr[-800:]
    return {
        f"{doc['kind']}/{doc['metadata']['name']}": doc
        for doc in yaml.safe_load_all(rendered.stdout)
        if doc and doc.get("kind")
    }


def _api_env(objects: dict[str, dict[str, Any]]) -> dict[str, Any]:
    (api,) = [doc for key, doc in objects.items() if key.startswith("Deployment/") and key.endswith("-api")]
    return {
        item["name"]: item.get("value") for item in api["spec"]["template"]["spec"]["containers"][0]["env"]
    }


def test_the_console_links_the_dashboard_only_when_the_deployment_names_it() -> None:
    assert URL not in _api_env(_objects())
    url = "https://grafana.example/d/tranibor-capacity"
    assert _api_env(_objects(f"global.observability.capacityDashboardUrl={url}"))[URL] == url


def test_the_chart_ships_the_capacity_dashboard() -> None:
    config_map = _objects()["ConfigMap/tranibor-dashboard-capacity"]
    dashboard = json.loads(config_map["data"]["capacity.json"])
    assert dashboard["uid"] == "tranibor-capacity"
    queries = " ".join(t["expr"] for p in dashboard["panels"] for t in p["targets"])
    for series in ("tranibor_runs_holding_slot", "tranibor_runner_slots", "tranibor_run_oldest_wait_seconds"):
        assert series in queries


def test_a_run_waiting_too_long_and_a_silent_executor_raise_alerts() -> None:
    rules = [doc for key, doc in _objects().items() if key.endswith("/tranibor") and "Rule" in key]
    assert rules, "no alert rules rendered"
    alerts = {r["alert"]: r for g in rules[0]["spec"]["groups"] for r in g["rules"]}
    assert "tranibor_run_oldest_wait_seconds" in alerts["TraniborRunWaitingForSlot"]["expr"]
    assert "> 900" in alerts["TraniborRunWaitingForSlot"]["expr"]
    assert "tranibor_runner_report_timestamp_seconds" in alerts["TraniborCapacityReportStale"]["expr"]
