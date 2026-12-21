# SPDX-License-Identifier: Apache-2.0
"""The route prefixes the deployment's gateway uses for a provider's models (ADR 0350).

A gateway that serves a provider declares one wildcard route per prefix (`openrouter/*`), and the models
reach it as `<prefix>/<id>`. The prefix is the first path segment of a model's name, so this is the one
place that says which prefixes belong to which provider kind: the adapter that names a provider's models,
the provider test and the gateway sync all read it here.

A later prefix of the same kind (a second route that sends the same models with other provider
preferences) is one more string in the kind's tuple: `openrouter-zdr` sends the aggregator's models with the
demand to reach only endpoints that keep nothing, which the guard forces (S106-21). `llm_guardrail.py` cannot
import this file (it is copied into the gateway image), so a test keeps its two constants in agreement.
"""

from __future__ import annotations

#: Each provider kind that a gateway can serve, with the prefixes of its routes. The first is the one the
#: provider's own adapter names its models with.
PROVIDER_ROUTE_PREFIXES: dict[str, tuple[str, ...]] = {
    "openrouter": ("openrouter", "openrouter-zdr"),
}


def route_prefixes(kind: str) -> tuple[str, ...]:
    """The route prefixes of a provider kind; empty for a kind no gateway route serves."""
    return PROVIDER_ROUTE_PREFIXES.get(kind, ())


def all_route_prefixes() -> frozenset[str]:
    """Every prefix of every kind: the names under one of them belong to a provider's own sync."""
    return frozenset(prefix for prefixes in PROVIDER_ROUTE_PREFIXES.values() for prefix in prefixes)


def is_under_route_prefix(model_name: str, prefixes: frozenset[str] | None = None) -> bool:
    """Whether a model's name sits under a provider route (`<prefix>/…`, wildcard included)."""
    head, sep, _ = model_name.partition("/")
    return bool(sep) and head in (all_route_prefixes() if prefixes is None else prefixes)
