"""A `StageInput` served to a runner one minor behind validates against that minor's schema (#1431).

`fixtures/published/stage-input.v0.32.0.schema.json` is the schema 0.32.0 published, unchanged. A runner of
0.32.0 forbids a key it does not know; the platform since added optional fields (`scope_arguments`,
`allowed_tools`, ...). Served whole, the example is refused by that schema; served without what it does not
use, it is read. When a release adds a field that an unused step still sends, the first test turns red: give
the field an empty default, or record the break and move the fixture to the previous minor.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
from pydantic import BaseModel, Field
from tranibor_contracts import StageInput, schemas_dir
from tranibor_core.wire_compat import without_unused_optionals

PREVIOUS_MINOR = Path(__file__).parent / "fixtures" / "published" / "stage-input.v0.32.0.schema.json"


def _example() -> StageInput:
    path = schemas_dir() / "examples" / "stage-input.example.json"
    return StageInput.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _refusals(document: dict[str, Any]) -> list[str]:
    schema = json.loads(PREVIOUS_MINOR.read_text(encoding="utf-8"))
    return [error.message for error in jsonschema.Draft202012Validator(schema).iter_errors(document)]


def test_a_step_that_uses_no_new_feature_is_read_by_the_previous_minors_runner() -> None:
    assert _refusals(without_unused_optionals(_example())) == []


def test_served_whole_it_was_refused() -> None:
    """The guard above is not vacuous: the whole dump carries nulls and keys 0.32.0 does not know."""
    assert _refusals(_example().model_dump(mode="json", by_alias=True))


def test_the_current_runner_reads_it_back_to_the_same_input() -> None:
    example = _example()
    assert StageInput.model_validate(without_unused_optionals(example)) == example


class _Inner(BaseModel):
    note: str | None = None
    tags: list[str] = Field(default_factory=list)
    kept: str = "x"


class _Outer(BaseModel):
    name: str
    schema_: str = Field(default="v1", alias="schema")
    inner: _Inner = Field(default_factory=_Inner)
    items: list[_Inner] = Field(default_factory=list)
    by_name: dict[str, _Inner] = Field(default_factory=dict)
    required_or_none: str | None


def test_only_unused_optionals_are_left_out_at_every_depth() -> None:
    model = _Outer(
        name="n",
        items=[_Inner(note="set"), _Inner(tags=["a"])],
        by_name={"k": _Inner()},
        required_or_none=None,
    )
    assert without_unused_optionals(model) == {
        "name": "n",
        "schema": "v1",
        "inner": {"kept": "x"},
        "items": [{"note": "set", "kept": "x"}, {"tags": ["a"], "kept": "x"}],
        "by_name": {"k": {"kept": "x"}},
        "required_or_none": None,
    }
