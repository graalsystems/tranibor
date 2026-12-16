"""The console's server calls the API through its release's Service, and the network policies let it.

Before the theme is drawn, the console's server reads `GET /api/v1/theme` from `TRANIBOR_API_URL`
(`apps/web/src/lib/served-theme-server.ts`), and falls back to the default look on any failure. The chart
gave it `https://api.<domain>`: an install that serves the API under the console's own host (the API's
`global.apiUrl` set to it) has no such name, and every first paint showed the default look, whatever
theme the API served. With the chart's network policies on, the console could not leave its pod at all.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any
from urllib.parse import urlparse

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHART = ROOT / "charts" / "tranibor"
SANDBOX_API = "extensions.agents.x-k8s.io/v1beta1/SandboxTemplate"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _documents(*overrides: str) -> list[dict[str, Any]]:
    command = ["helm", "template", "tranibor", str(CHART), "--api-versions", SANDBOX_API]
    for override in overrides:
        command += ["--set", override]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr
    return [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]


def _one(documents: list[dict[str, Any]], kind: str, name: str) -> dict[str, Any]:
    found = [d for d in documents if d["kind"] == kind and d["metadata"]["name"] == name]
    assert len(found) == 1, (kind, name)
    return found[0]


def _web_api_url(documents: list[dict[str, Any]]) -> str:
    pod = _one(documents, "Deployment", "tranibor-web")["spec"]["template"]["spec"]
    env = {entry["name"]: entry.get("value") for entry in pod["containers"][0]["env"]}
    return str(env["TRANIBOR_API_URL"])


def _pod_labels(documents: list[dict[str, Any]], deployment: str) -> dict[str, str]:
    return dict(_one(documents, "Deployment", deployment)["spec"]["template"]["metadata"]["labels"])


def _selects(selector: dict[str, Any], labels: dict[str, str]) -> bool:
    for key, value in (selector.get("matchLabels") or {}).items():
        if labels.get(key) != value:
            return False
    for expression in selector.get("matchExpressions") or []:
        present = expression["key"] in labels
        value = labels.get(expression["key"])
        operator = expression["operator"]
        if operator == "In" and value not in expression["values"]:
            return False
        if operator == "NotIn" and present and value in expression["values"]:
            return False
        if operator == "Exists" and not present:
            return False
        if operator == "DoesNotExist" and present:
            return False
    return True


def _service_port(documents: list[dict[str, Any]], url: str) -> tuple[dict[str, Any], int]:
    parsed = urlparse(url)
    service = _one(documents, "Service", str(parsed.hostname))
    ports = [p for p in service["spec"]["ports"] if p["port"] == parsed.port]
    assert ports, (url, service["spec"]["ports"])
    return service, int(parsed.port or 0)


@pytest.mark.parametrize(
    "overrides",
    [
        (),
        # The API served under the console's own host: there is no `api.<domain>`.
        ("global.domain=example.com", "global.apiUrl=https://agentic.example.com"),
    ],
)
def test_the_console_calls_the_api_service_of_its_release(overrides: tuple[str, ...]) -> None:
    documents = _documents(*overrides)
    url = _web_api_url(documents)
    assert urlparse(url).scheme == "http", url
    service, _ = _service_port(documents, url)
    # The Service is the API's: it selects the API's pods.
    assert _selects({"matchLabels": service["spec"]["selector"]}, _pod_labels(documents, "tranibor-api"))


def test_an_api_outside_the_release_can_still_be_named() -> None:
    assert (
        _web_api_url(_documents("web.apiUrl=https://api.elsewhere.example.com"))
        == "https://api.elsewhere.example.com"
    )


def test_the_network_policies_let_the_console_reach_the_api() -> None:
    documents = _documents()
    web = _pod_labels(documents, "tranibor-web")
    api = _pod_labels(documents, "tranibor-api")
    api_pod = _one(documents, "Deployment", "tranibor-api")["spec"]["template"]["spec"]
    container_ports = {p["containerPort"] for p in api_pod["containers"][0]["ports"]}
    policies = [d for d in documents if d["kind"] == "NetworkPolicy"]
    egress = [
        p
        for p in policies
        if "Egress" in p["spec"]["policyTypes"] and _selects(p["spec"]["podSelector"], web)
    ]
    # Egress is denied by default in the namespace: something must open the way.
    assert any(not p["spec"].get("egress") for p in egress), (
        "the default deny is expected to select the console"
    )
    allowed = [
        rule
        for policy in egress
        for rule in policy["spec"].get("egress") or []
        if any("podSelector" in peer and _selects(peer["podSelector"], api) for peer in rule.get("to") or [])
        and any(port["port"] in container_ports for port in rule.get("ports") or [])
    ]
    assert allowed, [p["metadata"]["name"] for p in egress]
