"""ADR 0226 (R9b): the names a project's manifests share with the chart and the executors take `tranibor`.

Provisioning writes, in every runners' namespace, the runners' service account, the executor's Role and
its binding to the orchestrator, and the egress proxy. For the window (0.30.x and 0.31.x) the runners'
account and the proxy's Service were written under both names; since 0.32.0 only the new one is (the
executor's binding still names both orchestrator accounts: the workers run as the former one until a later
release). The platform's namespace, which the runners reach and whose orchestrator account the Role is
bound to, is the deployment's (`TRANIBOR_PLATFORM_NAMESPACE`), no longer a constant.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from tranibor_contracts import ProjectConfig
from tranibor_contracts.delivery import ProjectDelivery, RepoConfig
from tranibor_core import load_preset
from tranibor_orchestrator.gitops import (
    EGRESS_NAME,
    EGRESS_PORT,
    PLATFORM_NAMESPACE,
    render_project_manifests,
)

RUNNERS = "proj-billing-runners"


def _config() -> ProjectConfig:
    return ProjectConfig(
        slug="billing",
        org="northwind",
        delivery=ProjectDelivery(repo=RepoConfig(url="https://github.com/northwind/billing.git")),
    )


def _objects(**options: Any) -> dict[tuple[str, str], dict[str, Any]]:
    files = render_project_manifests("billing", _config(), load_preset("team"), **options)
    return {
        (doc["kind"], doc["metadata"]["name"]): doc
        for text in files.values()
        for doc in yaml.safe_load_all(text)
        if doc and "kind" in doc and "metadata" in doc
    }


def test_the_runners_account_alone_is_provisioned_without_a_token() -> None:
    """The executors name `tranibor-runner`; the former account is no longer written (0.32.0)."""
    objects = _objects()
    accounts = [name for kind, name in objects if kind == "ServiceAccount"]
    assert accounts == ["tranibor-runner"]
    sa = objects[("ServiceAccount", "tranibor-runner")]
    assert sa["metadata"]["namespace"] == RUNNERS
    assert sa["automountServiceAccountToken"] is False


def test_the_executor_no_longer_reads_service_accounts() -> None:
    """The lookup that chose between the two accounts is gone, and so is the right it needed."""
    role = _objects()[("Role", "choregos-executor")]
    assert not [r for r in role["rules"] if "serviceaccounts" in r["resources"]]


@pytest.mark.parametrize("namespace", [PLATFORM_NAMESPACE, "tranibor"])
def test_the_role_is_bound_to_both_orchestrator_accounts_of_the_platform_namespace(namespace: str) -> None:
    binding = _objects(platform_namespace=namespace)[("RoleBinding", "choregos-executor")]
    assert binding["subjects"] == [
        {"kind": "ServiceAccount", "name": "tranibor-orchestrator", "namespace": namespace},
        {"kind": "ServiceAccount", "name": "choregos-orchestrator", "namespace": namespace},
    ]


def test_the_runners_reach_the_api_in_the_platform_namespace_the_deployment_names() -> None:
    def api_namespaces(objects: dict[tuple[str, str], dict[str, Any]]) -> set[str]:
        policy = objects[("NetworkPolicy", "allow-platform-egress")]
        return {
            to["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"]
            for rule in policy["spec"]["egress"]
            if {"protocol": "TCP", "port": 8000} in rule.get("ports", [])
            for to in rule["to"]
            if "namespaceSelector" in to
        }

    assert api_namespaces(_objects()) == {PLATFORM_NAMESPACE}
    assert api_namespaces(_objects(platform_namespace="tranibor")) == {"tranibor"}


def test_the_proxy_answers_under_its_name_alone() -> None:
    objects = _objects()
    deployment = objects[("Deployment", EGRESS_NAME)]
    pods = deployment["spec"]["template"]["metadata"]["labels"]
    services = [name for kind, name in objects if kind == "Service"]
    assert services == [EGRESS_NAME], "the former Service is no longer written (0.32.0)"
    service = objects[("Service", EGRESS_NAME)]
    assert service["spec"]["selector"].items() <= pods.items()
    assert service["spec"]["ports"][0]["port"] == EGRESS_PORT
    assert pods["app.kubernetes.io/name"] == EGRESS_NAME
    # The proxy's own way out selects the pods it is meant for.
    out = objects[("NetworkPolicy", f"{EGRESS_NAME}-out")]
    assert out["spec"]["podSelector"]["matchLabels"].items() <= pods.items()


def test_the_runners_reach_the_proxy_under_its_name() -> None:
    policy = _objects()[("NetworkPolicy", "allow-platform-egress")]
    selectors = [
        to["podSelector"]
        for rule in policy["spec"]["egress"]
        if {"protocol": "TCP", "port": EGRESS_PORT} in rule.get("ports", [])
        for to in rule["to"]
        if "podSelector" in to
    ]
    assert selectors == [{"matchLabels": {"app.kubernetes.io/name": EGRESS_NAME}}]


def test_the_platform_namespace_is_a_setting_the_chart_gives(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_orchestrator.config import OrchestratorSettings

    assert OrchestratorSettings().platform_namespace == PLATFORM_NAMESPACE
    monkeypatch.setenv("TRANIBOR_PLATFORM_NAMESPACE", "tranibor")
    assert OrchestratorSettings().platform_namespace == "tranibor"
