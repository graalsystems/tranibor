# SPDX-License-Identifier: Apache-2.0
"""ADR 0255: a reasoning effort on a workflow step, read the same by the schema and the model."""

from __future__ import annotations

import copy
from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema.exceptions import ValidationError as SchemaError
from pydantic import ValidationError
from tranibor_contracts import EFFORTS, ModelRef, Workflow

from .test_contracts import _load
from .test_decision_contract import _validator


def _with_effort(step: str, value: Any) -> dict[str, Any]:
    """The default workflow, whose first agent actor (or a decision actor) carries `effort`."""
    document = copy.deepcopy(_load("workflow.default-simple.json"))
    actor = next(a for a in document["actors"].values() if a["type"] == "agent")
    if step == "decision":
        actor = {
            "type": "decision",
            "role": "route_ticket",
            "state": ["title"],
            "questions": {"urgent": {"type": "yes_no", "instructions": "Must it be handled today?"}},
        }
        document["actors"]["router"] = actor
        document["transitions"][0]["by"] = "router"
    actor["effort"] = value
    return document


def _errors(document: dict[str, Any]) -> list[SchemaError]:
    return list(_validator("workflow.schema.json").iter_errors(document))


def test_the_scale_is_the_adr_s() -> None:
    assert EFFORTS == ("auto", "low", "medium", "high", "max")


@pytest.mark.parametrize("step", ["agent", "decision"])
@pytest.mark.parametrize("value", EFFORTS)
def test_a_step_with_a_known_effort_validates(step: str, value: str) -> None:
    document = _with_effort(step, value)
    assert not _errors(document)
    Workflow.model_validate(document)


@pytest.mark.parametrize("step", ["agent", "decision"])
def test_a_step_with_an_unknown_effort_is_refused_with_its_path(step: str) -> None:
    document = _with_effort(step, "huge")
    # The schema's `oneOf` over the actors stops its path at the actor; the model, which the API and the
    # CLI validate with, names the field.
    assert _errors(document)
    with pytest.raises(ValidationError) as caught:
        Workflow.model_validate(document)
    paths = [error["loc"] for error in caught.value.errors()]
    assert any(loc[0] == "actors" and loc[-1] == "effort" for loc in paths), paths


def test_a_step_without_effort_keeps_its_stored_form() -> None:
    document = _load("workflow.default-simple.json")
    assert "effort" not in Workflow.model_validate(document).model_dump(mode="json", exclude_none=True).get(
        "actors", {}
    ).get("developer", {})


def test_a_model_ref_carries_the_effort_in_its_params() -> None:
    ref = ModelRef(litellm_model="platform/strong", base_url="http://gw", params={"effort": "high"})
    assert ref.params["effort"] == "high"
    with pytest.raises(ValidationError):
        ModelRef(litellm_model="platform/strong", base_url="http://gw", params={"effort": "huge"})


def test_the_schemas_name_the_effort() -> None:
    schema = contracts.load_schema("workflow.schema.json")
    for actor in ("agentActor", "decisionActor"):
        assert schema["$defs"][actor]["properties"]["effort"]["enum"] == list(EFFORTS)
