# SPDX-License-Identifier: Apache-2.0
"""A policy's diff bounds by work item size, the files the count leaves out, and the bound a stage input
tells the agent (`delivery.scope.max_diff_*`, `delivery.scope.diff_exclude`, `delivery.diff_bound`).

A plain number keeps its meaning for every size, and a policy or a stage input that does not use the new
keys is written byte for byte as before."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from pydantic import ValidationError
from tranibor_contracts import Policy, StageInput, load_schema
from tranibor_contracts.delivery import (
    DEFAULT_DIFF_EXCLUDE,
    DiffBound,
    DiffBounds,
    bound_for_size,
    declared_bound,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "schemas" / "examples"
POLICY: dict[str, Any] = {"metadata": {"name": "default", "version": 1}}


def _policy(scope: dict[str, Any]) -> Policy:
    return Policy.model_validate({**POLICY, "delivery": {"scope": scope}})


def test_a_plain_number_holds_for_every_size() -> None:
    bounds = _policy({"max_diff_files": 7, "max_diff_lines": 70}).delivery.scope
    sizes = ("S", "M", "L", "XL", None)
    assert {size: bounds.for_size(size) for size in sizes} == dict.fromkeys(sizes, (7, 70))
    assert DiffBounds().for_size("XL") == (60, 3000), "the platform's bounds when the policy writes none"


def test_a_table_by_size_is_read_as_a_budget_by_size() -> None:
    """The size's entry; no size, or a size the table leaves out, takes `M`, else the platform's bound:
    what `PolicyEngine.budget_ticket` does with `budgets.ticket_usd`."""
    bounds = _policy({"max_diff_lines": {"S": 800, "M": 1500, "L": 4000}, "max_diff_files": {"L": 90}})
    scope = bounds.delivery.scope
    assert scope.for_size("S") == (60, 800)
    assert scope.for_size("L") == (90, 4000)
    assert scope.for_size("XL") == (60, 1500), "a size left out takes M"
    assert scope.for_size(None) == (60, 1500), "a work item without a size takes M"
    assert bound_for_size({"L": 4000}, "S", 3000) == 3000, "no M: the platform's bound"


def test_the_schema_and_the_model_read_a_table_by_size_alike() -> None:
    schema = load_schema("policy.schema.json")
    solo = json.loads((EXAMPLES / "policy.solo.json").read_text(encoding="utf-8"))
    good = {**solo, "delivery": {"scope": {"max_diff_lines": {"S": 800, "XL": 9000}, "diff_exclude": []}}}
    jsonschema.validate(good, schema)
    assert Policy.model_validate(good).delivery.scope.max_diff_lines == {"S": 800, "XL": 9000}
    for bad in ({"XXL": 10}, {"L": 0}, {"L": "many"}, 0):
        document = {**solo, "delivery": {"scope": {"max_diff_lines": bad}}}
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(document, schema)
        with pytest.raises(ValidationError):
            Policy.model_validate(document)


def test_a_policy_that_does_not_use_the_new_keys_is_written_as_before() -> None:
    dumped = _policy({"max_diff_files": 7, "max_diff_lines": 70}).model_dump(mode="json", exclude_none=True)
    assert dumped["delivery"]["scope"] == {"max_diff_files": 7, "max_diff_lines": 70}


def test_generated_files_are_left_out_by_default_and_a_policy_may_say_otherwise() -> None:
    assert DiffBounds().excluded() == list(DEFAULT_DIFF_EXCLUDE)
    assert "**/uv.lock" in DEFAULT_DIFF_EXCLUDE and "**/package-lock.json" in DEFAULT_DIFF_EXCLUDE
    assert _policy({"diff_exclude": []}).delivery.scope.excluded() == []
    assert _policy({"diff_exclude": ["gen/**"]}).delivery.scope.excluded() == ["gen/**"]


def test_a_declaration_s_numbers_win_and_each_number_names_its_source() -> None:
    policy = (60, 4000)
    assert declared_bound({}, policy, "L") == (60, 4000, "policy", "policy")
    assert declared_bound({"files": 60, "lines": 3000}, policy, "L") == (60, 3000, "workflow", "workflow")
    assert declared_bound({"lines": 3000}, policy, "L") == (60, 3000, "policy", "workflow")
    assert declared_bound({"files": 0}, policy, "L") == (0, 100_000, "workflow", "workflow")
    sized = {"files": 60, "lines": {"S": 800, "L": 4000}}
    assert declared_bound(sized, policy, "L")[:2] == (60, 4000)
    assert declared_bound(sized, policy, "S")[:2] == (60, 800)


def test_a_stage_input_may_tell_the_bound_and_is_unchanged_without_it() -> None:
    document = json.loads((EXAMPLES / "stage-input.example.json").read_text(encoding="utf-8"))
    schema = load_schema("stage-input.schema.json")
    assert "diff_bound" not in StageInput.model_validate(document).model_dump(mode="json")["delivery"]
    bound = DiffBound(files=60, lines=4000, size="L", exclude=["**/uv.lock"]).model_dump(mode="json")
    document["delivery"]["diff_bound"] = bound
    jsonschema.validate(document, schema)
    assert StageInput.model_validate(document).model_dump(mode="json")["delivery"]["diff_bound"] == bound
    document["delivery"]["diff_bound"] = {**bound, "size": "XXL"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, schema)
    with pytest.raises(ValidationError):
        StageInput.model_validate(document)
