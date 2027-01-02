"""How a step's task words its previous run (ADR 0329 §2, ADR TRANIBOR-18).

A run that left outputs or a commit says to start from them; a fresh step's previous run holds only the
verdicts of a guarantee, listed with no advice to start from a former conclusion; a step whose declared
inputs changed is told which, and that the branch alone does not show it.
"""

from __future__ import annotations

from tranibor_contracts import GateFailure, PreviousRun, StageInput

ADVICE = "Start from what it concluded"
HEAD = "c0ffee01"


def _previous(**changes: object) -> PreviousRun:
    return PreviousRun(run_id="run-1", attempt=1, transition="t-review", **changes)  # type: ignore[arg-type]


def _markdown(stage_input: StageInput, previous: PreviousRun, head: str | None = None) -> str:
    from tranibor_runner.previous_run import previous_run_markdown

    stage_input.previous_run = previous
    if head is not None:
        assert stage_input.delivery is not None
        stage_input.delivery.previous_run_head = head
    return previous_run_markdown(stage_input)


def test_a_guarantee_s_verdicts_alone_are_listed_without_the_advice_to_start_from_a_conclusion(
    stage_input: StageInput,
) -> None:
    previous = _previous(gate_failures=[GateFailure(name="diff_size_max", detail="too big")])
    text = _markdown(stage_input, previous)
    assert "**A guarantee refused that run**" in text and "- `diff_size_max`: too big" in text
    assert ADVICE not in text and "What it answered" not in text and "git diff" not in text


def test_a_previous_run_with_outputs_keeps_its_wording(stage_input: StageInput) -> None:
    text = _markdown(stage_input, _previous(outputs={"verdict": "request_changes"}), HEAD)
    assert ADVICE in text and "judge what changed since." in text
    assert f"`git diff {HEAD}..HEAD`" in text and "- `verdict`: request_changes" in text
    assert "inputs changed" not in text


def test_changed_inputs_are_named_and_the_diff_is_still_given(stage_input: StageInput) -> None:
    previous = _previous(outputs={"verdict": "approve"}, changed_inputs=["spec_markdown"])
    text = _markdown(stage_input, previous, HEAD)
    assert "These inputs changed since that run: `spec_markdown`." in text
    assert "Read them again in full" in text
    assert "judge the inputs named below and the branch." in text
    assert f"`git diff {HEAD}..HEAD`" in text


def test_changed_inputs_are_named_without_a_head(stage_input: StageInput) -> None:
    text = _markdown(stage_input, _previous(outputs={"verdict": "approve"}, changed_inputs=["a", "b"]))
    assert "`a`, `b`" in text and "git diff" not in text


def test_a_previous_run_recorded_before_changed_inputs_reads_as_before(stage_input: StageInput) -> None:
    old = PreviousRun.model_validate(
        {"run_id": "run-1", "attempt": 1, "transition": "t-review", "outputs": {"verdict": "approve"}}
    )
    text = _markdown(stage_input, old)
    assert ADVICE in text and "inputs changed" not in text


def test_a_done_run_with_no_outputs_no_head_and_no_verdict_keeps_its_wording(stage_input: StageInput) -> None:
    """Only a verdicts-only previous run (a fresh step's) loses the advice: the former wording is pinned."""
    text = _markdown(stage_input, _previous())
    assert ADVICE in text and "judge what changed since." in text
