"""`parallel:` (S101-05, ADR 0330): the schema and the model read a group alike, and refuse the same."""

from __future__ import annotations

from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from pydantic import ValidationError


def _workflow(parallel: Any) -> dict[str, Any]:
    return {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {"name": "t", "version": 1},
        "actors": {"a": {"type": "agent", "role": "review"}, "b": {"type": "agent", "role": "review"}},
        "states": {"start": {"display": "Start"}, "met": {"display": "Met", "terminal": True}},
        "transitions": [
            {"id": "one", "from": "start", "to": "met", "by": "a"},
            {"id": "two", "from": "start", "to": "met", "by": "b"},
        ],
        "parallel": parallel,
    }


def _schema_errors(raw: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(contracts.load_schema("workflow.schema.json"))
    return [error.message for error in validator.iter_errors(raw)]


def test_a_group_is_read_by_both() -> None:
    raw = _workflow([{"from": "start", "steps": ["one", "two"], "join": "met"}])
    assert _schema_errors(raw) == []
    workflow = contracts.Workflow.model_validate(raw)
    assert workflow.parallel is not None
    group = workflow.parallel[0]
    assert (group.from_, group.steps, group.join) == ("start", ["one", "two"], "met")
    assert workflow.parallel_group(workflow.transitions[1]) is group


@pytest.mark.parametrize(
    "parallel",
    [
        [],
        [{"from": "start", "steps": ["one"], "join": "met"}],
        [{"from": "start", "steps": ["one", "one"], "join": "met"}],
        [{"from": "start", "steps": ["a", "b", "c", "d", "e"], "join": "met"}],
        [{"from": "start", "steps": ["one", "two"]}],
        [{"from": "start", "steps": ["one", "two"], "join": "met", "wait": "all"}],
    ],
)
def test_a_malformed_group_is_refused_by_both(parallel: Any) -> None:
    raw = _workflow(parallel)
    assert _schema_errors(raw)
    with pytest.raises(ValidationError):
        contracts.Workflow.model_validate(raw)


def test_the_schema_and_the_model_declare_the_same_fields() -> None:
    node = contracts.load_schema("workflow.schema.json")["$defs"]["parallelGroup"]
    aliases = {field.alias or name for name, field in contracts.ParallelGroup.model_fields.items()}
    assert set(node["properties"]) == aliases
    assert set(node["required"]) == aliases


def test_a_stored_definition_without_groups_dumps_unchanged() -> None:
    raw = _workflow(None)
    del raw["parallel"]
    dumped = contracts.Workflow.model_validate(raw).model_dump(mode="json", exclude_none=True, by_alias=True)
    assert "parallel" not in dumped
