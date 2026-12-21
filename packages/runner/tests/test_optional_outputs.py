"""An optional output is told to the agent as optional and never sent back as missing (ADR 0331, amendment
of 2026-12-21).

A triage that finds no duplicate writes `duplicate_of: null`; were the name required, the runner's repair
would send the result back until the agent invented a key. The stage input carries `optional_outputs` only
when the step declares some: a runner built before the field keeps reading every other stage input.
"""

from __future__ import annotations

import json
from pathlib import Path

from tranibor_contracts import ArtifactDisplay, ArtifactLevel, StageInput
from tranibor_runner.result import load_result
from tranibor_runner.workspace import _task_markdown, inline_outputs, optional_outputs


def _triage(stage_input: StageInput) -> StageInput:
    stage_input.transition.outputs = ["size", "risk"]
    stage_input.transition.optional_outputs = ["duplicate_of"]
    return stage_input


def _written(tmp_path: Path, **outputs: object) -> Path:
    path = tmp_path / "result.json"
    result = {"status": "done", "summary": "triaged", "outputs": outputs}
    path.write_text(json.dumps(result), encoding="utf-8")
    return path


def test_the_task_tells_the_optional_output_as_optional(stage_input: StageInput) -> None:
    task = _task_markdown(_triage(stage_input))
    assert "`outputs` holds these keys, each at the top level of `outputs`: `size`, `risk`." in task
    assert "exactly these keys" not in task, "the agent may write the optional one besides them"
    line = next(line for line in task.splitlines() if line.startswith("Optional outputs"))
    assert "`duplicate_of`" in line and "leave it out or write `null`" in line


def test_a_step_without_optional_outputs_reads_as_before(stage_input: StageInput) -> None:
    stage_input.transition.outputs = ["size", "risk"]
    task = _task_markdown(stage_input)
    assert "`outputs` holds exactly these keys, each at the top level of `outputs`: `size`, `risk`." in task
    assert "Optional outputs" not in task


def test_an_absent_or_null_optional_output_is_not_sent_back(stage_input: StageInput, tmp_path: Path) -> None:
    triage = _triage(stage_input)
    assert inline_outputs(triage) == ["size", "risk"]
    assert optional_outputs(triage) == ["duplicate_of"]
    assert load_result(_written(tmp_path, size="S", risk="low"), inline_outputs(triage)).ok
    assert load_result(_written(tmp_path, size="S", risk="low", duplicate_of=None), inline_outputs(triage)).ok
    key = _written(tmp_path, size="S", risk="low", duplicate_of="PROJ-12")
    written = load_result(key, inline_outputs(triage))
    assert written.result is not None and written.result.outputs.duplicate_of == "PROJ-12"
    lacking = load_result(_written(tmp_path, duplicate_of="PROJ-12"), inline_outputs(triage))
    assert not lacking.ok and "`size`" in (lacking.error or ""), "a required output is still required"


def test_a_typed_optional_output_is_told_its_type(stage_input: StageInput) -> None:
    triage = _triage(stage_input)
    triage.transition.optional_outputs = ["duplicate_of", "severity"]
    triage.transition.artifact_displays = {
        "severity": ArtifactDisplay(
            type="level", levels=[ArtifactLevel(value="sev3"), ArtifactLevel(value="sev1")]
        )
    }
    assert "- `severity`: exactly one of `sev3`, `sev1`." in _task_markdown(triage)


def test_the_stage_input_carries_the_field_only_when_declared(stage_input: StageInput) -> None:
    """An old runner refuses an unknown field (`extra=forbid`): a step without optional outputs must not
    write one, and a step with some round-trips them."""
    before = stage_input.model_dump(mode="json", by_alias=True)
    assert "optional_outputs" not in before["transition"]
    triage = _triage(stage_input)
    after = triage.model_dump(mode="json", by_alias=True)
    assert after["transition"]["optional_outputs"] == ["duplicate_of"]
    assert StageInput.model_validate(after).transition.optional_outputs == ["duplicate_of"]
