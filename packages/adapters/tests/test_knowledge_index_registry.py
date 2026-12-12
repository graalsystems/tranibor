"""The `knowledge-index` kind in the registry: the real type, and the fake under fakes (ADR 0291)."""

from __future__ import annotations

import pytest
from tranibor_adapters import registry
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.fakes.knowledge_index import FakeKnowledgeIndex, fake_knowledge_index
from tranibor_adapters.knowledge_index.ecphoria import EcphoriaKnowledgeIndex


def test_the_spec_declares_the_connection_and_its_secret() -> None:
    spec = registry.spec_of("knowledge-index", "ecphoria")
    assert spec is not None
    assert spec.secret_fields == ("token",) and spec.capabilities == ("knowledge-index",)
    schema = spec.config_schema
    base_url = schema["properties"]["base_url"]
    assert (base_url["type"], base_url["format"]) == ("string", "uri") and base_url["description"]
    assert schema["required"] == ["base_url"]
    # The form says what the token must be next to the tenant: the secret itself is never a setting.
    assert "role `service`" in schema["properties"]["tenant"]["description"]
    assert "token" not in schema["properties"]
    assert ("knowledge-index", "ecphoria", spec) in registry.connector_types()
    assert registry.available("knowledge-index") == ["ecphoria", "fake"]


def test_the_real_type_is_built_without_fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    built = registry.build(
        "knowledge-index", "ecphoria", {"base_url": "https://idx.test/", "token": "t", "tenant": "acme"}
    )
    assert isinstance(built, EcphoriaKnowledgeIndex)
    assert (built.base_url, built.token, built.tenant) == ("https://idx.test", "t", "acme")


def test_the_real_type_refuses_a_missing_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    with pytest.raises(ConfigurationError, match="base_url"):
        registry.build("knowledge-index", "ecphoria", {})


def test_under_fakes_the_type_is_swapped_for_the_shared_fake(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_FAKES", "1")
    built = registry.build("knowledge-index", "ecphoria", {"base_url": "https://idx.test"})
    assert isinstance(built, FakeKnowledgeIndex) and built is fake_knowledge_index()
    assert registry.build("knowledge-index", "ecphoria", {}) is built, "no URL needed under fakes"
