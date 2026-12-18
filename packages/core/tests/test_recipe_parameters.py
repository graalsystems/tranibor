# SPDX-License-Identifier: Apache-2.0
"""A recipe's parameters are a form, a table included (ADR 0334 §5, S102-05).

The contract (`recipe-parameters.schema.json`) and the platform's reading (`read_parameters`) say the same:
every declaration accepted here validates against the schema, and every refusal the schema can express is the
schema's too. Values are checked against what is declared, with a sentence that names the parameter, the row
and the column and never repeats a value. Changing a value changes neither the script nor its digest.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from tranibor_core.make import Recipe
from tranibor_core.recipe_parameters import (
    MAX_COLUMNS,
    MAX_PARAMETERS,
    MAX_ROWS,
    OptionsFrom,
    ParametersError,
    checked,
    params_problem,
    read_parameters,
)

SCHEMA = Draft202012Validator(contracts.load_schema("recipe-parameters.schema.json"))
EXAMPLE: dict[str, Any] = json.loads(
    (contracts.schemas_dir() / "examples" / "recipe-parameters.example.json").read_text(encoding="utf-8")
)
VALUES: dict[str, Any] = {
    "since": "2026-12-01",
    "cards": ["card-a", "card-b"],
    "mapping": [{"category": "fuel", "kind": "travel"}, {"category": "meals", "kind": "food", "rate": 10}],
}
SCRIPT = "import json\nprint(json.load(open('params.json')))\n"


def _changed(path: list[Any], value: Any) -> dict[str, Any]:
    """The contract's example with the value at `path` replaced (`...` removes it)."""
    declared = copy.deepcopy(EXAMPLE)
    target: Any = declared
    for key in path[:-1]:
        target = target[key]
    if value is ...:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return declared


def _columns(count: int) -> dict[str, Any]:
    return {f"c{i}": {"type": "string"} for i in range(count)}


def test_the_contracts_example_is_read_parameter_by_parameter() -> None:
    assert SCHEMA.is_valid(EXAMPLE)
    read = read_parameters(EXAMPLE)
    assert [(p.name, p.kind, p.required) for p in read.parameters] == [
        ("since", "date", True),
        ("cards", "list", False),
        ("dry_run", "boolean", False),
        ("mapping", "table", False),
    ]
    mapping = read.parameter("mapping")
    assert mapping is not None and mapping.max_items == MAX_ROWS and mapping.title == "Category to kind"
    assert [c.field.name for c in mapping.columns] == ["category", "kind", "rate"]
    assert read.options_from("mapping", "kind") == OptionsFrom("target", "list_kinds")
    assert read.options_from("mapping", "category") is None
    assert params_problem(read, VALUES) is None


@pytest.mark.parametrize(
    ("declared", "said"),
    [
        (
            _changed(["properties", "mapping", "items", "properties"], _columns(MAX_COLUMNS + 1)),
            "a table has at most 8",
        ),
        (_changed(["properties", "mapping", "maxItems"], MAX_ROWS + 1), "200 rows at most"),
        (_changed(["properties", "cards", "maxItems"], 201), "200 values at most"),
        (
            {
                "type": "object",
                "properties": {f"p{i}": {"type": "boolean"} for i in range(MAX_PARAMETERS + 1)},
            },
            "at most 20",
        ),
        (
            _changed(
                ["properties", "mapping", "items", "properties", "nested"],
                {"type": "array", "items": {"type": "string"}},
            ),
            "a table holds no list",
        ),
        (
            _changed(
                ["properties", "mapping", "items", "properties", "rate", "options_from"],
                {"connector": "target", "operation": "list_kinds"},
            ),
            "a string column's",
        ),
        (
            _changed(
                ["properties", "mapping", "items", "properties", "kind", "options_from"],
                {"connector": "target", "operation": "list_kinds", "arguments": {}},
            ),
            "nothing else",
        ),
        (
            _changed(["properties", "since", "options_from"], {"connector": "target", "operation": "x"}),
            "a column's",
        ),
        (_changed(["properties", "cards", "items"], {"type": "number"}), "a list holds strings"),
        (_changed(["properties", "dry_run", "default"], True), "not a keyword of a boolean"),
        (_changed(["properties", "dry_run", "type"], "object"), "holds no object"),
        (_changed(["additionalProperties"], True), "`false` or left out"),
    ],
)
def test_a_declaration_outside_the_subset_is_refused_by_both(declared: dict[str, Any], said: str) -> None:
    assert not SCHEMA.is_valid(declared), "the contract refuses it too"
    with pytest.raises(ParametersError, match=said) as refused:
        read_parameters(declared)
    assert "recipe's parameters" in str(refused.value)


def test_what_the_schema_cannot_say_the_platform_refuses() -> None:
    with pytest.raises(ParametersError, match="`required` names `nope`"):
        read_parameters(_changed(["required"], ["nope"]))
    with pytest.raises(ParametersError, match="above `maximum`"):
        read_parameters(_changed(["properties", "mapping", "items", "properties", "rate", "minimum"], 500))


@pytest.mark.parametrize(
    ("values", "said"),
    [
        (
            {**VALUES, "mapping": [{"category": "fuel", "kind": "travel"}] * (MAX_ROWS + 1)},
            "201 rows, and at most 200",
        ),
        ({"cards": []}, "`since` is required"),
        ({**VALUES, "extra": 1}, "`extra` is not a parameter"),
        ({**VALUES, "since": "18/12/2026"}, "`since` is a date"),
        ({**VALUES, "cards": "card-a"}, "`cards` is a list"),
        ({**VALUES, "mapping": {"category": "fuel"}}, "is a table"),
        ({**VALUES, "mapping": [{"category": "fuel"}]}, "`mapping`, row 1: `kind` is required"),
        (
            {**VALUES, "mapping": [VALUES["mapping"][0], {"category": "x", "kind": "y", "rate": 500}]},
            "row 2: `rate` is at most 100",
        ),
        ({**VALUES, "mapping": [{"category": "x", "kind": "y", "other": 1}]}, "`other` is not a column"),
    ],
)
def test_values_outside_the_form_are_refused_naming_where(values: dict[str, Any], said: str) -> None:
    problem = params_problem(read_parameters(EXAMPLE), values)
    assert problem is not None and said in problem
    assert "18/12/2026" not in problem, "the sentence never repeats a value"


def _recipe(params: dict[str, Any], parameters: dict[str, Any] | None = EXAMPLE) -> Recipe:
    return Recipe(
        question="The week's lines",
        script=SCRIPT,
        script_digest="sha256:" + hashlib.sha256(SCRIPT.encode()).hexdigest(),
        image="registry.test/make@sha256:" + "a" * 64,
        work_item_id="w-1",
        run_id="r-1",
        output="week.html",
        parameters=parameters,
        params=params,
    )


def test_changing_a_value_changes_neither_the_script_nor_its_digest() -> None:
    before = _recipe(VALUES)
    after = _recipe({**VALUES, "since": "2026-12-08"})
    assert (before.script, before.script_digest) == (after.script, after.script_digest)
    assert after.params["since"] == "2026-12-08"


def test_a_recipe_whose_values_do_not_fit_its_form_is_refused() -> None:
    with pytest.raises(ValidationError, match="`since` is required"):
        _recipe({})
    with pytest.raises(ValidationError, match="declares none"):
        _recipe({"since": "2026-12-01"}, parameters=None)
    assert _recipe({}, parameters=None).parameters is None, "a recipe without a form, as before"
    assert checked(None, None) == (None, {})
