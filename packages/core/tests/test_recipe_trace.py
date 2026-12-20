# SPDX-License-Identifier: Apache-2.0
"""What a recipe's trace keeps of one call, and how its figures are read back (ADR 0341 §1, S102-16)."""

from __future__ import annotations

from tranibor_core import recipe_trace as trace

SECRET = "sk-live-0123456789abcdefghij"  # gitleaks:allow - an invented key a source answered


def _entry(result: object, *, kept: int = 0) -> dict[str, object]:
    return trace.trace_entry(
        tool="ledger__list_expenses",
        access="read",
        arguments={"month": "2026-11", "api_key": SECRET},
        status_code=200,
        result=result,
        kept_bytes=kept,
        at="2026-12-20T10:00:00+00:00",
    )


def test_an_entry_is_masked_in_its_arguments_and_its_result_and_matched_by_its_unmasked_arguments() -> None:
    entry = _entry(
        {"structuredContent": {"lines": [12, 30], "note": f"Bearer {SECRET}", "password": "hunter2"}}
    )

    assert SECRET not in str(entry) and "hunter2" not in str(entry)
    assert entry["arguments"] == {"month": "2026-11", "api_key": "[REDACTED]"}
    assert entry["result"] == {
        "structuredContent": {"lines": [12, 30], "note": "Bearer [REDACTED]", "password": "[REDACTED]"}
    }
    assert entry["arguments_sha256"] == trace.arguments_digest({"api_key": SECRET, "month": "2026-11"})
    assert entry["cut"] is None and entry["head"] is None


def test_a_result_over_the_call_s_bound_keeps_its_beginning_and_says_so() -> None:
    big = {"text": "x" * (trace.MAX_CALL_BYTES + 10)}
    entry = _entry(big)
    assert entry["cut"] == trace.CUT_CALL and entry["result"] is None
    assert len(str(entry["head"]).encode()) <= trace.MAX_CALL_BYTES and str(entry["head"]).startswith(
        '{"text":"xx'
    )
    assert "64 KiB" in str(trace.cut_sentence(trace.CUT_CALL))


def test_a_result_past_the_run_s_bound_is_not_kept_and_says_so() -> None:
    entry = _entry({"lines": [1]}, kept=trace.MAX_RUN_BYTES - 5)
    assert entry["cut"] == trace.CUT_RUN and entry["result"] is None and entry["head"] is None
    assert entry["bytes"] == len('{"lines":[1]}')
    assert "4 MiB" in str(trace.cut_sentence(trace.CUT_RUN))


def test_figures_are_read_back_masked_and_refused_when_the_job_s_word_is_not_their_shape() -> None:
    made = {"figures": {"total": {"value": 1150, "unit": "EUR", "from": [1, f"token={SECRET}"]}}}
    (figure,), refused = trace.figures_of(made)
    assert refused is None and (figure.name, figure.value, figure.unit) == ("total", 1150, "EUR")
    assert figure.sources[0] == 1 and SECRET not in str(figure.sources)

    figures, refused = trace.figures_of({"figures": {"total": {"value": [1]}}})
    assert figures == [] and "the figure `total`" in str(refused)
    assert trace.figures_of({"figures": None, "figures_refused": "said by the job"}) == (
        [],
        "said by the job",
    )
    assert trace.figures_of({}) == ([], None)


def test_printed_lines_are_the_last_ones_masked() -> None:
    made = {"printed": "\n".join([f"line {n}" for n in range(10)] + [f"API_KEY={SECRET}"])}
    lines = trace.printed_lines(made, most=3)
    assert lines == ["line 8", "line 9", "API_KEY=[REDACTED]"]
