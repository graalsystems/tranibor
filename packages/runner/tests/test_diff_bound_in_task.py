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


def _with_gates(stage_input: StageInput) -> StageInput:
    from tranibor_contracts import GateRule

    rule = GateRule(
        name="docs_updated",
        summary="the change updates its documentation when it changes anything else",
        detail="a changelog line is enough",
    )
    return stage_input.model_copy(
        update={"transition": stage_input.transition.model_copy(update={"gates": [rule]})}
    )


def test_the_task_lists_the_guarantees_the_step_is_held_to(stage_input: StageInput) -> None:
    """#3252: a docs writer never knew `docs_updated` wants a line, and was refused twice."""
    task = _task_markdown(_with_gates(stage_input))

    assert "## Guarantees checked after this step" in task
    assert (
        "- `docs_updated`: the change updates its documentation when it changes anything else "
        "(a changelog line is enough)"
    ) in task
    assert task.index("## Allowed paths") < task.index("## Guarantees checked") < task.index("## Budget")


def test_a_step_with_no_guarantee_lists_none(stage_input: StageInput) -> None:
    assert "## Guarantees checked" not in _task_markdown(stage_input)


def test_a_retry_after_a_refusal_is_told_the_verdict(stage_input: StageInput) -> None:
    from tranibor_contracts import GateFailure, PreviousRun
    from tranibor_runner.previous_run import previous_run_markdown

    previous = PreviousRun(
        run_id="run-1",
        attempt=1,
        transition="t-docs",
        gate_failures=[
            GateFailure(
                name="docs_updated",
                detail="0 documentation file(s) updated, 1 expected",
                annotations=["src/job.py"],
            )
        ],
    )
    text = previous_run_markdown(stage_input.model_copy(update={"previous_run": previous}))

    assert "A guarantee refused that run" in text
    assert "- `docs_updated`: 0 documentation file(s) updated, 1 expected" in text
    assert "  - `src/job.py`" in text
    clean = previous_run_markdown(
        stage_input.model_copy(update={"previous_run": previous.model_copy(update={"gate_failures": []})})
    )
    assert "A guarantee refused" not in clean
