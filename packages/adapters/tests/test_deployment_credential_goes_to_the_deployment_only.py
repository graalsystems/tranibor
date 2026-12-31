"""TRANIBOR-9: the deployment's credential is sent to the deployment's address only.

A `memory` or `gateway` connector that declares its own `base_url` brings its own secret; without one it is
built without a credential, never completed with the deployment's.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_adapters import build
from tranibor_adapters.registry import AdapterSet

DEPLOYMENT_URL = "http://deployment.test:8432"
OWN_URL = "http://own.test:8432"


@pytest.fixture(autouse=True)
def deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_ENV", "test")
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_MEMORY_URL", DEPLOYMENT_URL)
    monkeypatch.setenv("TRANIBOR_MEMORY_TOKEN", "deployment-memory-credential")
    monkeypatch.setenv("TRANIBOR_GATEWAY_URL", DEPLOYMENT_URL)
    monkeypatch.setenv("TRANIBOR_GATEWAY_MASTER_KEY", "deployment-gateway-credential")


CASES: list[tuple[str, str, str, str]] = [
    ("memory", "ecphoria", "token", "TRANIBOR_MEMORY_TOKEN"),
    ("gateway", "litellm", "master_key", "TRANIBOR_GATEWAY_MASTER_KEY"),
    ("gateway", "openai-compatible", "api_key", "TRANIBOR_GATEWAY_MASTER_KEY"),
]


def _credential(adapter: Any, field: str) -> str:
    return str(getattr(adapter, field))


@pytest.mark.parametrize(("kind", "type_name", "field", "_env"), CASES)
def test_the_deployments_credential_is_not_sent_to_another_address(
    kind: str, type_name: str, field: str, _env: str
) -> None:
    adapter = build(kind, type_name, {"base_url": OWN_URL})
    assert adapter.base_url == OWN_URL
    assert _credential(adapter, field) == ""


@pytest.mark.parametrize(("kind", "type_name", "field", "_env"), CASES)
def test_a_connector_with_its_own_address_keeps_its_own_secret(
    kind: str, type_name: str, field: str, _env: str
) -> None:
    adapter = build(kind, type_name, {"base_url": OWN_URL, field: "its-own-secret"})
    assert _credential(adapter, field) == "its-own-secret"


@pytest.mark.parametrize(("kind", "type_name", "field", "_env"), CASES)
def test_the_deployments_address_gets_the_deployments_credential(
    kind: str, type_name: str, field: str, _env: str
) -> None:
    for config in ({}, {"base_url": ""}, {"base_url": DEPLOYMENT_URL + "/"}):
        adapter = build(kind, type_name, config)
        assert _credential(adapter, field).startswith("deployment-")


@pytest.mark.parametrize(("kind", "type_name", "field", "_env"), CASES)
def test_a_stored_connector_is_built_the_same_way(kind: str, type_name: str, field: str, _env: str) -> None:
    adapters = AdapterSet.from_connectors({kind: {"type": type_name, "config": {"base_url": OWN_URL}}})
    adapter = adapters.memory if kind == "memory" else adapters.gateway
    assert _credential(adapter, field) == ""


@pytest.mark.parametrize(("kind", "type_name", "field", "_env"), CASES)
def test_a_blank_secret_sets_nothing(kind: str, type_name: str, field: str, _env: str) -> None:
    for blank in ("", None):
        own = build(kind, type_name, {"base_url": OWN_URL, field: blank})
        assert _credential(own, field) == ""
        deployment = build(kind, type_name, {field: blank})
        assert _credential(deployment, field).startswith("deployment-")


@pytest.mark.parametrize(("kind", "type_name", "field", "_env"), CASES)
def test_a_secret_with_the_deployments_own_address_is_used(
    kind: str, type_name: str, field: str, _env: str
) -> None:
    adapter = build(kind, type_name, {"base_url": DEPLOYMENT_URL, field: "its-own-secret"})
    assert _credential(adapter, field) == "its-own-secret"
