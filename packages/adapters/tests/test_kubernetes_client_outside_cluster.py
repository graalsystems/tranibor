"""S89-32: a process outside a cluster builds a Kubernetes client it may never call.

A project's `ci` slot defaults to Tekton (the software-delivery plugin), so loading any project builds a
`KubernetesClient`. Its CA was the pod's service-account file, which httpx opens when the client is built:
a personal installation's worker, which runs in no cluster, failed every `load_context` with
`FileNotFoundError` and the owner's request stayed `inbox`.
"""

from __future__ import annotations

import pathlib

import certifi
import pytest
from tranibor_adapters.executor import tekton
from tranibor_adapters.executor.tekton import KubernetesClient
from tranibor_adapters.registry import AdapterSet, _declared_slots, default_memory_type


@pytest.fixture
def outside_a_cluster(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.setattr(
        tekton, "IN_CLUSTER_CA", str(tmp_path / "no-service-account" / "ca.crt"), raising=False
    )


@pytest.mark.usefixtures("outside_a_cluster")
def test_outside_a_cluster_the_client_is_built_and_verifies_against_the_system_s_authorities() -> None:
    client = KubernetesClient()
    assert client.verify is True, "verification is never turned off for a missing file"


def test_in_a_cluster_the_pod_s_authority_is_the_one_verified(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tekton, "IN_CLUSTER_CA", certifi.where())
    assert KubernetesClient().verify == certifi.where()


@pytest.mark.usefixtures("outside_a_cluster")
def test_what_the_caller_gives_is_kept() -> None:
    assert KubernetesClient(verify=False).verify is False
    assert KubernetesClient(verify=certifi.where()).verify == certifi.where()


@pytest.mark.usefixtures("outside_a_cluster")
def test_a_project_without_connectors_loads_its_adapters_outside_a_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What the personal installation's worker does on `load_context`, with the platform's real adapters."""
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    # As `load_context` hands it: the deployment's memory, seen from every organisation (`*`).
    adapters = AdapterSet.from_connectors({"memory": {"type": default_memory_type(), "config": {"org": "*"}}})
    if "ci" not in _declared_slots():
        return  # the core alone (CI's `core-without-plugins`): no slot defaults to Tekton, and it loads
    assert type(adapters.extra["ci"]).__name__ == "TektonCi", "the real default, not a fake"
