"""S40-05: a platform default is claimed only for what the deployment really provides."""

from __future__ import annotations

import pytest
from tranibor_adapters import deployment_default_type


def test_the_runtime_is_the_deployment_s_executor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_EXECUTOR_KIND", "k8s_job")
    assert deployment_default_type("runtime") == "k8s_job"


def test_the_gateway_is_the_deployment_s_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_GATEWAY_TYPE", "litellm")
    assert deployment_default_type("gateway") == "litellm"


def test_the_memory_follows_its_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANIBOR_MEMORY_URL", raising=False)
    assert deployment_default_type("memory") == "lexical"
    monkeypatch.setenv("TRANIBOR_MEMORY_URL", "http://ecphoria:8432")
    assert deployment_default_type("memory") == "ecphoria"


@pytest.mark.parametrize("kind", ["cd", "ci", "notify", "tracker", "scm", "identity", "documents"])
def test_nothing_else_is_provided_by_a_deployment(kind: str) -> None:
    """`argocd` built with an empty configuration has no GitOps repository and no token: it is not a CD."""
    assert deployment_default_type(kind) is None


def test_the_memory_built_for_a_project_is_the_one_the_console_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The personal bundle runs no Ecphoria and sets no `TRANIBOR_MEMORY_URL`: the console said `lexical` while
    # the project was built an Ecphoria client of a cluster's host, refused by the runs' egress (#3011).
    from tranibor_adapters import registry
    from tranibor_adapters.memory.ecphoria import EcphoriaMemory
    from tranibor_adapters.memory.lexical import LexicalMemory
    from tranibor_adapters.registry import AdapterSet, default_type

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.delenv("TRANIBOR_MEMORY_URL", raising=False)
    # What the default memory is built with: the platform's view (`org: "*"`), without which the API's lexical
    # memory (`attach_lexical_memory`, registered in the same process by another test) refuses to build.
    seen: list[dict[str, object]] = []

    def lexical(cfg: dict[str, object]) -> LexicalMemory:
        seen.append(cfg)
        return LexicalMemory()

    monkeypatch.setitem(registry._REGISTRY, ("memory", "lexical"), lexical)
    assert default_type("memory") == deployment_default_type("memory") == "lexical"
    assert isinstance(AdapterSet.from_connectors({}).memory, LexicalMemory)
    assert seen[-1].get("org") == registry.EVERY_ORG
    monkeypatch.setenv("TRANIBOR_MEMORY_URL", "http://ecphoria:8432")
    assert default_type("memory") == deployment_default_type("memory") == "ecphoria"
    built = AdapterSet.from_connectors({}).memory
    assert isinstance(built, EcphoriaMemory)
    # A project that names its memory keeps it, whatever the deployment provides.
    monkeypatch.delenv("TRANIBOR_MEMORY_URL")
    named = {"memory": {"type": "ecphoria", "config": {"base_url": "http://mine:8432"}}}
    assert isinstance(AdapterSet.from_connectors(named).memory, EcphoriaMemory)
