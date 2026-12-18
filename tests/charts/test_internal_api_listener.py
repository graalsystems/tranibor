"""The run's API has a listener of its own, and runner pods reach nothing else of the API (ADR 0319, #1061).

Under the chart's default `trustedProxyCidrs`, a runner pod is a trusted proxy for the sign-in and webhook
rate limit: calling the public port it could write any address into `X-Forwarded-For` and spend a
provider's budget. The API now listens on `global.internalApiPort` for `/api/v1/internal` alone; the
runners' NetworkPolicy opens that port and not the public one, the callbacks name it, the run door routes
to it, and `global.internalApiPort: 0` renders the single listener of before.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

from .conftest import both_names, names_selected

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
PUBLIC, INTERNAL = 8000, 8001
RELEASE = "tranibor"
CALLBACK = "TRANIBOR_INTERNAL_API_URL"
#: The optional callers of the run's API: the per-run egress proxy and the embedded LiteLLM.
PROXIES = ("global.egress.enabled=true", "global.gateway.embedded=true")

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _documents(*json_sets: str) -> list[dict[str, Any]]:
    command = ["helm", "template", RELEASE, str(CHART)]
    for value in json_sets:
        command += ["--set-json", value]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr[-600:]
    return [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]


def _named(documents: list[dict[str, Any]], kind: str, name: str) -> dict[str, Any]:
    (found,) = [d for d in documents if d["kind"] == kind and d["metadata"]["name"] == name]
    return found


def _api_container(documents: list[dict[str, Any]]) -> dict[str, Any]:
    deployment = _named(documents, "Deployment", "tranibor-api")
    (api,) = [c for c in deployment["spec"]["template"]["spec"]["containers"] if c["name"] == "api"]
    return api


def _env(container: dict[str, Any]) -> dict[str, str]:
    return {item["name"]: item.get("value", "") for item in container.get("env") or []}


def _ports(rule: dict[str, Any]) -> set[int]:
    return {int(port["port"]) for port in rule.get("ports") or []}


def _egress_to_api(policy: dict[str, Any]) -> set[int]:
    ports: set[int] = set()
    for rule in policy["spec"]["egress"]:
        selectors = [peer.get("podSelector") for peer in rule.get("to", [])]
        if any(names_selected(s) >= both_names("api") for s in selectors if s):
            ports |= _ports(rule)
    return ports


def test_the_api_listens_twice_and_says_which_port_is_the_runs() -> None:
    documents = _documents()
    api = _api_container(documents)
    assert {p["name"]: p["containerPort"] for p in api["ports"]} == {"http": PUBLIC, "internal": INTERNAL}
    env = _env(api)
    assert env["TRANIBOR_INTERNAL_PORT"] == str(INTERNAL)
    assert env["TRANIBOR_INTERNAL_ALSO_ON_PUBLIC_PORT"] == "false"
    for name in sorted(both_names("api")):
        service = _named(documents, "Service", name)
        assert {p["name"]: p["port"] for p in service["spec"]["ports"]} == {
            "http": PUBLIC,
            "internal": INTERNAL,
        }


def test_every_caller_of_the_runs_api_is_told_the_internal_port() -> None:
    documents = _documents(*PROXIES)
    callbacks = [
        _env(c)[CALLBACK]
        for d in documents
        if d["kind"] == "Deployment"
        for c in d["spec"]["template"]["spec"]["containers"]
        if CALLBACK in _env(c)
    ]
    assert len(callbacks) >= 2, "the API and the workers both carry it"
    assert set(callbacks) == {f"http://tranibor-api:{INTERNAL}"}
    egress = _env(
        _named(documents, "Deployment", "tranibor-egress")["spec"]["template"]["spec"]["containers"][0]
    )
    assert egress["TRANIBOR_EGRESS_API_URL"] == f"http://tranibor-api:{INTERNAL}/api/v1"
    litellm = _env(
        _named(documents, "Deployment", f"{RELEASE}-litellm")["spec"]["template"]["spec"]["containers"][0]
    )
    assert litellm["TRANIBOR_CONTEXT_API_URL"] == f"http://tranibor-api:{INTERNAL}/api/v1/internal"


def test_a_callback_the_operator_wrote_is_left_as_written() -> None:
    callbacks = {
        _env(c)[CALLBACK]
        for d in _documents('global.internalApiUrl="https://runs.example.com"')
        if d["kind"] == "Deployment"
        for c in d["spec"]["template"]["spec"]["containers"]
        if CALLBACK in _env(c)
    }
    assert callbacks == {"https://runs.example.com"}


def test_runner_pods_reach_the_internal_port_and_never_the_public_one() -> None:
    documents = _documents(*PROXIES)
    assert _egress_to_api(_named(documents, "NetworkPolicy", "tranibor-runner-egress")) == {INTERNAL}
    assert _egress_to_api(_named(documents, "NetworkPolicy", "tranibor-egress-net")) == {INTERNAL}
    assert _egress_to_api(_named(documents, "NetworkPolicy", "tranibor-litellm-to-api")) == {INTERNAL}
    assert _egress_to_api(_named(documents, "NetworkPolicy", "tranibor-web-to-api")) == {PUBLIC}


def test_the_entrance_reaches_the_public_port_only_and_runners_the_internal_one_only() -> None:
    documents = _documents('networkPolicies.runnerNamespaces=["proj-a"]')
    by_source: dict[str, set[int]] = {}
    for rule in _named(documents, "NetworkPolicy", "tranibor-api-ingress")["spec"]["ingress"]:
        for peer in rule["from"]:
            namespace = (
                (peer.get("namespaceSelector") or {})
                .get("matchLabels", {})
                .get("kubernetes.io/metadata.name")
            )
            pods = names_selected(peer.get("podSelector"))
            if namespace:
                by_source[namespace] = by_source.get(namespace, set()) | _ports(rule)
            elif peer.get("podSelector", {}).get("matchExpressions", [{}])[0].get("operator") == "In":
                by_source["runners"] = _ports(rule)
                assert pods == both_names("runner")
            else:
                by_source["platform"] = _ports(rule)
    assert by_source["gateway"] == by_source["monitoring"] == {PUBLIC}
    assert by_source["platform"] == {PUBLIC, INTERNAL}
    assert by_source["proj-a"] == by_source["runners"] == {INTERNAL}


def test_the_generic_ingress_policy_no_longer_admits_everyone_to_the_apis_pods() -> None:
    selector = _named(_documents(), "NetworkPolicy", "tranibor-allow-ingress")["spec"]["podSelector"]
    (excluded,) = [e for e in selector["matchExpressions"] if e["operator"] == "NotIn"]
    assert set(excluded["values"]) == both_names("api")


def test_the_run_door_routes_to_the_internal_port_and_the_public_route_to_the_public_one() -> None:
    documents = _documents('tranibor-api.runDoor.hostnames=["runs.example.com"]')
    door = _named(documents, "HTTPRoute", "tranibor-run-door")
    assert {ref["port"] for rule in door["spec"]["rules"] for ref in rule["backendRefs"]} == {INTERNAL}
    api = _named(documents, "HTTPRoute", "tranibor-api")
    assert {ref["port"] for rule in api["spec"]["rules"] for ref in rule["backendRefs"]} == {PUBLIC}
    ingress = _documents(
        'tranibor-api.runDoor.hostnames=["runs.example.com"]', 'tranibor-api.ingress.kind="ingress"'
    )
    ports = {
        p["backend"]["service"]["port"]["number"]
        for p in _named(ingress, "Ingress", "tranibor-run-door")["spec"]["rules"][0]["http"]["paths"]
    }
    assert ports == {INTERNAL}


def test_the_upgrade_switch_keeps_the_former_port_open_to_runners_and_served() -> None:
    documents = _documents("tranibor-api.internalListener.alsoOnPublicPort=true")
    assert _env(_api_container(documents))["TRANIBOR_INTERNAL_ALSO_ON_PUBLIC_PORT"] == "true"
    assert _egress_to_api(_named(documents, "NetworkPolicy", "tranibor-runner-egress")) == {PUBLIC, INTERNAL}


def test_an_internal_port_of_zero_renders_the_single_listener_of_before() -> None:
    documents = _documents("global.internalApiPort=0")
    api = _api_container(documents)
    assert [p["name"] for p in api["ports"]] == ["http"]
    assert "TRANIBOR_INTERNAL_PORT" not in _env(api)
    assert _env(api)[CALLBACK] == f"http://tranibor-api:{PUBLIC}"
    assert _egress_to_api(_named(documents, "NetworkPolicy", "tranibor-runner-egress")) == {PUBLIC}
    assert not [d for d in documents if d["metadata"]["name"] == "tranibor-api-ingress"]
    assert "internal" not in {
        p["name"] for p in _named(documents, "Service", "tranibor-api")["spec"]["ports"]
    }


def test_extra_env_cannot_shadow_the_listener() -> None:
    command = ["helm", "template", RELEASE, str(CHART), "--set-json"]
    value = 'global.extraEnv=[{"name":"TRANIBOR_INTERNAL_PORT","value":"9"}]'
    rendered = subprocess.run([*command, value], capture_output=True, text=True, check=False)
    assert rendered.returncode != 0
    assert "global.internalApiPort" in rendered.stderr
