"""The egress proxy's own policy selects the proxy's pods.

A project's runners namespace denies all egress (`default-deny-egress`); `tranibor-egress-out` lifts it for
the proxy alone, to the public web ports and the resolver. Provisioning labels the proxy's pods with the
former value of `app.kubernetes.io/name` for ADR 0226's window, and the policy selected only the new one: it
selected no pod, and the proxy reached neither the Internet nor DNS in a namespace provisioned since 0.30.0.
"""

from __future__ import annotations

from typing import Any

import yaml
from tranibor_contracts import ProjectConfig
from tranibor_contracts.delivery import ProjectDelivery, RepoConfig
from tranibor_core import load_preset
from tranibor_orchestrator.gitops import EGRESS_NAME, render_project_manifests


def _documents() -> list[dict[str, Any]]:
    config = ProjectConfig(
        slug="billing",
        org="northwind",
        delivery=ProjectDelivery(repo=RepoConfig(url="https://github.com/northwind/billing.git")),
    )
    files = render_project_manifests(
        "billing", config, load_preset("team"), org_allow_domains=["api.github.com"]
    )
    return [doc for text in files.values() for doc in yaml.safe_load_all(text) if doc]


def _selects(selector: dict[str, Any], labels: dict[str, str]) -> bool:
    """Kubernetes' label selector semantics: `matchLabels`, and the `In`, `NotIn`, `Exists` expressions."""
    if any(labels.get(key) != value for key, value in selector.get("matchLabels", {}).items()):
        return False
    for expression in selector.get("matchExpressions", []):
        key, operator = expression["key"], expression["operator"]
        if operator == "In" and labels.get(key) not in expression["values"]:
            return False
        if operator == "NotIn" and labels.get(key) in expression["values"]:
            return False
        if operator == "Exists" and key not in labels:
            return False
    return True


def test_the_proxy_policy_selects_the_pods_of_the_proxy_deployment() -> None:
    documents = _documents()
    [proxy] = [d for d in documents if d["kind"] == "Deployment" and d["metadata"]["name"] == EGRESS_NAME]
    [policy] = [
        d for d in documents if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == f"{EGRESS_NAME}-out"
    ]
    assert proxy["metadata"]["namespace"] == policy["metadata"]["namespace"]
    pod_labels = proxy["spec"]["template"]["metadata"]["labels"]
    assert _selects(policy["spec"]["podSelector"], pod_labels), (policy["spec"]["podSelector"], pod_labels)


def test_the_proxy_policy_selects_nothing_but_the_proxy() -> None:
    """Lifting the deny for every pod of the namespace would hand the runners the Internet."""
    documents = _documents()
    [policy] = [
        d for d in documents if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == f"{EGRESS_NAME}-out"
    ]
    selector = policy["spec"]["podSelector"]
    assert selector, "an empty selector selects every pod of the namespace"
    for document in documents:
        if document["kind"] != "Deployment" or document["metadata"]["name"] == EGRESS_NAME:
            continue
        labels = document["spec"]["template"]["metadata"].get("labels", {})
        assert not _selects(selector, labels), document["metadata"]["name"]
