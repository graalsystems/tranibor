# SPDX-License-Identifier: Apache-2.0
"""The agent's task states the bound on the work item's change (`delivery.diff_bound`): `diff_size_max`
refused a change after the work was done and paid for, and nothing had told the agent the bound."""

from __future__ import annotations

from tranibor_contracts import StageInput
from tranibor_contracts.delivery import DEFAULT_DIFF_EXCLUDE, DiffBound
from tranibor_runner.workspace import _task_markdown


def _bounded(stage_input: StageInput, bound: DiffBound | None) -> StageInput:
    assert stage_input.delivery is not None
    delivery = stage_input.delivery.model_copy(update={"diff_bound": bound})
    return stage_input.model_copy(update={"delivery": delivery})


def test_the_task_states_the_bound_for_the_size_and_what_is_not_counted(stage_input: StageInput) -> None:
    bound = DiffBound(files=60, lines=4000, size="L", exclude=list(DEFAULT_DIFF_EXCLUDE))

    task = _task_markdown(_bounded(stage_input, bound))

    assert "## Size of the change" in task
    assert "The work item's whole change (size L), every step's included, is held to at most 60 files" in task
    assert "and 4000 changed lines (added and removed)" in task
    assert "Generated files are not counted, in files or in lines: `**/*.lock`, `**/uv.lock`," in task
    assert task.index("## Allowed paths") < task.index("## Size of the change") < task.index("## Budget")


def test_a_count_that_excludes_nothing_says_nothing_of_generated_files(stage_input: StageInput) -> None:
    task = _task_markdown(_bounded(stage_input, DiffBound(files=0, lines=0, exclude=[])))

    assert "is held to at most 0 files and 0 changed lines" in task and "(size" not in task
    assert "Generated files" not in task


def test_a_step_without_a_bound_is_told_none(stage_input: StageInput) -> None:
    task = _task_markdown(_bounded(stage_input, None))

    assert "## Size of the change" not in task
    assert "diff_bound" not in _bounded(stage_input, None).model_dump(mode="json")["delivery"]
