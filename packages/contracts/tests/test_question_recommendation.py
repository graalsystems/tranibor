# SPDX-License-Identifier: Apache-2.0
"""A question's recommended option is one of its options, and always comes with its reason.

LEARNING-49 laid out three options, marked "(default)" inside the first one's label and never said why:
the person could not tell which one the agent would pick, nor weigh its reasoning. The model and the
JSON Schema hold the same rule, so a result.json is refused before the run ends, not on the screen."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from pydantic import ValidationError
from tranibor_contracts import STAGE_RESULT_SCHEMA, StageResult

SCHEMA = json.loads((Path(__file__).parents[1] / "schemas" / "stage-result.schema.json").read_text())


def _result(question: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": STAGE_RESULT_SCHEMA,
        "status": "needs_human",
        "summary": "asked",
        "questions": [question],
    }


GOOD = {"text": "Which?", "options": ["a", "b"], "recommended": "b", "reason": "b is merged"}


def test_a_justified_recommendation_among_the_options_passes_both() -> None:
    result = StageResult.model_validate(_result(GOOD))
    assert result.questions[0].recommended == "b"
    jsonschema.validate(_result(GOOD), SCHEMA)


def test_a_question_without_a_recommendation_is_dumped_as_before() -> None:
    """A platform one version behind refuses unknown keys: an unset field is not written."""
    dumped = StageResult.model_validate(_result({"text": "Which?", "options": ["a", "b"]})).model_dump(
        mode="json"
    )
    assert dumped["questions"] == [{"text": "Which?", "options": ["a", "b"]}]
    kept = StageResult.model_validate(_result(GOOD)).model_dump(mode="json")
    assert kept["questions"] == [GOOD]


def test_a_question_without_a_recommendation_still_passes() -> None:
    plain = {"text": "Which?", "options": ["a", "b"]}
    assert StageResult.model_validate(_result(plain)).questions[0].recommended is None
    jsonschema.validate(_result(plain), SCHEMA)


@pytest.mark.parametrize(
    ("question", "in_schema"),
    [
        ({**GOOD, "reason": None}, True),
        ({k: v for k, v in GOOD.items() if k != "reason"}, True),
        ({k: v for k, v in GOOD.items() if k != "recommended"}, True),
        ({**GOOD, "recommended": "c"}, False),
    ],
    ids=["reason-null", "no-reason", "reason-alone", "not-an-option"],
)
def test_an_unjustified_or_foreign_recommendation_is_refused(
    question: dict[str, Any], in_schema: bool
) -> None:
    with pytest.raises(ValidationError):
        StageResult.model_validate(_result(question))
    if in_schema:
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(_result(question), SCHEMA)
