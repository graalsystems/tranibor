"""The metrics exist, and the dashboards only cite what exists.

Before 2026-09-24: a ServiceMonitor, four alerts and six dashboards read sixteen `choregos_*`
series that no process emitted. Six empty dashboards, delivered as if they worked. The first test
prevents that from coming back; the second checks that `/metrics` carries the series, computed
from the database.

Since 0.30.0 (ADR 0226, R9b) the series are `tranibor_*`; their former names, served beside them for the
window, are no longer served since 0.34.0. The chart's own dashboards and alerts read the new ones.
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

import pytest
import yaml
from httpx import AsyncClient

ROOT = pathlib.Path(__file__).resolve().parents[3]
DASHBOARDS = ROOT / "charts" / "tranibor" / "dashboards"
HELPERS = ROOT / "charts" / "tranibor" / "templates" / "_helpers.tpl"
SERIES = re.compile(r"\b(?:tranibor|choregos)_[a-z_]+")
#: The templates that hold the chart's alert rules (`monitoring.yaml` includes them).
ALERT_RULES = re.compile(r'^"tranibor\.(?:alertRules|[a-zA-Z]+AlertRules)"')
SUFFIXES = ("_bucket", "_count", "_sum")


def _base(name: str) -> str:
    for suffix in SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def test_the_dashboards_and_the_alerts_only_cite_emitted_metrics() -> None:
    from tranibor_api.metrics import NAMES

    cited: dict[str, set[str]] = {}
    for file in sorted(DASHBOARDS.glob("*.json")):
        queries = [
            t["expr"]
            for panel in json.loads(file.read_text()).get("panels", [])
            for t in panel.get("targets", [])
        ]
        cited[file.name] = {_base(m) for query in queries for m in SERIES.findall(query)}
    rules = [chunk for chunk in HELPERS.read_text().split("{{- define ") if ALERT_RULES.match(chunk)]
    assert len(rules) == 4, "the alert rules' templates moved: follow them"
    cited["alert rules"] = {_base(m) for rule in rules for m in SERIES.findall(rule)}
    absent = {f: sorted(names - NAMES) for f, names in cited.items() if names - NAMES}
    assert not absent, f"metrics cited but never emitted: {absent}"
    assert sum(len(n) for n in cited.values()) >= 12, "the dashboards must still read series"
    former = {f: sorted(n for n in names if n.startswith("choregos_")) for f, names in cited.items()}
    assert not any(former.values()), f"the chart reads the new series (ADR 0226, R9b): {former}"


def test_an_alert_reads_nothing_nobody_exports() -> None:
    """A rule on a series no one serves never fires: the Temporal backlog one never did. Beside the
    platform's own series, only the API's HTTP counter and kube-state-metrics are assumed."""
    from tranibor_api.metrics import NAMES

    rules = [chunk for chunk in HELPERS.read_text().split("{{- define ") if ALERT_RULES.match(chunk)]
    queries = [
        rule["expr"]
        for chunk in rules
        for rule in yaml.safe_load(
            chunk.split("-}}\n", 1)[1]
            .split("{{- end }}", 1)[0]
            .replace('{{ "{{" }}', "")
            .replace('{{ "}}" }}', "")
        )
    ]
    assert len(queries) >= 8, "the rules were not read"
    cited = {
        _base(name)
        for query in queries
        # A label matcher, a grouping and a duration hold no series.
        for name in re.findall(
            r"\b[a-z]+(?:_[a-z]+)+\b",
            re.sub(r"\{[^}]*\}|\b(?:by|on)\s*\([^)]*\)", "", query),
        )
    }
    functions = {"clamp_min", "histogram_quantile"}
    assert not {n for n in cited - NAMES - functions if not n.startswith("kube_")}


def test_a_run_that_ended_badly_has_one_of_a_few_causes() -> None:
    from tranibor_api.failure_cause import CAUSES, cause_of

    assert cause_of("succeeded", None, None) == ""
    assert cause_of("failed", "platform_error", "failed") == "platform"
    assert cause_of("failed", "decision_unreachable", "failed") == "model"
    assert cause_of("failed", "budget", "failed") == "budget"
    assert cause_of("failed", "tests", "failed") == "agent"
    assert cause_of("failed", "what the agent wrote", "failed") == "agent"
    assert cause_of("failed", None, "needs_human") == "person"
    assert cause_of("cancelled", None, None) == "person"
    assert cause_of("timed_out", "queue_timeout", "failed") == "platform"
    assert cause_of("timed_out", None, None) == "budget"
    assert cause_of("failed", None, None) == "unknown"
    assert {"platform", "model", "agent", "budget", "person", "unknown"} == set(CAUSES)


async def test_metrics_exposes_the_series_from_the_database(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import CostLedger, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.metrics import emitted_names, refresh
    from tranibor_core import utcnow

    async with session_scope() as session:
        item = WorkItem(
            project_id=project["id"], tracker_key="northwind/billing-api#9", title="T", state="ready"
        )
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id="northwind-billing-api-9-t-implement-1",
                work_item_id=item.id,
                project_id=project["id"],
                transition_id="t-implement",
                stage_role="implement",
                attempt=1,
                actor="agent",
                backend="claude-code",
                model="platform/standard",
                status="running",
                started_at=utcnow(),
                stage_input={},
            )
        )
        session.add(
            Run(
                id="northwind-billing-api-9-t-implement-0",
                work_item_id=item.id,
                project_id=project["id"],
                transition_id="t-implement",
                stage_role="implement",
                attempt=0,
                status="failed",
                result={"status": "failed", "reason": "platform_error", "summary": "no"},
                stage_input={},
            )
        )
        session.add(
            CostLedger(
                project_id=project["id"],
                work_item_id=item.id,
                run_id=None,
                provider="anthropic",
                model="platform/standard",
                backend="claude-code",
                stage_role="implement",
                size="M",
                tokens_in=10,
                tokens_out=5,
                tokens_cached=0,
                cost_usd=0.5,
                cost_eur=0.46,
                fx_rate=0.92,
                ts=utcnow(),
                kind="model",
            )
        )
    await refresh()
    response = await client.get("/metrics")
    assert response.status_code == 200
    body = response.text
    for name in emitted_names():
        assert name in body, f"series missing from /metrics: {name}"
    assert "tranibor_runs_active 1.0" in body
    assert 'tranibor_runs_total{cause="platform",status="failed"} 1.0' in body
    assert 'tranibor_runs_total{cause="",status="running"} 1.0' in body
    labels = 'model="platform/standard",project="billing-api",stage="implement"'
    assert f"tranibor_cost_usd_total{{{labels}}} 0.5" in body
    assert 'tranibor_project_daily_cost_usd{project="billing-api"} 0.5' in body
    assert "http_requests_total{" in body


async def test_no_series_is_served_under_its_former_name(client: AsyncClient) -> None:
    """ADR 0226 (R9b): the `choregos_*` twins served for the window are gone since 0.34.0."""
    from prometheus_client.parser import text_string_to_metric_families
    from tranibor_api.metric_series import NAMES
    from tranibor_api.metrics import refresh

    await refresh()
    response = await client.get("/metrics")
    families = {f.name for f in text_string_to_metric_families(response.text)}
    assert {name for name in families if name.startswith("tranibor_")}, "the platform's series are served"
    assert not [name for name in families if name.startswith("choregos_")]
    assert not [name for name in NAMES if name.startswith("choregos_")], "nor inventoried"


async def test_a_scrape_before_the_first_refresh_answers_the_empty_series(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2384: the first scrape after an API pod started answered 500, the snapshot not refreshed yet: an
    empty histogram had no bucket, and the exposition read its first one."""
    from prometheus_client.parser import text_string_to_metric_families
    from tranibor_api import metrics

    monkeypatch.setattr(metrics._Current, "snapshot", metrics.Snapshot())
    response = await client.get("/metrics")
    assert response.status_code == 200, response.text
    families = {f.name: f for f in text_string_to_metric_families(response.text)}
    start = {
        s.name: s.value for s in families["tranibor_run_start_seconds"].samples if not s.labels.get("le")
    }
    assert start == {"tranibor_run_start_seconds_count": 0.0, "tranibor_run_start_seconds_sum": 0.0}
    assert families["tranibor_runs_active"].samples[0].value == 0.0


async def test_every_response_carries_a_request_identifier(client: AsyncClient) -> None:
    """The API's log and the front end's are linked by this identifier."""
    without = await client.get("/healthz")
    assert len(without.headers["x-request-id"]) >= 12
    with_one = await client.get("/healthz", headers={"X-Request-Id": "req-from-the-front-42"})
    assert with_one.headers["x-request-id"] == "req-from-the-front-42"


def test_an_extension_declares_its_series_and_none_that_is_taken() -> None:
    """The seam of ADR 0181 round D: a plugin's series beside the core's, one owner each."""
    from tranibor_api import metric_series

    async def none(slugs: list[str]) -> list[object]:
        return []

    try:
        metric_series.declare_series("itsm", ["tranibor_itsm_tickets"], none)
        assert "tranibor_itsm_tickets" in metric_series.emitted_names()
        assert "choregos_itsm_tickets" not in metric_series.emitted_names(), "no twin since 0.34.0 (R9b)"
        with pytest.raises(ValueError, match="core already emits"):
            metric_series.declare_series("itsm", ["tranibor_runs_active"], none)
        with pytest.raises(ValueError, match="already emitted by the plugin"):
            metric_series.declare_series("crm", ["tranibor_itsm_tickets"], none)
    finally:
        metric_series.forget_series("itsm")
