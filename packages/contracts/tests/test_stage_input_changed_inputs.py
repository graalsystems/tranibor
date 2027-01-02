"""What a step that runs again is told about its inputs (ADR TRANIBOR-18): `PreviousRun.changed_inputs` is
optional and written only when set; `StageInput.input_digests` is accepted by the model and never
serialised."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tranibor_contracts import PreviousRun, StageInput

EXAMPLES = Path(__file__).resolve().parents[1] / "schemas" / "examples"
DIGESTS = {"spec_markdown": "a" * 64}


def _input(**changes: Any) -> dict[str, Any]:
    document = json.loads((EXAMPLES / "stage-input.example.json").read_text(encoding="utf-8"))
    document.update(changes)
    return document


def test_a_previous_run_recorded_without_changed_inputs_still_validates() -> None:
    previous = PreviousRun.model_validate({"run_id": "r1", "attempt": 1, "transition": "t-review"})
    assert previous.changed_inputs == []
    assert "changed_inputs" not in previous.model_dump(mode="json")


def test_changed_inputs_are_written_only_when_there_are_some() -> None:
    previous = PreviousRun(run_id="r1", attempt=1, transition="t-review", changed_inputs=["spec_markdown"])
    assert previous.model_dump(mode="json")["changed_inputs"] == ["spec_markdown"]


def test_input_digests_are_accepted_but_never_serialised() -> None:
    model = StageInput.model_validate(_input(input_digests=DIGESTS))
    assert model.input_digests == DIGESTS
    assert "input_digests" not in model.model_dump(mode="json", by_alias=True)
    assert "input_digests" not in json.loads(model.model_dump_json(by_alias=True))


def test_a_stored_dict_carrying_digests_validates_as_a_stage_input() -> None:
    stored = {**_input(), "input_digests": DIGESTS}
    assert StageInput.model_validate(stored).input_digests == DIGESTS
