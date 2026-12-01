"""`metadata.requestable` (S63-60, ADR 0158 amended): optional, boolean, true when absent."""

from __future__ import annotations

from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from pydantic import ValidationError


def _workflow(**metadata: Any) -> dict[str, Any]:
    return {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {"name": "t", "version": 1, **metadata},
        "actors": {"owner": {"type": "human", "group": "po"}},
        "states": {"inbox": {"display": "Inbox"}, "done": {"display": "Done", "terminal": True}},
        "transitions": [{"id": "t1", "from": "inbox", "to": "done", "by": "owner"}],
    }


def _schema_errors(raw: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(contracts.load_schema("workflow.schema.json"))
    return [error.message for error in validator.iter_errors(raw)]


def test_a_workflow_that_does_not_say_is_requestable() -> None:
    raw = _workflow()
    assert _schema_errors(raw) == []
    metadata = contracts.Workflow.model_validate(raw).metadata
    assert metadata.requestable is None
    assert metadata.is_requestable is True


@pytest.mark.parametrize("value", [True, False])
def test_the_flag_is_accepted_by_the_schema_and_the_model(value: bool) -> None:
    raw = _workflow(requestable=value)
    assert _schema_errors(raw) == []
    metadata = contracts.Workflow.model_validate(raw).metadata
    assert metadata.requestable is value
    assert metadata.is_requestable is value


@pytest.mark.parametrize("value", ["no", 0, [], {}])
def test_a_non_boolean_is_refused_by_both(value: object) -> None:
    raw = _workflow(requestable=value)
    assert _schema_errors(raw)
    with pytest.raises(ValidationError):
        contracts.Workflow.model_validate(raw)


def test_a_stored_definition_without_the_flag_dumps_unchanged() -> None:
    dumped = contracts.Workflow.model_validate(_workflow()).model_dump(mode="json", exclude_none=True)
    assert "requestable" not in dumped["metadata"]
