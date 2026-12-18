# SPDX-License-Identifier: Apache-2.0
"""A recipe's `tools` (ADR 0334 §1, S102-02): `{connector, operations}` within their bounds, and a recipe kept
before them still loads."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from tranibor_core.make import (
    MAX_TOOL_CALLS,
    MAX_TOOL_CONNECTORS,
    MAX_TOOL_OPERATIONS,
    Recipe,
    recipe_tools,
    tool_names,
)

DIGEST = "sha256:" + "a" * 64
#: A recipe as S97-08 kept it, before `tools` existed.
KEPT = {
    "version": 1,
    "question": "A page of the totals",
    "script": "print(1)",
    "script_digest": DIGEST,
    "inputs": [],
    "image": "registry.test/tranibor-make@" + DIGEST,
    "image_digest": DIGEST,
    "work_item_id": "wi-1",
    "run_id": "run-1",
    "output": "totals.html",
}


def test_a_recipe_kept_before_tools_still_loads_and_names_none() -> None:
    recipe = Recipe.model_validate(KEPT)
    assert recipe.tools == []
    assert Recipe.model_validate(recipe.model_dump(mode="json")) == recipe


def test_a_recipe_names_operations_and_they_are_called_by_their_tool_names() -> None:
    tools = [
        {"connector": "ledger", "operations": ["list_expenses", "get_card"]},
        {"connector": "target", "operations": ["find"]},
    ]
    recipe = Recipe.model_validate({**KEPT, "tools": tools})
    assert tool_names(recipe.tools) == ["ledger__list_expenses", "ledger__get_card", "target__find"]
    assert recipe_tools(tools) == recipe.tools and recipe_tools(None) == []


def test_the_bounds_of_adr_0334() -> None:
    assert (MAX_TOOL_CONNECTORS, MAX_TOOL_OPERATIONS, MAX_TOOL_CALLS) == (8, 32, 2_000)
    nine = [{"connector": f"c{i}", "operations": ["read"]} for i in range(MAX_TOOL_CONNECTORS + 1)]
    many = [{"connector": f"c{i}", "operations": [f"op{j}" for j in range(5)]} for i in range(7)]
    assert sum(len(t["operations"]) for t in many) == 35
    refused: list[Any] = [
        nine,
        many,
        [{"connector": "ledger", "operations": ["a"]}, {"connector": "ledger", "operations": ["b"]}],
        [{"connector": "ledger", "operations": ["a", "a"]}],
        [{"connector": "ledger", "operations": []}],
        [{"connector": "led__ger", "operations": ["a"]}],
        [{"connector": "ledger", "operations": ["a b"]}],
        [{"connector": "ledger", "operations": ["a"], "extra": True}],
        "ledger__list_expenses",
    ]
    for value in refused:
        with pytest.raises(ValueError):
            recipe_tools(value)
    with pytest.raises(ValidationError):
        Recipe.model_validate({**KEPT, "tools": nine})
    assert len(tool_names(recipe_tools(nine[:MAX_TOOL_CONNECTORS]))) == MAX_TOOL_CONNECTORS
