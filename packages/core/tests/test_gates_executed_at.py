"""A run on a person's own machine declares its facts, it does not measure them (S89-51, ADR 0240 §12).

`evidence.measured` is written by the runner. On the platform the runner is the platform's; on a person's
runner it is that person's process, so a name in `measured` is a sentence like any other and
`evidence_facts(measured_only)` must not take it for a measurement.
"""

from __future__ import annotations

import pytest
from tranibor_contracts import Evidence, StageResult, StageStatus
from tranibor_core import GateContext, evaluate

PARAMS = {"keys": ["tests_passed"], "min": {"tests_passed": 1}, "measured_only": True}


def run_of(executed_at: str | None, *, measured: list[str] | None) -> GateContext:
    evidence = Evidence(facts={"tests_passed": 12}, measured=measured)
    return GateContext(
        result=StageResult(status=StageStatus.DONE, summary="ok", evidence=evidence),
        executed_at=executed_at,
    )


def test_measured_only_refuses_runner_facts_of_an_outpost_run() -> None:
    # The runner of the person's machine wrote `facts.tests_passed` in `measured`: still declared.
    outcome = evaluate(
        "evidence_facts", run_of("outpost:op_1", measured=["facts.tests_passed"]), dict(PARAMS)
    )
    assert not outcome.passed
    assert "declared, not measured: tests_passed" in outcome.detail
    assert outcome.annotations == ["tests_passed"]


@pytest.mark.parametrize("executed_at", ["platform", None])
def test_the_platform_s_measurement_and_a_run_placed_before_placement_are_unchanged(
    executed_at: str | None,
) -> None:
    assert evaluate(
        "evidence_facts", run_of(executed_at, measured=["facts.tests_passed"]), dict(PARAMS)
    ).passed
    assert not evaluate("evidence_facts", run_of(executed_at, measured=[]), dict(PARAMS)).passed


def test_a_threshold_without_measured_only_still_reads_an_outpost_run_s_facts() -> None:
    params = {"keys": ["tests_passed"], "min": {"tests_passed": 1}}
    assert evaluate("evidence_facts", run_of("outpost:op_1", measured=[]), params).passed
    assert not evaluate(
        "evidence_facts", run_of("outpost:op_1", measured=[]), {**params, "min": {"tests_passed": 99}}
    ).passed


def test_a_fact_the_outpost_run_did_not_name_is_missing_not_declared() -> None:
    ctx = run_of("outpost:op_1", measured=["facts.tests_passed"])
    outcome = evaluate("evidence_facts", ctx, {**PARAMS, "keys": ["coverage"]})
    assert not outcome.passed and "missing facts: coverage" in outcome.detail
