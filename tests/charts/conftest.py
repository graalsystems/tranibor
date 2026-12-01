"""Chart tests render the chart offline, as a plain `helm template` would.

The chart's default executor is `agent_sandbox` (ADR 0072), and it refuses to render when the
operator's CRD is not among the cluster's API versions. Argo CD and `helm install` hand those
versions over; an offline `helm template` does not. Every test of this directory therefore
renders as if the operator were installed, except a test marked `no_operator`, which renders
the way a cluster without it would.

The monitoring objects follow the same rule (S87-16): a `ServiceMonitor` or a `PrometheusRule` (or
their VictoriaMetrics twins) is rendered only when the cluster serves its type. The tests render
for a cluster that does, as the operator's own; a test that passes its own `--api-versions` renders
for exactly the cluster it names.
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

OPERATOR_API = "extensions.agents.x-k8s.io/v1beta1/SandboxTemplate"
MONITORING_APIS = (
    "monitoring.coreos.com/v1/ServiceMonitor",
    "monitoring.coreos.com/v1/PrometheusRule",
    "operator.victoriametrics.com/v1beta1/VMServiceScrape",
    "operator.victoriametrics.com/v1beta1/VMRule",
)


NAME_LABEL = "app.kubernetes.io/name"


def names_selected(selector: dict[str, Any] | None, key: str = NAME_LABEL) -> set[str]:
    """The values of `key` a pod selector admits, from its `matchLabels` or an `In` expression."""
    selector = selector or {}
    found = {str(v) for k, v in (selector.get("matchLabels") or {}).items() if k == key}
    for expression in selector.get("matchExpressions") or []:
        if expression["key"] == key and expression["operator"] == "In":
            found |= {str(v) for v in expression["values"]}
    return found


def etc_mounts(container: dict[str, Any], volume: str) -> list[str]:
    """Where `volume` is mounted in `container`, and that every mount of it is read only. Since 0.32.0 a file
    of the chart's is mounted under `/etc/tranibor/` alone (ADR 0226, R9b)."""
    mounts = [m for m in container.get("volumeMounts", []) if m["name"] == volume]
    assert all(m.get("readOnly") is True for m in mounts), mounts
    return [str(m["mountPath"]) for m in mounts]


def chart_paths(path: str) -> list[str]:
    """Where the chart mounts the file of `path`: there alone, the former directory is gone (R9b)."""
    return [path]


def pod_names(*pods: str) -> set[str]:
    """`tranibor-<pod>` for each pod: what the chart's selectors admit since 0.32.0 (R9b)."""
    return {f"tranibor-{pod}" for pod in pods}


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "no_operator: render the chart as on a cluster without the agent-sandbox operator"
    )


@pytest.fixture(autouse=True)
def _operator_installed(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("no_operator"):
        return
    real_run = subprocess.run

    def run(args: Any, *positional: Any, **keywords: Any) -> Any:
        if isinstance(args, list) and args[:2] == ["helm", "template"] and "--api-versions" not in args:
            args = [*args, "--api-versions", OPERATOR_API]
            for api in MONITORING_APIS:
                args += ["--api-versions", api]
        return real_run(args, *positional, **keywords)

    monkeypatch.setattr(subprocess, "run", run)


@pytest.fixture(autouse=True)
def _chart_names_are_adopted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The charts render `TRANIBOR_*` since ADR 0226 (R9b); a variable a values file still sets under its
    former name (`global.extraEnv`, `runner.env`) is adopted as `TRANIBOR_*` by a real process when it
    starts (ADR 0176 R4). A test that sets such a variable in the environment gets the same adoption."""
    set_env = monkeypatch.setenv

    def setenv(name: str, value: str, prepend: str | None = None) -> None:
        set_env(name, value, prepend)
        if name.startswith("CHOREGOS_"):  # compat-ok
            set_env("TRANIBOR_" + name.removeprefix("CHOREGOS_"), value)  # compat-ok

    monkeypatch.setenv = setenv  # type: ignore[method-assign]


#: How the chart's policies select every run pod since 0.32.0 (ADR 0226, R9b): by the sandbox label, which a
#: run pod of 0.31.x still running across the upgrade carries too, under its former name.
RUN_PODS = {"matchExpressions": [{"key": "tranibor/sandbox", "operator": "In", "values": ["true"]}]}
