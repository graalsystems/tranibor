"""The rules of an argument constraint that need no database (S60-06, ADR 0128)."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_core.argument_grants import (
    condition_match,
    conditional_policy,
    constraint_error,
    interpolate,
    narrowed,
    properties_named,
    violation,
)

ONLY_SHOP = {"properties": {"name": {"const": "shop"}}, "required": ["name"]}


def test_a_call_inside_the_constraint_passes_and_outside_names_the_path() -> None:
    assert violation(ONLY_SHOP, {"name": "shop", "revision": "main"}) is None
    path, message = violation(ONLY_SHOP, {"name": "billing"}) or ("", "")
    assert path == "/name" and "shop" in message
    assert (violation(ONLY_SHOP, {}) or ("",))[0] == "/", "a missing required argument is at the root"


def test_only_project_is_a_placeholder_and_only_in_values() -> None:
    schema = {"properties": {"{project}": {"const": "{project}-prod"}}, "enum": ["{org}", ["{project}"]]}
    assert interpolate(schema, "iris") == {
        "properties": {"{project}": {"const": "iris-prod"}},
        "enum": ["{org}", ["iris"]],
    }


@pytest.mark.parametrize(
    "schema",
    [
        {"$ref": "https://example.test/s.json"},
        {"properties": {"a": {"$dynamicRef": "#x"}}},
        {"allOf": [{"$id": "https://example.test/x"}]},
        {"type": 12},
        {"properties": {"a": {"const": "x" * 9000}}},
    ],
)
def test_what_the_platform_does_not_read_is_refused(schema: dict[str, object]) -> None:
    assert constraint_error(schema)


def test_a_constraint_names_its_properties_through_the_combinators() -> None:
    schema = {
        "properties": {"a": {}},
        "required": ["b"],
        "anyOf": [{"required": ["c"]}, {"allOf": [{"required": ["d"]}]}],
    }
    assert properties_named(schema) == {"a", "b", "c", "d"}
    assert constraint_error(ONLY_SHOP) is None


def test_the_announced_schema_is_the_operations_and_every_bound() -> None:
    base = {"type": "object", "properties": {"name": {"type": "string"}}}
    assert narrowed(base, []) == base
    assert narrowed(None, []) == {"type": "object"}
    assert narrowed(base, [ONLY_SHOP]) == {"type": "object", "allOf": [base, ONLY_SHOP]}


PAYMENT = {"not": {"properties": {"amount": {"type": "number", "maximum": 1000}}, "required": ["amount"]}}


@pytest.mark.parametrize(
    ("arguments", "path"),
    [({"amount": "50"}, "/amount"), ({"amount": 1500}, "/amount"), ({}, "/amount"), ({"amount": 50}, None)],
)
def test_a_condition_written_as_not_free_fails_toward_a_person(
    arguments: dict[str, Any], path: str | None
) -> None:
    """ADR 0250 §2: only a call that positively satisfies what was written as free is free."""
    assert condition_match(PAYMENT, arguments) == path


def test_a_property_the_call_omits_matches() -> None:
    """`properties` hold vacuously: `{env: {const: prod}}` matches a call without `env`, named as absent."""
    prod = {"properties": {"env": {"const": "prod"}}}
    assert condition_match(prod, {}) == "/env"
    assert condition_match(prod, {"env": "prod"}) == "/env"
    assert condition_match(prod, {"env": "staging"}) is None


def test_a_condition_that_cannot_be_evaluated_asks_a_person() -> None:
    assert condition_match({"type": "no-such-type"}, {"a": 1}) == "/"


def test_each_level_only_adds_a_person_and_a_decided_policy_is_not_judged() -> None:
    prod = {"properties": {"env": {"const": "prod"}}}
    staging = {"properties": {"env": {"const": "staging"}}}
    levels = [("organisation", staging), ("agent", prod)]
    asked = ("approval", {"level": "agent", "path": "/env"})
    assert conditional_policy("allowed", levels, {"env": "prod"}) == asked
    assert conditional_policy("allowed", levels, {"env": "dev"}) == ("allowed", None)
    assert conditional_policy("forbidden", levels, {"env": "prod"}) == ("forbidden", None)
    assert conditional_policy("approval", levels, {"env": "dev"}) == ("approval", None)
